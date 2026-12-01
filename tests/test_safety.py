import socket

import httpx
import pytest

from app.config import Settings
from app.safety import UnsafeURL, check_host, in_scope, normalize_url, safe_get, site_key


def fake_resolve(table):
    """A getaddrinfo stand-in: host -> list of IP strings."""
    def resolve(host, port, *a, **k):
        if host not in table:
            raise socket.gaierror("unknown host")
        return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, 0)) for ip in table[host]]
    return resolve


SAFE = Settings(allow_private_hosts=False)


def test_normalize_url_variants():
    assert normalize_url("  HTTP://WWW.Example.COM/path?x=1#y ") == "http://www.example.com/"
    assert normalize_url("example.com") == "https://example.com/"
    assert normalize_url("https://example.com/docs/") == "https://example.com/docs/"
    assert normalize_url("http://localhost:8000/demo/acme/") == "http://localhost:8000/demo/acme/"
    for bad in ("ftp://x.com", "", "https://", "javascript:alert(1)"):
        with pytest.raises(UnsafeURL):
            normalize_url(bad)


def test_site_key_strips_www_and_keeps_scope_path():
    assert site_key("https://www.acme.com/") == "acme.com"
    assert site_key("https://acme.com/docs/") == "acme.com/docs"
    assert site_key("http://localhost:8000/demo/acme/") == "localhost/demo/acme"


def test_in_scope_subdomains_and_path():
    assert in_scope("https://docs.acme.com/x", {"acme.com"})
    assert in_scope("https://www.acme.com/x", {"acme.com"})
    assert not in_scope("https://notacme.com/x", {"acme.com"})
    assert in_scope("https://acme.com/docs/api", {"acme.com"}, "/docs/")
    assert not in_scope("https://acme.com/pricing", {"acme.com"}, "/docs/")


@pytest.mark.parametrize("host,ip", [
    ("loop.test", "127.0.0.1"), ("ten.test", "10.0.0.5"), ("meta.test", "169.254.169.254"),
    ("v6.test", "::1"), ("mapped.test", "::ffff:127.0.0.1"), ("zero.test", "0.0.0.0"),
])
def test_rejects_unsafe_targets(host, ip):
    with pytest.raises(UnsafeURL):
        check_host(host, None, SAFE, resolve=fake_resolve({host: [ip]}))


def test_rejects_nonstandard_port_and_unresolvable():
    with pytest.raises(UnsafeURL):
        check_host("ok.test", 8080, SAFE, resolve=fake_resolve({"ok.test": ["93.184.216.34"]}))
    with pytest.raises(UnsafeURL):
        check_host("nope.test", None, SAFE, resolve=fake_resolve({}))


def test_allows_public_host():
    check_host("ok.test", 443, SAFE, resolve=fake_resolve({"ok.test": ["93.184.216.34"]}))


async def test_safe_get_rechecks_redirect_hops():
    def handler(req):
        return httpx.Response(302, headers={"location": "http://meta.test/latest"})
    resolve = fake_resolve({"ok.test": ["93.184.216.34"], "meta.test": ["169.254.169.254"]})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        with pytest.raises(UnsafeURL):
            await safe_get(client, "https://ok.test/", SAFE, resolve=resolve)


async def test_safe_get_follows_safe_redirect_and_reports_final_url():
    def handler(req):
        if req.url.path == "/":
            return httpx.Response(301, headers={"location": "/home"})
        return httpx.Response(200, text="<p>hi</p>", headers={"content-type": "text/html; charset=utf-8"})
    resolve = fake_resolve({"ok.test": ["93.184.216.34"]})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        f = await safe_get(client, "https://ok.test/", SAFE, resolve=resolve)
    assert f.status == 200 and f.url == "https://ok.test/home" and "hi" in f.text
    assert f.content_type == "text/html"


async def test_safe_get_caps_body_and_sends_headers():
    seen = {}
    def handler(req):
        seen.update(req.headers)
        return httpx.Response(200, content=b"a" * 5000, headers={"content-type": "text/html"})
    resolve = fake_resolve({"ok.test": ["93.184.216.34"]})
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        f = await safe_get(client, "https://ok.test/", SAFE, resolve=resolve, max_bytes=1000)
    assert len(f.text) <= 1000
    assert seen["cache-control"] == "no-cache"
    assert seen["user-agent"].startswith("LlmsTxtGenerator/1.0")
