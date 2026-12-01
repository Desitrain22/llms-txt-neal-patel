import time

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.conftest import site_transport
from tests.test_crawler import acme


def client_for(tmp_path, pages=None, **kw):
    settings = Settings(db_path=str(tmp_path / "api.db"), allow_private_hosts=kw.pop("allow_private_hosts", True),
                        rate_per_domain=1000.0, tick_s=3600, render_enabled=False, **kw)
    return TestClient(create_app(settings, transport=site_transport(pages or acme())))


def wait_for_run(client, domain, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        site = client.get(f"/api/sites/{domain}").json()
        if site["status"] != "running":
            return site
        time.sleep(0.05)
    raise AssertionError("run did not finish")


def token_of(response) -> str:
    return response.json()["manage_url"].split("token=")[1]


def test_post_api_sites_201_then_200_for_same_domain(tmp_path):
    with client_for(tmp_path) as c:
        r = c.post("/api/sites", json={"url": "https://www.acme.test/pricing"})
        assert r.status_code == 201
        body = r.json()
        assert body["site"]["domain"] == "acme.test" and body["run_id"]
        assert "/sites/acme.test/manage?token=" in body["manage_url"]
        wait_for_run(c, "acme.test")
        again = c.post("/api/sites", json={"url": "acme.test"})
        assert again.status_code == 200 and "manage_url" not in again.json()


def test_post_api_sites_422_on_unsafe_url(tmp_path):
    with client_for(tmp_path, allow_private_hosts=False) as c:
        for bad in ("http://127.0.0.1/", "ftp://acme.test", "http://169.254.169.254/latest"):
            r = c.post("/api/sites", json={"url": bad})
            assert r.status_code == 422, bad
            assert r.json()["error"]["code"] == "invalid_url"
        r = c.post("/api/sites", json={"nope": 1})
        assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error"


def test_hosted_route_404_until_published_then_text_plain(tmp_path):
    with client_for(tmp_path, review_before_publish=True) as c:
        token = token_of(c.post("/api/sites", json={"url": "acme.test"}))
        site = wait_for_run(c, "acme.test")
        assert site["status"] == "draft" and site["latest_version"]["number"] == 1
        assert c.get("/s/acme.test/llms.txt").status_code == 404
        assert c.post("/api/sites/acme.test/publish").status_code == 401
        assert c.post("/api/sites/acme.test/publish", headers={"Authorization": f"Bearer {token}"}).status_code == 200
        r = c.get("/s/acme.test/llms.txt")
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
        assert r.text.startswith("# Acme")


def test_runs_and_versions_endpoints(tmp_path):
    with client_for(tmp_path) as c:
        c.post("/api/sites", json={"url": "acme.test"})
        wait_for_run(c, "acme.test")
        runs = c.get("/api/sites/acme.test/runs").json()["runs"]
        assert runs[0]["status"] == "published" and runs[0]["trigger"] == "submit"
        run = c.get(f"/api/sites/acme.test/runs/{runs[0]['id']}").json()
        assert run["pages_fetched"] >= 5
        versions = c.get("/api/sites/acme.test/versions").json()["versions"]
        assert versions[0]["number"] == 1
        v1 = c.get("/api/sites/acme.test/versions/1").json()
        assert v1["content"].startswith("# Acme") and v1["doc"]["sections"]
        missing = c.get("/api/sites/nope.test")
        assert missing.status_code == 404 and missing.json()["error"]["code"] == "not_found"


def test_web_submit_flow_and_site_page(tmp_path):
    with client_for(tmp_path) as c:
        r = c.post("/submit", data={"url": "acme.test", "render_mode": "auto"}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/sites/acme.test?token=")
        page = c.get(r.headers["location"])
        assert page.status_code == 200 and "manage link" in page.text.lower()
        wait_for_run(c, "acme.test")
        page = c.get("/sites/acme.test")
        assert "Pricing" in page.text and "/s/acme.test/llms.txt" in page.text
        assert "acme.test" in c.get("/").text


def test_web_submit_bad_url_shows_error(tmp_path):
    with client_for(tmp_path, allow_private_hosts=False) as c:
        r = c.post("/submit", data={"url": "http://10.0.0.1/", "render_mode": "auto"})
        assert r.status_code == 422 and "non-public" in r.text


def add_edited_version(app_client, domain, mutate):
    """Create the next version by editing the latest Doc in-process (stands in for a re-crawl)."""
    from app import db, sites
    from app.generator import render
    from app.models import Doc
    ctx = app_client.app.state.ctx
    site = sites.get_site(ctx, domain)
    doc = Doc.from_dict(db.loads(sites.latest_version(ctx, site["id"])["items"]))
    mutate(doc)
    return sites.add_version(ctx, site["id"], doc, render(doc), None)


def test_diff_api_previous_and_original(tmp_path):
    with client_for(tmp_path) as c:
        c.post("/api/sites", json={"url": "acme.test"})
        wait_for_run(c, "acme.test")
        add_edited_version(c, "acme.test", lambda d: d.sections[0].items.pop())
        add_edited_version(c, "acme.test", lambda d: setattr(d, "summary", "New summary."))
        prev = c.get("/api/sites/acme.test/diff").json()
        assert (prev["from_version"], prev["to_version"]) == (2, 3)
        assert prev["summary"]["changed"] == 1 and prev["summary"]["removed"] == 0
        orig = c.get("/api/sites/acme.test/diff?from=original").json()
        assert (orig["from_version"], orig["to_version"]) == (1, 3)
        assert orig["summary"]["removed"] == 1
        assert any(line["op"] == "-" for h in orig["hunks"] for line in h["lines"])
        first = c.get("/api/sites/acme.test/diff?to=1").json()
        assert first["from_version"] is None and first["summary"]["added"] >= 3
        assert c.get("/api/sites/acme.test/diff?to=9").status_code == 404
        assert c.get("/api/sites/acme.test/diff?from=abc").status_code == 422


def test_site_page_shows_changes_and_timeline_chips(tmp_path):
    with client_for(tmp_path) as c:
        c.post("/api/sites", json={"url": "acme.test"})
        wait_for_run(c, "acme.test")
        add_edited_version(c, "acme.test", lambda d: d.sections[0].items.pop())
        page = c.get("/sites/acme.test").text
        assert "vs original v1" in page and "diff" in page
        partial = c.get("/sites/acme.test/diff?from=original&to=2").text
        assert 'class="ln del"' in partial and "v1 → v2" in partial


def test_crawl_requires_token(tmp_path):
    with client_for(tmp_path) as c:
        c.post("/api/sites", json={"url": "acme.test"})
        wait_for_run(c, "acme.test")
        r = c.post("/api/sites/acme.test/crawl")
        assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"


def test_crawl_now_twice_returns_409(tmp_path):
    with client_for(tmp_path) as c:
        first = c.post("/api/sites", json={"url": "acme.test"})
        auth = {"Authorization": f"Bearer {token_of(first)}"}
        r = c.post("/api/sites/acme.test/crawl", headers=auth)  # the submit crawl is still running
        assert r.status_code == 409
        assert r.json()["error"]["run_id"] == first.json()["run_id"]


def test_crawl_now_starts_a_run_then_rate_limits(tmp_path):
    with client_for(tmp_path) as c:
        auth = {"Authorization": f"Bearer {token_of(c.post('/api/sites', json={'url': 'acme.test'}))}"}
        wait_for_run(c, "acme.test")
        r = c.post("/api/sites/acme.test/crawl", headers=auth)
        assert r.status_code == 202 and r.json()["run_id"]
        wait_for_run(c, "acme.test")
        again = c.post("/api/sites/acme.test/crawl", headers=auth)
        assert again.status_code == 429 and again.json()["error"]["code"] == "rate_limited"


def test_submit_rate_limited(tmp_path):
    with client_for(tmp_path, submit_limit_per_hour=2) as c:
        assert c.post("/api/sites", json={"url": "a.test"}).status_code == 201
        assert c.post("/api/sites", json={"url": "b.test"}).status_code == 201
        r = c.post("/api/sites", json={"url": "c.test"})
        assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limited"


def test_web_crawl_now_button_and_held_accept(tmp_path):
    pages = acme()
    with client_for(tmp_path, pages=pages) as c:
        token = token_of(c.post("/api/sites", json={"url": "acme.test"}))
        wait_for_run(c, "acme.test")
        assert c.post("/sites/acme.test/crawl", follow_redirects=False).status_code == 403  # no token
        owner_page = c.get(f"/sites/acme.test/manage?token={token}")
        assert "Crawl now" in owner_page.text  # cookie now set for the owner
        for url in list(pages):
            if url not in ("https://acme.test/", "https://acme.test/robots.txt"):
                pages[url] = (403, "blocked")
        r = c.post("/sites/acme.test/crawl", follow_redirects=False)
        assert r.status_code == 303
        wait_for_run(c, "acme.test")
        page = c.get("/sites/acme.test").text
        assert "Update held for review" in page and "Accept update" in page
        run_id = c.get("/api/sites/acme.test/runs").json()["runs"][0]["id"]
        assert c.post(f"/sites/acme.test/runs/{run_id}/accept", follow_redirects=False).status_code == 303
        assert c.get("/api/sites/acme.test").json()["latest_version"]["number"] == 2


def test_actions_on_an_untracked_site_say_not_found(tmp_path):
    with client_for(tmp_path) as c:
        for path in ("/sites/gone.test/crawl", "/sites/gone.test/publish", "/sites/gone.test/runs/1/accept"):
            r = c.post(path, follow_redirects=False)
            assert r.status_code == 404 and "being tracked" in r.text, path


def test_baseline_changes_card_shows_summary_not_every_line(tmp_path):
    with client_for(tmp_path) as c:
        c.post("/api/sites", json={"url": "acme.test"})
        wait_for_run(c, "acme.test")
        partial = c.get("/sites/acme.test/diff?to=1").text
        assert "baseline" in partial and 'class="ln add"' not in partial


def test_web_submit_form_is_rate_limited_too(tmp_path):
    with client_for(tmp_path, submit_limit_per_hour=1) as c:
        assert c.post("/submit", data={"url": "a.test"}, follow_redirects=False).status_code == 303
        r = c.post("/submit", data={"url": "b.test"}, follow_redirects=False)
        assert r.status_code == 429 and "Too many sites" in r.text
