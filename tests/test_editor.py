"""Owner edits (D3): overrides regenerate from the stored crawl, create audit-trail versions, and survive re-crawls."""
from app import db, sites
from app.models import Override
from app.monitor import run_check
from tests.test_api import client_for, token_of, wait_for_run
from tests.test_crawler import acme

PRICING = "https://acme.test/pricing"


async def drafted(ctx):
    site, token = sites.create_site(ctx, "https://acme.test/", "auto")
    await run_check(ctx, site["id"], "submit")
    return sites.get_site(ctx, "acme.test"), token


def latest(ctx, site):
    return sites.latest_version(ctx, site["id"])


async def test_save_overrides_creates_edit_version(make_ctx):
    ctx = make_ctx(acme())
    site, _ = await drafted(ctx)
    number = sites.save_overrides(ctx, site, [Override(url=PRICING, title="Plans & pricing")], None, None)
    assert number == 2
    assert "[Plans & pricing](https://acme.test/pricing)" in latest(ctx, site)["content"]
    run = db.q1(ctx.conn, "SELECT * FROM runs WHERE version_id=?", latest(ctx, site)["id"])
    assert run["trigger"] == "edit" and run["status"] == "published"


async def test_save_reorder_only_creates_a_version(make_ctx):
    ctx = make_ctx(acme())
    site, _ = await drafted(ctx)
    from app.models import Doc
    doc = Doc.from_dict(db.loads(latest(ctx, site)["items"]))
    first = doc.sections[0]
    reordered = [Override(url=item.url, position=i) for i, item in enumerate(reversed(first.items))]
    assert sites.save_overrides(ctx, site, reordered, None, None) == 2
    new_doc = Doc.from_dict(db.loads(latest(ctx, site)["items"]))
    assert [i.url for i in new_doc.sections[0].items] == [i.url for i in reversed(first.items)]


async def test_save_identical_returns_none(make_ctx):
    ctx = make_ctx(acme())
    site, _ = await drafted(ctx)
    assert sites.save_overrides(ctx, site, [], None, None) is None


async def test_name_summary_and_hide(make_ctx):
    ctx = make_ctx(acme())
    site, _ = await drafted(ctx)
    sites.save_overrides(ctx, site, [Override(url=PRICING, hidden=True)], "Acme Inc", "Payments, simply.")
    content = latest(ctx, site)["content"]
    assert content.startswith("# Acme Inc\n\n> Payments, simply.") and PRICING not in content
    sites.save_overrides(ctx, sites.get_site(ctx, "acme.test"), [], "Acme Inc", "Payments, simply.")
    assert PRICING in latest(ctx, site)["content"]  # un-hidden


async def test_overrides_survive_next_crawl(make_ctx):
    ctx = make_ctx(acme())
    site, _ = await drafted(ctx)
    sites.save_overrides(ctx, site, [Override(url=PRICING, title="Plans & pricing")], None, None)
    run_id = await run_check(ctx, site["id"], "manual")
    assert db.q1(ctx.conn, "SELECT status FROM runs WHERE id=?", run_id)["status"] == "no_change"
    assert "[Plans & pricing]" in latest(ctx, site)["content"]


async def test_editor_rows_include_hidden_and_missing(make_ctx):
    ctx = make_ctx(acme())
    site, _ = await drafted(ctx)
    sites.save_overrides(ctx, site, [Override(url=PRICING, hidden=True),
                                     Override(url="https://acme.test/gone", title="Gone")], None, None)
    rows = sites.editor_rows(ctx, sites.get_site(ctx, "acme.test"))
    assert any(r["url"] == PRICING and r["hidden"] and r["title"] == "Pricing" for r in rows["hidden"])
    assert [r["url"] for r in rows["missing"]] == ["https://acme.test/gone"]
    assert rows["sections"] and all("items" in s for s in rows["sections"])


def test_put_overrides_api_requires_token(tmp_path):
    with client_for(tmp_path) as c:
        token = token_of(c.post("/api/sites", json={"url": "acme.test"}))
        wait_for_run(c, "acme.test")
        body = {"overrides": [{"url": PRICING, "title": "Plans"}], "name": "Acme Co"}
        assert c.put("/api/sites/acme.test/overrides", json=body).status_code == 401
        r = c.put("/api/sites/acme.test/overrides", json=body, headers={"Authorization": f"Bearer {token}"})
        assert r.status_code == 200 and r.json()["version"] == 2
        got = c.get("/api/sites/acme.test/overrides", headers={"Authorization": f"Bearer {token}"}).json()
        assert got["name"] == "Acme Co" and got["overrides"][0]["title"] == "Plans"


def test_patch_render_mode(tmp_path):
    with client_for(tmp_path) as c:
        token = token_of(c.post("/api/sites", json={"url": "acme.test"}))
        wait_for_run(c, "acme.test")
        auth = {"Authorization": f"Bearer {token}"}
        assert c.patch("/api/sites/acme.test", json={"render_mode": "always"}, headers=auth).json()["render_mode"] == \
            "always"
        assert c.patch("/api/sites/acme.test", json={"render_mode": "sometimes"}, headers=auth).status_code == 422


def test_manage_page_has_editor_and_save_works(tmp_path):
    with client_for(tmp_path) as c:
        token = token_of(c.post("/api/sites", json={"url": "acme.test"}))
        wait_for_run(c, "acme.test")
        assert c.get("/sites/acme.test/manage").status_code == 403
        page = c.get(f"/sites/acme.test/manage?token={token}").text
        assert 'id="editor"' in page and "Save changes" in page
        r = c.post("/sites/acme.test/manage/save", json={"overrides": [{"url": PRICING, "section": "Product"}],
                                                          "name": None, "summary": None})
        assert r.status_code == 200 and r.json()["version"] == 2
