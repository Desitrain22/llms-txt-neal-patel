import time

from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from tests.conftest import site_transport
from tests.test_crawler import acme


def client_for(tmp_path, pages=None, **kw):
    settings = Settings(db_path=str(tmp_path / "api.db"), allow_private_hosts=kw.pop("allow_private_hosts", True),
                        rate_per_domain=1000.0, tick_s=3600, **kw)
    return TestClient(create_app(settings, transport=site_transport(pages or acme())))


def wait_for_run(client, domain, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        site = client.get(f"/api/sites/{domain}").json()
        if site["status"] != "running":
            return site
        time.sleep(0.05)
    raise AssertionError("run did not finish")


def token_of(response) -> str:
    return response.json()["manage_url"].split("token=")[1]


def test_post_api_sites_201_then_200_for_same_domain(tmp_path):
    with client_for(tmp_path) as c:
        r = c.post("/api/sites", json={"url": "https://www.acme.test/pricing"})
        assert r.status_code == 201
        body = r.json()
        assert body["site"]["domain"] == "acme.test" and body["run_id"]
        assert "/sites/acme.test/manage?token=" in body["manage_url"]
        wait_for_run(c, "acme.test")
        again = c.post("/api/sites", json={"url": "acme.test"})
        assert again.status_code == 200 and "manage_url" not in again.json()


def test_post_api_sites_422_on_unsafe_url(tmp_path):
    with client_for(tmp_path, allow_private_hosts=False) as c:
        for bad in ("http://127.0.0.1/", "ftp://acme.test", "http://169.254.169.254/latest"):
            r = c.post("/api/sites", json={"url": bad})
            assert r.status_code == 422, bad
            assert r.json()["error"]["code"] == "invalid_url"
        r = c.post("/api/sites", json={"nope": 1})
        assert r.status_code == 422 and r.json()["error"]["code"] == "validation_error"


def test_hosted_route_404_until_published_then_text_plain(tmp_path):
    with client_for(tmp_path) as c:
        token = token_of(c.post("/api/sites", json={"url": "acme.test"}))
        site = wait_for_run(c, "acme.test")
        assert site["status"] == "draft" and site["latest_version"]["number"] == 1
        assert c.get("/s/acme.test/llms.txt").status_code == 404
        assert c.post("/api/sites/acme.test/publish").status_code == 401
        assert c.post("/api/sites/acme.test/publish", headers={"Authorization": f"Bearer {token}"}).status_code == 200
        r = c.get("/s/acme.test/llms.txt")
        assert r.status_code == 200 and r.headers["content-type"].startswith("text/plain")
        assert r.text.startswith("# Acme")


def test_runs_and_versions_endpoints(tmp_path):
    with client_for(tmp_path) as c:
        c.post("/api/sites", json={"url": "acme.test"})
        wait_for_run(c, "acme.test")
        runs = c.get("/api/sites/acme.test/runs").json()["runs"]
        assert runs[0]["status"] == "published" and runs[0]["trigger"] == "submit"
        run = c.get(f"/api/sites/acme.test/runs/{runs[0]['id']}").json()
        assert run["pages_fetched"] >= 5
        versions = c.get("/api/sites/acme.test/versions").json()["versions"]
        assert versions[0]["number"] == 1
        v1 = c.get("/api/sites/acme.test/versions/1").json()
        assert v1["content"].startswith("# Acme") and v1["doc"]["sections"]
        missing = c.get("/api/sites/nope.test")
        assert missing.status_code == 404 and missing.json()["error"]["code"] == "not_found"


def test_web_submit_flow_and_site_page(tmp_path):
    with client_for(tmp_path) as c:
        r = c.post("/submit", data={"url": "acme.test", "render_mode": "auto"}, follow_redirects=False)
        assert r.status_code == 303 and r.headers["location"].startswith("/sites/acme.test?token=")
        page = c.get(r.headers["location"])
        assert page.status_code == 200 and "manage link" in page.text.lower()
        wait_for_run(c, "acme.test")
        page = c.get("/sites/acme.test")
        assert "Pricing" in page.text and "/s/acme.test/llms.txt" in page.text
        assert "acme.test" in c.get("/").text


def test_web_submit_bad_url_shows_error(tmp_path):
    with client_for(tmp_path, allow_private_hosts=False) as c:
        r = c.post("/submit", data={"url": "http://10.0.0.1/", "render_mode": "auto"})
        assert r.status_code == 422 and "non-public" in r.text
