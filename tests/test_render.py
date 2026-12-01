import http.server
import threading
from pathlib import Path

import pytest

from app.config import Settings
from app.crawler import crawl
from app.extract import parse_page
from app.render import Renderer, looks_empty, request_allowed
from tests.conftest import page

FIX = Path(__file__).parent / "fixtures"
SHELL = (FIX / "jsshell" / "index.html").read_text(encoding="utf-8")
SAAS = (FIX / "saas" / "index.html").read_text(encoding="utf-8")
NAV = '<a href="/pricing">Pricing</a><a href="/docs">Docs</a><a href="/signup">Sign up</a><a href="/about">About</a>'


class FakeRenderer:
    """Stands in for Chromium: returns the 'hydrated' HTML for a URL, or raises."""

    def __init__(self, pages: dict, fail: bool = False):
        self.pages, self.fail, self.calls = pages, fail, []

    async def render(self, url, settings):
        self.calls.append(url)
        if self.fail:
            raise RuntimeError("chromium crashed")
        return self.pages[url]


def hydrated(title):
    return page(title, "<p>" + "Real content rendered by JavaScript. " * 10 + "</p>", desc=f"{title} page", nav=NAV)


def shell_site():
    shell = SHELL
    return {"https://nimbus.test/": shell, "https://nimbus.test/pricing": shell, "https://nimbus.test/docs": shell,
            "https://nimbus.test/signup": shell, "https://nimbus.test/about": shell}


def rendered_pages():
    return {u: hydrated(u.rsplit("/", 1)[-1] or "Nimbus") for u in shell_site()}


def test_looks_empty_on_js_shell_but_not_on_real_page():
    shell = parse_page(SHELL, "https://nimbus.test/")
    assert looks_empty(shell, 0)
    saas = parse_page(SAAS, "https://acme.test/")
    assert not looks_empty(saas, 8)


async def test_crawl_auto_renders_empty_pages(make_ctx):
    ctx = make_ctx(shell_site())
    ctx.renderer = FakeRenderer(rendered_pages())
    result = await crawl("https://nimbus.test/", ctx=ctx, render_mode="auto")
    assert result.homepage_ok
    urls = {p.url for p in result.pages}
    assert {"https://nimbus.test/pricing", "https://nimbus.test/docs"} <= urls  # links only exist after rendering
    assert all(p.rendered for p in result.pages)
    assert next(p for p in result.pages if p.url.endswith("/pricing")).description == "pricing page"


async def test_auto_mode_does_not_render_server_rendered_pages(make_ctx):
    ctx = make_ctx(rendered_pages())  # the same site, but server-rendered: content arrives in the HTML
    ctx.renderer = FakeRenderer({})
    result = await crawl("https://nimbus.test/", ctx=ctx, render_mode="auto")
    assert ctx.renderer.calls == []
    assert result.pages and not any(p.rendered for p in result.pages)


def test_short_page_with_nav_is_not_a_shell():
    login = parse_page(page("Log in", "<p>Sign in</p>", nav=NAV), "https://nimbus.test/login")
    assert not looks_empty(login, 4)


async def test_crawl_always_mode_renders_everything_and_uses_lower_cap(make_ctx):
    ctx = make_ctx(shell_site(), max_pages_rendered=2)
    ctx.renderer = FakeRenderer(rendered_pages())
    result = await crawl("https://nimbus.test/", ctx=ctx, render_mode="always")
    assert len(result.pages) <= 2 and all(p.rendered for p in result.pages)


async def test_render_failure_falls_back_to_plain_html(make_ctx):
    ctx = make_ctx(shell_site())
    ctx.renderer = FakeRenderer({}, fail=True)
    result = await crawl("https://nimbus.test/", ctx=ctx, render_mode="auto")
    assert result.homepage_ok and result.pages == []  # nothing to follow, but no crash


def test_request_allowed_blocks_private_hosts_and_heavy_resources():
    strict = Settings(allow_private_hosts=False)
    cache = {}
    assert not request_allowed("http://169.254.169.254/latest", "document", strict, cache)
    assert not request_allowed("https://nimbus.test/hero.png", "image", Settings(allow_private_hosts=True), cache)
    assert request_allowed("https://nimbus.test/app.js", "script", Settings(allow_private_hosts=True), cache)
    assert request_allowed("data:text/plain,hi", "fetch", strict, cache)


@pytest.fixture
def local_spa():
    """A real HTTP server whose homepage only gets its links after JavaScript runs."""
    html = (b'<html><head><title>Live SPA</title></head><body><div id="root"></div><script>'
            b'document.getElementById("root").innerHTML = "<nav><a href=\\"/pricing\\">Pricing</a></nav>'
            b'<p>Hello from JavaScript, this paragraph only exists after rendering.</p>";</script></body></html>')

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200)
            self.send_header("content-type", "text/html")
            self.end_headers()
            self.wfile.write(html)

        def log_message(self, *a):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/"
    server.shutdown()


async def test_real_chromium_renders_javascript(local_spa):
    renderer = Renderer()
    try:
        html = await renderer.render(local_spa, Settings(allow_private_hosts=True))
    except Exception as e:  # browser not installed in this environment
        pytest.skip(f"Chromium unavailable: {e}")
    finally:
        await renderer.close()
    info = parse_page(html, local_spa)
    assert any(link.url.endswith("/pricing") for link in info.links)
    assert "Hello from JavaScript" in info.first_paragraph
