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


def test_app_provides_a_lazy_renderer(settings):
    from app.render import Renderer
    app = create_app(settings)
    with TestClient(app):
        renderer = app.state.ctx.renderer
        assert isinstance(renderer, Renderer)
        assert renderer._browser is None  # Chromium only starts when a page actually needs rendering


def test_render_can_be_disabled(tmp_path):
    from app.config import Settings
    app = create_app(Settings(db_path=str(tmp_path / "x.db"), render_enabled=False))
    with TestClient(app):
        assert app.state.ctx.renderer is None
