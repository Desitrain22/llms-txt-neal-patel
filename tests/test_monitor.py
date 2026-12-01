import pytest

from app import db, monitor, sites
from app.monitor import AlreadyRunning, begin_run, run_check
from tests.test_crawler import acme


def new_site(ctx, url="https://acme.test/"):
    site, token = sites.create_site(ctx, url, "auto")
    return site, token


async def test_first_run_creates_v1_draft(make_ctx):
    ctx = make_ctx(acme(), review_before_publish=True)
    site, token = new_site(ctx)
    assert token and len(token) >= 30
    run_id = await run_check(ctx, site["id"], "submit")
    run = db.q1(ctx.conn, "SELECT * FROM runs WHERE id=?", run_id)
    assert run["status"] == "published" and run["finished_at"] and run["pages_fetched"] >= 5
    assert db.loads(run["crawl"])["homepage_ok"] is True
    versions = db.q(ctx.conn, "SELECT * FROM versions WHERE site_id=?", site["id"])
    assert [v["number"] for v in versions] == [1]
    assert versions[0]["content"].startswith("# Acme")
    site = sites.get_site(ctx, "acme.test")
    assert site["published_at"] is None and site["checking_since"] is None


async def test_second_identical_run_is_no_change(make_ctx):
    ctx = make_ctx(acme())
    site, _ = new_site(ctx)
    await run_check(ctx, site["id"], "submit")
    run_id = await run_check(ctx, site["id"], "manual")
    assert db.q1(ctx.conn, "SELECT status FROM runs WHERE id=?", run_id)["status"] == "no_change"
    assert db.q1(ctx.conn, "SELECT COUNT(*) n FROM versions")["n"] == 1


async def test_homepage_403_marks_run_failed(make_ctx):
    ctx = make_ctx(acme(**{"https://acme.test/": (403, "blocked")}))
    site, _ = new_site(ctx)
    run_id = await run_check(ctx, site["id"], "submit")
    run = db.q1(ctx.conn, "SELECT * FROM runs WHERE id=?", run_id)
    assert run["status"] == "failed" and "403" in run["error"]
    assert db.q1(ctx.conn, "SELECT COUNT(*) n FROM versions")["n"] == 0


async def test_lease_released_after_exception(make_ctx, monkeypatch):
    ctx = make_ctx(acme())
    site, _ = new_site(ctx)

    async def boom(*a, **k):
        raise RuntimeError("crawler exploded")
    monkeypatch.setattr(monitor, "crawl", boom)
    run_id = await run_check(ctx, site["id"], "submit")
    run = db.q1(ctx.conn, "SELECT * FROM runs WHERE id=?", run_id)
    assert run["status"] == "failed" and "exploded" in run["error"]
    assert sites.get_site(ctx, "acme.test")["checking_since"] is None


async def test_begin_run_refuses_a_second_concurrent_run(make_ctx):
    ctx = make_ctx(acme())
    site, _ = new_site(ctx)
    first = begin_run(ctx, site["id"], "manual")
    with pytest.raises(AlreadyRunning) as e:
        begin_run(ctx, site["id"], "manual")
    assert e.value.run_id == first


async def test_progress_is_written_to_the_run(make_ctx):
    ctx = make_ctx(acme())
    site, _ = new_site(ctx)
    run_id = await run_check(ctx, site["id"], "submit")
    run = db.q1(ctx.conn, "SELECT * FROM runs WHERE id=?", run_id)
    log = db.loads(run["log"])
    assert run["pages_found"] >= run["pages_fetched"] >= 5
    assert any("pricing" in line for line in log)
    evidence = db.loads(run["pages"])
    assert {"url", "status", "fetched_at", "sha256", "rendered"} <= set(evidence[0])


async def test_publish_schedules_next_check(make_ctx):
    ctx = make_ctx(acme())
    site, _ = new_site(ctx)
    await run_check(ctx, site["id"], "submit")
    sites.publish(ctx, sites.get_site(ctx, "acme.test"))
    site = sites.get_site(ctx, "acme.test")
    assert site["published_at"] and site["next_check_at"] > site["published_at"]


async def test_reorder_only_is_no_change(make_ctx):
    pages = acme()
    ctx = make_ctx(pages)
    site, _ = new_site(ctx)
    await run_check(ctx, site["id"], "submit")
    # Same pages, same text; a new homepage link lifts the old post past Terms, so Optional reorders.
    from tests.conftest import page
    from tests.test_crawler import FOOT, NAV
    pages["https://acme.test/"] = page("Acme | Payments", '<p>Acme is a payments platform for online marketplaces.</p>'
                                       '<a href="/blog">Blog</a><a href="/blog/2019/old-post">Old post</a>',
                                       desc="Payments for marketplaces.", nav=NAV, footer=FOOT)
    run_id = await run_check(ctx, site["id"], "manual")
    assert db.q1(ctx.conn, "SELECT status FROM runs WHERE id=?", run_id)["status"] == "no_change"
    assert db.q1(ctx.conn, "SELECT COUNT(*) n FROM versions")["n"] == 1
