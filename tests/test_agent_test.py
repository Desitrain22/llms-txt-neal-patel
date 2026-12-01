"""Agent test (D7): the model only routes; our code scores. The model is always stubbed, never called."""
import asyncio
import time
from types import SimpleNamespace

import anthropic

from app import agent_test, db, monitor, sites
from app.agent_test import QUESTIONS, AgentAnswers, Answer, ask_model, run_agent_test
from app.config import Settings
from app.monitor import run_check
from tests.test_api import client_for, token_of, wait_for_run
from tests.test_crawler import acme


def stub(**urls):
    """A fake model that routes each question id to the given URL; ids not given get url=None."""
    def ask(llms_txt, settings):
        return [Answer(question_id=qid, url=urls.get(qid), reason="stub") for qid, _, _ in QUESTIONS]
    return ask


async def first_version(ctx) -> int:
    """Crawl the acme fixture once and return the id of v1."""
    site, _ = sites.create_site(ctx, "https://acme.test/", "auto")
    await run_check(ctx, site["id"], "submit")
    return sites.latest_version(ctx, site["id"])["id"]


def by_id(result) -> dict:
    return {r["id"]: r for r in result["results"]}


async def test_scores_only_urls_present_in_file(make_ctx):
    log = []
    ctx = make_ctx(acme(), log=log)
    vid = await first_version(ctx)
    log.clear()
    # /admin loads fine (200) but isn't in the llms.txt (robots.txt disallows it): a hallucinated route.
    result = await run_agent_test(ctx, vid, ask=stub(pricing="https://acme.test/pricing",
                                                     login="https://acme.test/admin"))
    rows = by_id(result)
    assert rows["pricing"]["passed"] and rows["pricing"]["hint"] is None
    assert not rows["login"]["passed"] and rows["login"]["hint"] == "The URL returned isn't in the file."
    assert "https://acme.test/admin" not in log  # never fetched: not being in the file is already a miss
    assert (result["score"], result["total"]) == (1, 6) and result["error"] is None
    stored = db.q1(ctx.conn, "SELECT * FROM agent_tests WHERE version_id=?", vid)
    assert stored["score"] == 1 and stored["total"] == 6 and stored["model"] == "claude-opus-5-5"
    assert by_id({"results": db.loads(stored["results"])})["login"]["url"] == "https://acme.test/admin"


async def test_url_must_resolve_2xx(make_ctx):
    pages = acme()
    ctx = make_ctx(pages)
    vid = await first_version(ctx)
    pages["https://acme.test/pricing"] = (500, "down")
    pages.pop("https://acme.test/docs")  # now a 404
    pages["https://acme.test/about"] = (301, "https://acme.test/about-us")
    pages["https://acme.test/about-us"] = "<html><title>About</title></html>"  # 2xx after a redirect passes
    result = await run_agent_test(ctx, vid, ask=stub(pricing="https://acme.test/pricing",
                                                     docs="https://acme.test/docs",
                                                     about="https://acme.test/about"))
    rows = by_id(result)
    assert rows["pricing"]["hint"] == "The page didn't load (HTTP 500)." and not rows["pricing"]["passed"]
    assert rows["docs"]["hint"] == "The page didn't load (HTTP 404)."
    assert rows["about"]["passed"]
    assert result["score"] == 1


async def test_hint_names_section_on_miss(make_ctx):
    ctx = make_ctx(acme())
    vid = await first_version(ctx)
    result = await run_agent_test(ctx, vid, ask=stub(docs="https://acme.test/docs/api"))
    rows = by_id(result)
    assert rows["docs"]["passed"]
    assert rows["contact"]["hint"] == "No route found for this question. Add the relevant page to 'Get started'."
    assert rows["about"]["hint"] == "No route found for this question. Add the relevant page to 'Company'."
    assert [r["id"] for r in result["results"]] == [q[0] for q in QUESTIONS]
    assert rows["about"]["question"] == "What does this company do? Give the most relevant page."


def fake_anthropic(monkeypatch, response):
    """Replace the SDK client with one that records the request and returns `response`."""
    calls = []

    class Fake:
        def __init__(self, api_key=None):
            calls.append({"api_key": api_key})
            self.messages = self

        def parse(self, **kwargs):
            calls.append(kwargs)
            return response

    monkeypatch.setattr(anthropic, "Anthropic", Fake)
    return calls


async def test_refusal_or_error_records_error_not_raise(make_ctx, monkeypatch):
    ctx = make_ctx(acme(), anthropic_api_key="k")
    vid = await first_version(ctx)

    def boom(llms_txt, settings):
        raise RuntimeError("API is down")

    failed = await run_agent_test(ctx, vid, ask=boom)
    assert failed["score"] == 0 and failed["results"] == [] and "API is down" in failed["error"]
    fake_anthropic(monkeypatch, SimpleNamespace(stop_reason="refusal", parsed_output=None))
    refused = await run_agent_test(ctx, vid, ask=ask_model)
    assert refused["score"] == 0 and "declined" in refused["error"]
    rows = db.q(ctx.conn, "SELECT score, error FROM agent_tests WHERE version_id=? ORDER BY id", vid)
    assert [r["score"] for r in rows] == [0, 0] and all(r["error"] for r in rows)


def test_ask_model_builds_request(monkeypatch):
    answers = AgentAnswers(answers=[Answer(question_id="pricing", url="https://acme.test/pricing", reason="r")])
    calls = fake_anthropic(monkeypatch, SimpleNamespace(stop_reason="end_turn", parsed_output=answers))
    got = ask_model("# Acme\n\n- [Pricing](https://acme.test/pricing)", Settings(anthropic_api_key="sk-test"))
    assert got == answers.answers
    assert calls[0] == {"api_key": "sk-test"}
    req = calls[1]
    assert req["model"] == "claude-opus-5-5" and req["output_format"] is AgentAnswers
    assert req["output_config"] == {"effort": "low"} and req["max_tokens"] == 4000
    assert "only urls that appear in the provided llms.txt" in req["system"].lower()
    user = req["messages"][0]
    assert user["role"] == "user" and "- [Pricing](https://acme.test/pricing)" in user["content"]
    assert all(qid in user["content"] and question in user["content"] for qid, question, _ in QUESTIONS)


async def test_new_version_triggers_agent_test_in_background(make_ctx, monkeypatch):
    monkeypatch.setattr(agent_test, "ask_model", stub(pricing="https://acme.test/pricing"))
    ctx = make_ctx(acme(), anthropic_api_key="k")
    before = set(monitor._TASKS)
    vid = await first_version(ctx)
    await asyncio.gather(*(monitor._TASKS - before))
    row = db.q1(ctx.conn, "SELECT * FROM agent_tests WHERE version_id=?", vid)
    assert row and row["score"] == 1


def test_disabled_without_key_returns_503(tmp_path):
    with client_for(tmp_path) as c:
        token = token_of(c.post("/api/sites", json={"url": "acme.test"}))
        wait_for_run(c, "acme.test")
        assert c.post("/api/sites/acme.test/agent-test").status_code == 401
        r = c.post("/api/sites/acme.test/agent-test", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 503 and r.json()["error"]["code"] == "agent_test_disabled"
        assert c.get("/api/sites/acme.test/agent-test").status_code == 404
        assert "Set ANTHROPIC_API_KEY to enable the agent test." in c.get("/sites/acme.test").text


def wait_for_agent_test(client, domain, timeout=10.0) -> dict:
    """The monitor runs the test in the background after each new version; wait for its stored result."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(f"/api/sites/{domain}/agent-test")
        if r.status_code == 200:
            return r.json()
        time.sleep(0.05)
    raise AssertionError("agent test did not run")


def test_owner_can_run_agent_test_via_api(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_test, "ask_model", stub(pricing="https://acme.test/pricing",
                                                      signup="https://app.acme.test/signup"))
    with client_for(tmp_path, anthropic_api_key="test") as c:
        token = token_of(c.post("/api/sites", json={"url": "acme.test"}))
        wait_for_run(c, "acme.test")
        assert wait_for_agent_test(c, "acme.test")["score"] == 2  # ran automatically after v1
        r = c.post("/api/sites/acme.test/agent-test", headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200
        body = r.json()
        assert (body["score"], body["total"], body["model"], body["error"]) == (2, 6, "claude-opus-5-5", None)
        assert by_id(body)["signup"]["passed"] and not by_id(body)["login"]["passed"]
        latest = c.get("/api/sites/acme.test/agent-test").json()
        assert latest["created_at"] == body["created_at"] and latest["results"] == body["results"]


def test_site_page_shows_agent_test_card_and_owner_button(tmp_path, monkeypatch):
    monkeypatch.setattr(agent_test, "ask_model", stub(pricing="https://acme.test/pricing"))
    with client_for(tmp_path, anthropic_api_key="test") as c:
        token = token_of(c.post("/api/sites", json={"url": "acme.test"}))
        wait_for_run(c, "acme.test")
        wait_for_agent_test(c, "acme.test")
        public = c.get("/sites/acme.test").text
        assert "1/6 questions routable" in public and "Run agent test" not in public
        assert "Add the relevant page to &#39;Get started&#39;" in public
        assert c.post("/sites/acme.test/agent-test", follow_redirects=False).status_code == 403
        c.get(f"/sites/acme.test/manage?token={token}")  # sets the owner cookie
        r = c.post("/sites/acme.test/agent-test", follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/sites/acme.test")
        owner = c.get("/sites/acme.test").text
        assert "Run agent test" in owner and "claude-opus-5-5" in owner
