"""The install card and connection check: D1's one owner step (point {site}/llms.txt at our hosted file)."""
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import demo, monitor, sites
from tests.test_api import client_for, token_of, wait_for_run
from tests.test_crawler import acme

THEIRS = "https://acme.test/llms.txt"
HOSTED = "http://localhost:8000/s/acme.test/llms.txt"  # the default APP_URL


async def published(make_ctx, pages: dict):
    """Crawl and publish acme.test; returns (ctx, site, our llms.txt content)."""
    ctx = make_ctx(pages)
    site, _ = sites.create_site(ctx, "https://acme.test/", "auto")
    await monitor.run_check(ctx, site["id"], "submit")
    sites.publish(ctx, site)
    return ctx, sites.get_site(ctx, "acme.test"), sites.latest_version(ctx, site["id"])["content"]


async def test_connected_when_their_llms_txt_is_ours(make_ctx):
    pages = acme()
    ctx, site, ours = await published(make_ctx, pages)
    pages[THEIRS] = ours + "\n\n"  # a proxy or a manual upload; trailing whitespace doesn't matter
    result = await sites.check_connection(ctx, site)
    assert result == {"connected": True, "url": THEIRS, "status": 200, "reason": "Serving the current hosted file"}


async def test_not_connected_when_their_llms_txt_differs(make_ctx):
    pages = acme()
    ctx, site, _ = await published(make_ctx, pages)
    pages[THEIRS] = "# Acme\n\n> Hand-written, months old.\n"
    result = await sites.check_connection(ctx, site)
    assert not result["connected"] and result["status"] == 200
    assert result["reason"] == "Found an llms.txt, but it isn't ours (or is out of date)"


async def test_not_connected_when_missing(make_ctx):
    ctx, site, _ = await published(make_ctx, acme())
    result = await sites.check_connection(ctx, site)
    assert not result["connected"] and result["status"] == 404
    assert result["reason"] == f"No llms.txt at {THEIRS} (HTTP 404)"


async def test_redirect_to_our_hosted_url_counts_as_connected(make_ctx):
    pages = acme()
    ctx, site, ours = await published(make_ctx, pages)
    pages[THEIRS] = (302, HOSTED)
    pages[HOSTED] = ours
    result = await sites.check_connection(ctx, site)
    assert result["connected"] and result["status"] == 200


async def test_unreachable_never_raises(make_ctx):
    pages = acme()
    ctx, site, _ = await published(make_ctx, pages)
    pages[THEIRS] = (302, "ftp://acme.test/llms.txt")  # safe_get refuses this hop
    result = await sites.check_connection(ctx, site)
    assert result == {"connected": False, "url": THEIRS, "status": None, "reason": f"Couldn't reach {THEIRS}"}


def test_install_card_only_once_published_and_check_button_renders_result(tmp_path):
    pages = acme()
    with client_for(tmp_path, pages=pages, review_before_publish=True) as c:
        token = token_of(c.post("/api/sites", json={"url": "acme.test"}))
        wait_for_run(c, "acme.test")
        assert "vercel.json" not in c.get("/sites/acme.test").text  # draft: nothing to point at yet
        c.post("/api/sites/acme.test/publish", headers={"Authorization": f"Bearer {token}"})
        card = c.get("/sites/acme.test").text
        assert "vercel.json" in card and "_redirects" in card and "proxy_pass" in card
        assert f'"destination": "{HOSTED}"' in card and 'hx-post="/sites/acme.test/check-connection"' in card
        missing = c.post("/sites/acme.test/check-connection")
        assert missing.status_code == 200 and "✗" in missing.text and "HTTP 404" in missing.text
        pages[THEIRS] = c.get("/s/acme.test/llms.txt").text
        assert "✓" in c.post("/sites/acme.test/check-connection").text


def test_connection_json_endpoint(tmp_path):
    with client_for(tmp_path) as c:
        token = token_of(c.post("/api/sites", json={"url": "acme.test"}))
        wait_for_run(c, "acme.test")
        c.post("/api/sites/acme.test/publish", headers={"Authorization": f"Bearer {token}"})
        r = c.get("/api/sites/acme.test/connection")
        assert r.status_code == 200
        assert r.json() == {"connected": False, "url": THEIRS, "status": 404,
                            "reason": f"No llms.txt at {THEIRS} (HTTP 404)"}
        missing = c.get("/api/sites/nope.test/connection")
        assert missing.status_code == 404 and missing.json()["error"]["code"] == "not_found"


def test_demo_site_has_the_redirect_installed():
    app = FastAPI()
    app.include_router(demo.router)
    r = TestClient(app).get("/demo/acme/llms.txt", follow_redirects=False)
    assert r.status_code == 302 and r.headers["location"] == "/s/testserver/demo/acme/llms.txt"
