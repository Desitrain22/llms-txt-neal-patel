"""Runs a check for one site: lease → crawl → generate → compare → version. The schedule lives in the DB (spec §6)."""
import asyncio
from datetime import datetime, timedelta, timezone

from app import db, sites
from app.context import Ctx
from app.crawler import crawl
from app.diff import page_diff
from app.generator import build_doc, render
from app.models import Doc

_TASKS: set[asyncio.Task] = set()  # keep references so background runs aren't garbage-collected
LOG_LINES = 50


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


def _finish(ctx: Ctx, run_id: int, status: str, **fields) -> None:
    fields.update(status=status, finished_at=db.now_iso())
    cols = ", ".join(f"{k}=?" for k in fields)
    db.ex(ctx.conn, f"UPDATE runs SET {cols} WHERE id=?", *fields.values(), run_id)


async def execute_run(ctx: Ctx, run_id: int) -> None:
    """Do the work for an opened run. Always finishes the run and releases the lease."""
    run = db.q1(ctx.conn, "SELECT * FROM runs WHERE id=?", run_id)
    site = db.q1(ctx.conn, "SELECT * FROM sites WHERE id=?", run["site_id"])
    log: list[str] = []

    def on_progress(e: dict) -> None:
        log.append(f"{e['event']:8} {e['url']}")
        db.ex(ctx.conn, "UPDATE runs SET pages_found=?, pages_fetched=?, pages_rendered=?, current_url=?, log=? "
              "WHERE id=?", e["found"], e["fetched"], e["rendered"], e["url"], db.dumps(log[-LOG_LINES:]), run_id)

    try:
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
        if latest and not page_diff(Doc.from_dict(db.loads(latest["items"])), doc):
            _finish(ctx, run_id, "no_change")  # same pages, titles, descriptions, sections: ordering noise only
            return
        version_id = sites.add_version(ctx, site["id"], doc, content, run_id)
        _finish(ctx, run_id, "published", version_id=version_id)
    except Exception as e:  # noqa: BLE001 — a run must always end with a recorded outcome
        _finish(ctx, run_id, "failed", error=f"{type(e).__name__}: {e}")
    finally:
        published = db.q1(ctx.conn, "SELECT published_at FROM sites WHERE id=?", site["id"])["published_at"]
        next_at = sites.later(ctx.settings.check_interval_h) if published else None
        db.ex(ctx.conn, "UPDATE sites SET checking_since=NULL, last_full_crawl_at=?, next_check_at=? WHERE id=?",
              db.now_iso(), next_at, site["id"])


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
