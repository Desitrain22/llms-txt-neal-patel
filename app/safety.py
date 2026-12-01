"""URL handling and SSRF protection. Every outbound request goes through safe_get (spec §8)."""
import asyncio
import ipaddress
import socket
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit

import httpx

from app.config import Settings


class UnsafeURL(ValueError):
    """The URL is malformed, unresolvable, or points somewhere we refuse to fetch."""


def normalize_url(raw: str) -> str:
    """Turn user input into a site root: 'scheme://host[:port]/' or, for a directory path, '.../docs/'."""
    raw = (raw or "").strip()
    if "://" not in raw:
        raw = "https://" + raw
    parts = urlsplit(raw)
    scheme = parts.scheme.lower()
    if scheme not in ("http", "https"):
        raise UnsafeURL("Only http and https URLs are supported.")
    try:
        port = parts.port
    except ValueError as e:
        raise UnsafeURL("That doesn't look like a website address.") from e
    if not parts.hostname:
        raise UnsafeURL("That doesn't look like a website address.")
    netloc = parts.hostname + (f":{port}" if port else "")
    # A directory path (".../docs/") scopes the site to that section, as the spec allows /docs/llms.txt.
    path = parts.path if parts.path.endswith("/") and parts.path != "/" else "/"
    return f"{scheme}://{netloc}{path}"


def strip_www(host: str) -> str:
    host = host.lower()
    return host[4:] if host.startswith("www.") else host


def site_key(root_url: str) -> str:
    """The site's identity in URLs and the database: host without www, plus any scope path."""
    parts = urlsplit(root_url)
    return strip_www(parts.hostname or "") + parts.path.rstrip("/")


def scope_path(root_url: str) -> str:
    return urlsplit(root_url).path or "/"


def in_scope(url: str, domains: set[str], path_prefix: str = "/") -> bool:
    """True if url's host is one of `domains` (or a subdomain) and its path is under `path_prefix`."""
    parts = urlsplit(url)
    host = strip_www(parts.hostname or "")
    if not any(host == d or host.endswith("." + d) for d in domains):
        return False
    return (parts.path or "/").startswith(path_prefix)


def check_host(host: str, port: int | None, settings: Settings, resolve=socket.getaddrinfo) -> None:
    """Refuse non-web ports and any host that resolves to a private, loopback or metadata address."""
    if settings.allow_private_hosts:
        return
    if port not in (None, 80, 443):
        raise UnsafeURL(f"Port {port} is not allowed.")
    try:
        infos = resolve(host, None)
    except (socket.gaierror, UnicodeError) as e:
        raise UnsafeURL(f"Could not resolve {host}.") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0].split("%")[0])
        if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
            ip = ip.ipv4_mapped
        if (ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast
                or ip.is_reserved or ip.is_unspecified):
            raise UnsafeURL(f"{host} resolves to a non-public address.")


@dataclass
class Fetched:
    url: str  # final URL after redirects
    status: int
    headers: dict[str, str] = field(default_factory=dict)
    text: str = ""
    content_type: str = ""


async def safe_get(client: httpx.AsyncClient, url: str, settings: Settings, *,
                   max_redirects: int = 5, max_bytes: int = 2_000_000,
                   resolve=socket.getaddrinfo) -> Fetched:
    """GET with redirects followed by hand, so every hop is re-checked; the body is capped at max_bytes."""
    headers = {"User-Agent": settings.user_agent, "Cache-Control": "no-cache",
               "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8"}
    for _ in range(max_redirects + 1):
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.hostname:
            raise UnsafeURL(f"Refusing to fetch {url}.")
        await asyncio.to_thread(check_host, parts.hostname, parts.port, settings, resolve)
        async with client.stream("GET", url, headers=headers, follow_redirects=False) as resp:
            if resp.status_code in (301, 302, 303, 307, 308) and "location" in resp.headers:
                url = urljoin(url, resp.headers["location"])
                continue
            body = bytearray()
            async for chunk in resp.aiter_bytes():
                body.extend(chunk)
                if len(body) >= max_bytes:
                    del body[max_bytes:]
                    break
            content_type = resp.headers.get("content-type", "").split(";")[0].strip().lower()
            encoding = resp.charset_encoding or "utf-8"
            try:
                text = bytes(body).decode(encoding, errors="replace")
            except LookupError:
                text = bytes(body).decode("utf-8", errors="replace")
            return Fetched(url=str(resp.url), status=resp.status_code,
                           headers={k.lower(): v for k, v in resp.headers.items()},
                           text=text, content_type=content_type)
    raise UnsafeURL("Too many redirects.")
