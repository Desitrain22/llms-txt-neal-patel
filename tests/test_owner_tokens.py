"""OWNER_TOKENS feature flag: on (default) = private manage link gates owner actions; off = open mode."""
from tests.test_api import client_for, wait_for_run


def test_open_mode_lets_anyone_publish_crawl_and_edit(tmp_path):
    with client_for(tmp_path, owner_tokens=False) as c:
        c.post("/api/sites", json={"url": "acme.test"})
        wait_for_run(c, "acme.test")
        assert c.post("/api/sites/acme.test/publish").status_code == 200  # no token needed
        assert c.put("/api/sites/acme.test/overrides", json={"name": "Acme Co"}).json()["version"] == 2
        assert c.get("/sites/acme.test/manage").status_code == 200
        page = c.get("/sites/acme.test").text
        assert "Crawl now" in page and "Save your private manage link" not in page
        assert c.post("/api/sites/acme.test/crawl").status_code == 202


def test_owner_tokens_are_on_by_default(tmp_path):
    with client_for(tmp_path) as c:
        c.post("/api/sites", json={"url": "acme.test"})
        wait_for_run(c, "acme.test")
        assert c.post("/api/sites/acme.test/publish").status_code == 401
        assert c.get("/sites/acme.test/manage").status_code == 403
