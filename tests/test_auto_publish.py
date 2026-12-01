"""REVIEW_BEFORE_PUBLISH flag: off (default) = the first crawl publishes immediately; on = draft + Publish button."""
from app import db, sites
from app.monitor import run_check
from tests.test_api import client_for, wait_for_run
from tests.test_crawler import acme


async def test_first_crawl_publishes_immediately_by_default(make_ctx):
    ctx = make_ctx(acme())
    site, _ = sites.create_site(ctx, "https://acme.test/", "auto")
    await run_check(ctx, site["id"], "submit")
    site = sites.get_site(ctx, "acme.test")
    assert site["published_at"] and site["next_check_at"]  # live and scheduled for monitoring
    assert sites.status(ctx, site) == "live"


async def test_review_mode_keeps_the_first_version_as_a_draft(make_ctx):
    ctx = make_ctx(acme(), review_before_publish=True)
    site, _ = sites.create_site(ctx, "https://acme.test/", "auto")
    await run_check(ctx, site["id"], "submit")
    assert sites.get_site(ctx, "acme.test")["published_at"] is None
    assert db.q1(ctx.conn, "SELECT COUNT(*) n FROM versions")["n"] == 1


def test_default_ui_has_no_publish_step(tmp_path):
    with client_for(tmp_path) as c:
        c.post("/api/sites", json={"url": "acme.test"})
        wait_for_run(c, "acme.test")
        assert c.get("/s/acme.test/llms.txt").status_code == 200  # hosted without anyone clicking Publish
        page = c.get("/sites/acme.test").text
        assert ">Publish<" not in page and "Draft" not in page and "draft" not in c.get("/").text


def test_review_mode_ui_shows_publish(tmp_path):
    with client_for(tmp_path, review_before_publish=True, owner_tokens=False) as c:
        c.post("/api/sites", json={"url": "acme.test"})
        wait_for_run(c, "acme.test")
        assert c.get("/s/acme.test/llms.txt").status_code == 404
        assert ">Publish<" in c.get("/sites/acme.test").text
