"""Runs a check for one site: lease → crawl → generate → compare → version. The schedule lives in the DB (spec §6)."""
import asyncio
from datetime import datetime, timedelta, timezone

from app import agent_test, db, sites
from app.context import Ctx
from app.crawler import crawl, fingerprint
from app.diff import page_diff
from app.generator import build_doc, render
from app.models import Doc

_TASKS: set[asyncio.Task] = set()  # keep references so background runs aren't garbage-collected
LOG_LINES = 50
SCHEDULED_CONCURRENCY = 3


class AlreadyRunning(Exception):
    def __init__(self, run_id: int):
        super().__init__(f"A check is already running (run {run_id}).")
        self.run_id = run_id


def _ago(seconds: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(seconds=seconds)).isoformat(timespec="seconds")


def begin_run(ctx: Ctx, site_id: int, trigger: str) -> int:
    """Take the site's lease atomically and open a run row. Raises AlreadyRunning if one is in progress.

    The UPDATE succeeds only if nobody holds the lease (or the holder's lease went stale after a crash)."""
    now = db.now_iso()
    got = db.ex(ctx.conn, "UPDATE sites SET checking_since=? WHERE id=? "
                "AND (checking_since IS NULL OR checking_since<?)", now, site_id, _ago(ctx.settings.lease_s))
    if not got:
        active = db.q1(ctx.conn, "SELECT id FROM runs WHERE site_id=? AND status='running' ORDER BY id DESC LIMIT 1",
                       site_id)
        raise AlreadyRunning(active["id"] if active else 0)
    return db.ex(ctx.conn, "INSERT INTO runs(site_id, trigger, status, started_at) VALUES (?,?, 'running', ?)",
                 site_id, trigger, now)


def _finish(ctx: Ctx, run_id: int, status: str, **fields) -> str:
    fields.update(status=status, finished_at=db.now_iso())
    cols = ", ".join(f"{k}=?" for k in fields)
    db.ex(ctx.conn, f"UPDATE runs SET {cols} WHERE id=?", *fields.values(), run_id)
    return status


async def execute_run(ctx: Ctx, run_id: int) -> None:
    """Do the work for an opened run. Always finishes the run and releases the lease."""
    run = db.q1(ctx.conn, "SELECT * FROM runs WHERE id=?", run_id)
    site = db.q1(ctx.conn, "SELECT * FROM sites WHERE id=?", run["site_id"])
    log: list[str] = []

    def on_progress(e: dict) -> None:
        log.append(f"{e['event']:8} {e['url']}")
        db.ex(ctx.conn, "UPDATE runs SET pages_found=?, pages_fetched=?, pages_rendered=?, current_url=?, log=? "
              "WHERE id=?", e["found"], e["fetched"], e["rendered"], e["url"], db.dumps(log[-LOG_LINES:]), run_id)

    outcome = {"status": "failed", "fingerprint": None, "full_crawl": False}
    try:
        # 1. Cheap signals first. A scheduled check stops here if nothing structural moved (D5).
        outcome["fingerprint"] = await fingerprint(site["root_url"], ctx)
        if run["trigger"] == "scheduled" and _can_skip_crawl(ctx, site, outcome["fingerprint"]):
            log.append("fingerprint unchanged (robots.txt, sitemap, nav): no full crawl needed")
            db.ex(ctx.conn, "UPDATE runs SET log=? WHERE id=?", db.dumps(log), run_id)
            outcome["status"] = _finish(ctx, run_id, "no_change")
            return
        # 2. Full crawl → generate (owner's edits re-applied).
        outcome["full_crawl"] = True
        result = await crawl(site["root_url"], ctx=ctx, render_mode=site["render_mode"], on_progress=on_progress)
        evidence = [{"url": p.url, "status": p.status, "fetched_at": p.fetched_at, "sha256": p.sha256,
                     "rendered": p.rendered} for p in result.pages]
        db.ex(ctx.conn, "UPDATE runs SET crawl=?, pages=? WHERE id=?", db.dumps(result.to_dict()), db.dumps(evidence),
              run_id)
        if not result.homepage_ok:
            _finish(ctx, run_id, "failed", error=result.errors[0] if result.errors else "Crawl failed.")
            return
        doc = build_doc(result, sites.load_overrides(ctx, site["id"]), site["name_override"], site["summary_override"])
        content = render(doc)
        latest = sites.latest_version(ctx, site["id"])
        prev_doc = Doc.from_dict(db.loads(latest["items"])) if latest else None
        # 3. Compare by page, not by text: reordering alone is not a change.
        if prev_doc and not page_diff(prev_doc, doc):
            outcome["status"] = _finish(ctx, run_id, "no_change")
            return
        # 4. Safety guard: never replace a good file with a broken one.
        reason = held_reason(prev_doc, doc)
        if reason:
            db.ex(ctx.conn, "UPDATE runs SET candidate=? WHERE id=?",
                  db.dumps({"content": content, "doc": doc.to_dict()}), run_id)
            db.ex(ctx.conn, "UPDATE sites SET held_reason=? WHERE id=?", reason, site["id"])
            outcome["status"] = _finish(ctx, run_id, "held", error=reason)
            return
        version_id = sites.add_version(ctx, site["id"], doc, content, run_id)
        if not site["published_at"] and not ctx.settings.review_before_publish:
            sites.publish(ctx, site)  # default: live as soon as the first file exists (no review step)
        outcome["status"] = _finish(ctx, run_id, "published", version_id=version_id)
        if agent_test.enabled(ctx.settings):  # D7: score each new version in the background, beside the run
            task = asyncio.create_task(agent_test.run_agent_test(ctx, version_id))
            _TASKS.add(task)
            task.add_done_callback(_TASKS.discard)
    except Exception as e:  # noqa: BLE001 — a run must always end with a recorded outcome
        _finish(ctx, run_id, "failed", error=f"{type(e).__name__}: {e}")
    finally:
        _release(ctx, site["id"], outcome)


def held_reason(prev: Doc | None, new: Doc) -> str | None:
    """A sharp drop in pages usually means a bot wall or an outage, not a redesign."""
    before = sum(len(s.items) for s in prev.sections) if prev else 0
    after = sum(len(s.items) for s in new.sections)
    if before >= 4 and after < before * 0.5:
        return (f"The latest crawl found {after} pages, down from {before}. That usually means a bot wall or an "
                "outage, so the live file was kept. Accept the update if the site really shrank.")
    return None


def _can_skip_crawl(ctx: Ctx, site, fp: str) -> bool:
    """Skip the full crawl if the fingerprint matches, unless a weekly full crawl is due or an update is held."""
    if site["held_reason"] or not site["fingerprint"] or fp != site["fingerprint"] or not site["last_full_crawl_at"]:
        return False
    return datetime.fromisoformat(site["last_full_crawl_at"]) > datetime.now(timezone.utc) - timedelta(
        days=ctx.settings.full_crawl_days)


def _release(ctx: Ctx, site_id: int, outcome: dict) -> None:
    """End-of-run bookkeeping: release the lease, schedule the next check, remember what we learned."""
    site = db.q1(ctx.conn, "SELECT * FROM sites WHERE id=?", site_id)
    ok = outcome["status"] in ("no_change", "published")
    db.ex(ctx.conn, "UPDATE sites SET checking_since=NULL, next_check_at=?, fingerprint=?, last_full_crawl_at=?, "
          "held_reason=? WHERE id=?",
          sites.later(ctx.settings.check_interval_h) if site["published_at"] else None,
          outcome["fingerprint"] if ok else site["fingerprint"],
          db.now_iso() if ok and outcome["full_crawl"] else site["last_full_crawl_at"],
          None if ok else site["held_reason"], site_id)


def due_sites(ctx: Ctx) -> list[int]:
    """Published sites whose next check is due and that aren't already being checked."""
    rows = db.q(ctx.conn, "SELECT id FROM sites WHERE published_at IS NOT NULL AND next_check_at <= ? "
                "AND (checking_since IS NULL OR checking_since < ?) ORDER BY next_check_at",
                db.now_iso(), _ago(ctx.settings.lease_s))
    return [r["id"] for r in rows]


async def loop(ctx: Ctx, stop: asyncio.Event) -> None:
    """The scheduler: every TICK_S, start due checks (at most 3 at once). The schedule itself lives in SQLite."""
    slots = asyncio.Semaphore(SCHEDULED_CONCURRENCY)

    async def guarded(run_id: int) -> None:
        async with slots:
            await execute_run(ctx, run_id)

    while not stop.is_set():
        for site_id in due_sites(ctx):
            try:
                run_id = begin_run(ctx, site_id, "scheduled")
            except AlreadyRunning:
                continue
            task = asyncio.create_task(guarded(run_id))
            _TASKS.add(task)
            task.add_done_callback(_TASKS.discard)
        try:
            await asyncio.wait_for(stop.wait(), timeout=ctx.settings.tick_s)
        except asyncio.TimeoutError:
            pass


def recover_stale(ctx: Ctx) -> int:
    """At startup: runs left 'running' by a previous process are marked failed and their leases released."""
    n = db.ex(ctx.conn, "UPDATE runs SET status='failed', error='Interrupted by a restart; will retry on schedule.', "
              "finished_at=? WHERE status='running'", db.now_iso())
    db.ex(ctx.conn, "UPDATE sites SET checking_since=NULL WHERE checking_since IS NOT NULL")
    return n


async def run_check(ctx: Ctx, site_id: int, trigger: str) -> int:
    run_id = begin_run(ctx, site_id, trigger)
    await execute_run(ctx, run_id)
    return run_id


def start_check(ctx: Ctx, site_id: int, trigger: str) -> int:
    """Open a run now (so the caller gets its id or a 409) and do the work in the background."""
    run_id = begin_run(ctx, site_id, trigger)
    task = asyncio.create_task(execute_run(ctx, run_id))
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)
    return run_id
