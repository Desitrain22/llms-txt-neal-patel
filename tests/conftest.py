"""Shared fixtures: settings, a fake website served by httpx.MockTransport, and a Ctx wired to it."""
import httpx
import pytest

from app import db
from app.config import Settings
from app.context import Ctx


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(db_path=str(tmp_path / "test.db"), allow_private_hosts=False)


def site_transport(pages: dict, log: list | None = None) -> httpx.MockTransport:
    """Serve a fake web: {url: html | (status, body) | (status, body, content_type)}. Unknown URLs → 404.

    URLs are matched without query strings; every request URL is appended to `log` if given.
    """
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url).split("?")[0]
        if log is not None:
            log.append(url)
        entry = pages.get(url)
        if entry is None:
            return httpx.Response(404, text="not found", headers={"content-type": "text/html"})
        if isinstance(entry, str):
            entry = (200, entry)
        status, body = entry[0], entry[1]
        ctype = entry[2] if len(entry) > 2 else (
            "text/plain" if url.endswith(".txt") else "application/xml" if url.endswith(".xml") else "text/html")
        if 300 <= status < 400:
            return httpx.Response(status, headers={"location": body})
        return httpx.Response(status, text=body, headers={"content-type": f"{ctype}; charset=utf-8"})
    return httpx.MockTransport(handler)


@pytest.fixture
def make_ctx(tmp_path):
    """Build a Ctx whose HTTP client serves `pages`; DNS checks are skipped (allow_private_hosts)."""
    made = []

    def _make(pages: dict, log: list | None = None, **overrides) -> Ctx:
        base = dict(db_path=str(tmp_path / "ctx.db"), allow_private_hosts=True, rate_per_domain=1000.0,
                    crawl_timeout_s=30)
        base.update(overrides)
        conn = db.connect(base["db_path"])
        db.init_db(conn)
        ctx = Ctx(settings=Settings(**base), conn=conn,
                  client=httpx.AsyncClient(transport=site_transport(pages, log)))
        made.append(ctx)
        return ctx

    yield _make
    for ctx in made:
        ctx.conn.close()


def page(title: str, body: str = "", desc: str = "", nav: str = "", footer: str = "") -> str:
    """Tiny HTML builder for fixtures."""
    meta = f'<meta name="description" content="{desc}">' if desc else ""
    return (f"<html><head><title>{title}</title>{meta}</head><body>"
            f"<header><nav>{nav}</nav></header><main>{body}</main><footer>{footer}</footer></body></html>")
