import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import db, demo, sites
from app.config import Settings
from app.context import Ctx
from app.monitor import run_check

ROOT = "http://demo.test/demo/acme/"


def demo_ctx(tmp_path) -> Ctx:
    """A Ctx whose HTTP client talks to the demo site in-process (no network)."""
    demo_app = FastAPI()
    demo_app.include_router(demo.router)
    conn = db.connect(str(tmp_path / "demo.db"))
    db.init_db(conn)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=demo_app), base_url="http://demo.test")
    return Ctx(settings=Settings(allow_private_hosts=True, rate_per_domain=1000.0), conn=conn, client=client)


def test_demo_revisions_change_content():
    demo.STATE["rev"] = 1
    app = FastAPI()
    app.include_router(demo.router)
    c = TestClient(app)
    assert "webhooks" not in c.get("/demo/acme/docs").text
    assert c.get("/demo/acme/careers").status_code == 200
    assert c.post("/demo/acme/_next", follow_redirects=False).status_code == 303
    assert demo.STATE["rev"] == 2 and "webhooks" in c.get("/demo/acme/docs").text
    c.post("/demo/acme/_next")
    assert demo.STATE["rev"] == 3 and c.get("/demo/acme/careers").status_code == 404
    c.post("/demo/acme/_next")
    assert demo.STATE["rev"] == 1  # wraps around
    assert c.get("/demo/acme/sitemap.xml").headers["content-type"].startswith("application/xml")


async def test_demo_crawled_three_times_gives_three_versions_and_real_diffs(tmp_path):
    demo.STATE["rev"] = 1
    ctx = demo_ctx(tmp_path)
    site, _ = sites.create_site(ctx, ROOT, "auto")
    assert site["domain"] == "demo.test/demo/acme"
    for _ in range(3):
        await run_check(ctx, site["id"], "manual")
        demo.STATE["rev"] += 1
    numbers = [v["number"] for v in db.q(ctx.conn, "SELECT number FROM versions ORDER BY number")]
    assert numbers == [1, 2, 3]
    v1_to_v3 = sites.diff_versions(ctx, site, "original", "latest")
    kinds = {(c["change"], c.get("url", "").rsplit("/", 1)[-1]) for c in v1_to_v3["pages"]}
    assert ("added", "webhooks") in kinds and ("removed", "careers") in kinds
    assert v1_to_v3["from_version"] == 1 and v1_to_v3["to_version"] == 3
    v2_to_v3 = sites.diff_versions(ctx, site, "previous", "latest")
    assert v2_to_v3["from_version"] == 2 and v2_to_v3["summary"]["removed"] >= 1
    assert any(line["op"] == "-" for hunk in v2_to_v3["hunks"] for line in hunk["lines"])
    demo.STATE["rev"] = 1
