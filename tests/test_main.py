from fastapi.testclient import TestClient

from app.main import create_app


def test_healthz(settings):
    with TestClient(create_app(settings)) as client:
        r = client.get("/healthz")
        assert r.status_code == 200
        assert r.json() == {"ok": True}


def test_home_renders(settings):
    with TestClient(create_app(settings)) as client:
        r = client.get("/")
        assert r.status_code == 200
        assert "llms.txt Generator" in r.text
