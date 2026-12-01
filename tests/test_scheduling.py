"""Scheduled monitoring: due sites, fingerprint shortcut, safety guard, held updates, restart recovery."""
import asyncio
from datetime import datetime, timedelta, timezone

from app import db, sites
from app.monitor import due_sites, loop, recover_stale, run_check
from tests.test_crawler import acme


def iso(days: float = 0, seconds: float = 0) -> str:
    return (datetime.now(timezone.utc) + timedelta(days=days, seconds=seconds)).isoformat(timespec="seconds")


async def published_site(ctx):
    site, _ = sites.create_site(ctx, "https://acme.test/", "auto")
    await run_check(ctx, site["id"], "submit")
    sites.publish(ctx, sites.get_site(ctx, "acme.test"))
    db.ex(ctx.conn, "UPDATE sites SET next_check_at=? WHERE id=?", iso(seconds=-5), site["id"])
    return sites.get_site(ctx, "acme.test")


def status_of(ctx, run_id):
    return db.q1(ctx.conn, "SELECT status FROM runs WHERE id=?", run_id)["status"]


async def test_due_sites_only_published_and_due_and_unleased(make_ctx):
    ctx = make_ctx(acme())
    site = await published_site(ctx)
    draft, _ = sites.create_site(ctx, "https://draft.test/", "auto")
    db.ex(ctx.conn, "UPDATE sites SET next_check_at=? WHERE id=?", iso(seconds=-5), draft["id"])
    later, _ = sites.create_site(ctx, "https://later.test/", "auto")
    db.ex(ctx.conn, "UPDATE sites SET published_at=?, next_check_at=? WHERE id=?", iso(), iso(days=1), later["id"])
    assert due_sites(ctx) == [site["id"]]
    db.ex(ctx.conn, "UPDATE sites SET checking_since=? WHERE id=?", iso(), site["id"])
    assert due_sites(ctx) == []  # leased: a check is already running


async def test_scheduled_run_skips_when_fingerprint_same(make_ctx):
    log = []
    ctx = make_ctx(acme(), log=log)
    site = await published_site(ctx)
    log.clear()
    run_id = await run_check(ctx, site["id"], "scheduled")
    assert status_of(ctx, run_id) == "no_change"
    assert "https://acme.test/pricing" not in log  # only the cheap signals were fetched
    assert "https://acme.test/robots.txt" in log
    assert db.q1(ctx.conn, "SELECT next_check_at FROM sites WHERE id=?", site["id"])["next_check_at"] > iso()


async def test_scheduled_run_full_crawls_after_7_days(make_ctx):
    log = []
    ctx = make_ctx(acme(), log=log)
    site = await published_site(ctx)
    db.ex(ctx.conn, "UPDATE sites SET last_full_crawl_at=? WHERE id=?", iso(days=-8), site["id"])
    log.clear()
    await run_check(ctx, site["id"], "scheduled")
    assert "https://acme.test/pricing" in log


async def test_scheduled_run_full_crawls_when_the_site_changed(make_ctx):
    pages = acme()
    ctx = make_ctx(pages)
    site = await published_site(ctx)
    from tests.conftest import page
    pages["https://acme.test/sitemap-pages.xml"] = pages["https://acme.test/sitemap-pages.xml"].replace(
        "</urlset>", "<url><loc>https://acme.test/security</loc></url></urlset>")
    pages["https://acme.test/security"] = page("Security | Acme", desc="How we protect your data.")
    run_id = await run_check(ctx, site["id"], "scheduled")
    assert status_of(ctx, run_id) == "published"
    assert "security" in sites.latest_version(ctx, site["id"])["content"]


async def test_item_drop_over_50pct_is_held_and_live_untouched(make_ctx):
    pages = acme()
    ctx = make_ctx(pages)
    site = await published_site(ctx)
    live = sites.latest_version(ctx, site["id"])["content"]
    for url in list(pages):  # a bot wall: everything but the homepage now 403s
        if url not in ("https://acme.test/", "https://acme.test/robots.txt"):
            pages[url] = (403, "blocked")
    run_id = await run_check(ctx, site["id"], "manual")
    assert status_of(ctx, run_id) == "held"
    assert sites.latest_version(ctx, site["id"])["content"] == live
    site = sites.get_site(ctx, "acme.test")
    assert "down from" in site["held_reason"]
    assert db.loads(db.q1(ctx.conn, "SELECT candidate FROM runs WHERE id=?", run_id)["candidate"])["content"]
    assert sites.status(ctx, site) == "held"


async def test_accept_held_publishes_candidate(make_ctx):
    pages = acme()
    ctx = make_ctx(pages)
    site = await published_site(ctx)
    for url in list(pages):
        if "docs" in url or "blog" in url or "legal" in url or "about" in url or "product" in url:
            pages[url] = (404, "gone")
    run_id = await run_check(ctx, site["id"], "manual")
    assert status_of(ctx, run_id) == "held"
    number = sites.accept_held(ctx, sites.get_site(ctx, "acme.test"), run_id)
    assert number == 2
    assert sites.get_site(ctx, "acme.test")["held_reason"] is None
    assert status_of(ctx, run_id) == "accepted"


async def test_failed_crawl_never_touches_live_file(make_ctx):
    pages = acme()
    ctx = make_ctx(pages)
    site = await published_site(ctx)
    pages["https://acme.test/"] = (503, "down")
    run_id = await run_check(ctx, site["id"], "manual")
    assert status_of(ctx, run_id) == "failed"
    assert sites.latest_version(ctx, site["id"])["number"] == 1


async def test_recover_stale_marks_running_failed(make_ctx):
    ctx = make_ctx(acme())
    site, _ = sites.create_site(ctx, "https://acme.test/", "auto")
    from app.monitor import begin_run
    run_id = begin_run(ctx, site["id"], "scheduled")  # the process "dies" here
    assert recover_stale(ctx) == 1
    run = db.q1(ctx.conn, "SELECT * FROM runs WHERE id=?", run_id)
    assert run["status"] == "failed" and "restart" in run["error"]
    assert sites.get_site(ctx, "acme.test")["checking_since"] is None


async def test_loop_runs_due_sites_then_stops(make_ctx):
    ctx = make_ctx(acme(), tick_s=0.05)
    site = await published_site(ctx)
    stop = asyncio.Event()
    task = asyncio.create_task(loop(ctx, stop))
    for _ in range(100):
        await asyncio.sleep(0.05)
        if db.q1(ctx.conn, "SELECT 1 FROM runs WHERE site_id=? AND trigger='scheduled' AND status!='running'",
                 site["id"]):
            break
    stop.set()
    await asyncio.wait_for(task, 2)
    assert db.q1(ctx.conn, "SELECT status FROM runs WHERE trigger='scheduled'")["status"] == "no_change"
