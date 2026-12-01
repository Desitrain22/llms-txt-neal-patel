"""Agent test (D7): can an AI route six utility questions using only the llms.txt? The model only routes; scoring
is deterministic (the URL must be in the file and load with a 2xx)."""
import asyncio
import sqlite3
from collections.abc import Callable

import anthropic
import httpx
from pydantic import BaseModel

from app import db
from app.config import Settings
from app.context import Ctx
from app.generator import doc_urls
from app.models import Doc
from app.safety import UnsafeURL, safe_get

# (id, question, the section where a matching page belongs — named in the fix-it hint on a miss)
QUESTIONS: list[tuple[str, str, str]] = [
    ("signup", "How do I create an account?", "Get started"),
    ("pricing", "Where can I see pricing?", "Get started"),
    ("docs", "Where is the developer documentation or API reference?", "Docs & API"),
    ("contact", "How do I contact sales or support?", "Get started"),
    ("login", "How do I log in?", "Get started"),
    ("about", "What does this company do? Give the most relevant page.", "Company"),
]
SYSTEM = ("You are an AI agent that knows nothing about this website except its llms.txt file, which the user "
          "provides. For each question, pick the single most relevant page. Answer using only URLs that appear in "
          "the provided llms.txt, copied exactly; never guess or build a URL. If no URL in the file fits a "
          "question, set url to null. Keep each reason to one short sentence.")


class Answer(BaseModel):
    question_id: str
    url: str | None
    reason: str


class AgentAnswers(BaseModel):
    answers: list[Answer]


Ask = Callable[[str, Settings], list[Answer]]


def enabled(settings: Settings) -> bool:
    """The test is the only AI call in the product; without a key it's hidden and everything else still works."""
    return bool(settings.anthropic_api_key)


def ask_model(llms_txt: str, settings: Settings) -> list[Answer]:
    """One structured-output call: the model sees only the file and routes each question to a URL, or null."""
    questions = "\n".join(f"- {qid}: {question}" for qid, question, _ in QUESTIONS)
    response = anthropic.Anthropic(api_key=settings.anthropic_api_key).messages.parse(
        model=settings.agent_test_model, max_tokens=4000, output_config={"effort": "low"}, system=SYSTEM,
        messages=[{"role": "user", "content": f"<llms_txt>\n{llms_txt}\n</llms_txt>\n\n"
                                              f"Answer each question, using its id:\n{questions}"}],
        output_format=AgentAnswers)
    if response.stop_reason == "refusal":
        raise RuntimeError("The model declined to answer.")
    if response.parsed_output is None:
        raise RuntimeError(f"The model returned no usable answer (stop reason: {response.stop_reason}).")
    return response.parsed_output.answers


async def fetch_status(ctx: Ctx, url: str) -> int | None:
    """HTTP status after redirects, through the SSRF guard; None if the page couldn't be fetched at all."""
    try:
        return (await safe_get(ctx.client, url, ctx.settings)).status
    except (httpx.HTTPError, UnsafeURL):
        return None


def hint(url: str | None, in_file: bool, status: int | None, section: str) -> str | None:
    """The specific fix for a miss, or None if the answer passed."""
    if url is None:
        return f"No route found for this question. Add the relevant page to '{section}'."
    if not in_file:
        return "The URL returned isn't in the file."
    if status is None or not 200 <= status < 300:
        return f"The page didn't load (HTTP {status})." if status else "The page didn't load."
    return None


async def score(ctx: Ctx, answers: list[Answer], urls: set[str]) -> list[dict]:
    """Check every question in a fixed order; only URLs that are in the file get fetched."""
    given = {a.question_id: a for a in answers}
    results = []
    for qid, question, section in QUESTIONS:
        answer = given.get(qid) or Answer(question_id=qid, url=None, reason="No answer given.")
        in_file = answer.url in urls
        miss = hint(answer.url, in_file, await fetch_status(ctx, answer.url) if in_file else None, section)
        results.append({"id": qid, "question": question, "url": answer.url, "passed": miss is None,
                        "reason": answer.reason, "hint": miss})
    return results


async def run_agent_test(ctx: Ctx, version_id: int, ask: Ask | None = None) -> dict:
    """Test one stored version and save the result. A model error or refusal is recorded (score 0), never raised."""
    ask = ask or ask_model  # resolved at call time, so tests can monkeypatch ask_model
    version = db.q1(ctx.conn, "SELECT * FROM versions WHERE id=?", version_id)
    try:
        answers = await asyncio.to_thread(ask, version["content"], ctx.settings)
    except Exception as e:  # noqa: BLE001 — API, refusal or parse failure: record it, don't crash the caller
        return save(ctx, version_id, [], f"{type(e).__name__}: {e}")
    urls = doc_urls(Doc.from_dict(db.loads(version["items"])))
    return save(ctx, version_id, await score(ctx, answers, urls), None)


def save(ctx: Ctx, version_id: int, results: list[dict], error: str | None) -> dict:
    """One row per test, kept per version, so the score can be tracked over time."""
    row_id = db.ex(ctx.conn, "INSERT INTO agent_tests(version_id, score, total, results, model, error, created_at) "
                   "VALUES (?,?,?,?,?,?,?)", version_id, sum(r["passed"] for r in results), len(QUESTIONS),
                   db.dumps(results), ctx.settings.agent_test_model, error, db.now_iso())
    return as_dict(db.q1(ctx.conn, "SELECT * FROM agent_tests WHERE id=?", row_id))


def latest_result(ctx: Ctx, version_id: int) -> dict | None:
    """The most recent test of this version, or None if it hasn't been tested yet."""
    row = db.q1(ctx.conn, "SELECT * FROM agent_tests WHERE version_id=? ORDER BY id DESC LIMIT 1", version_id)
    return as_dict(row) if row else None


def as_dict(row: sqlite3.Row) -> dict:
    return {"score": row["score"], "total": row["total"], "results": db.loads(row["results"]) or [],
            "model": row["model"], "error": row["error"], "created_at": row["created_at"]}
