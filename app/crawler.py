"""Best-first crawl: find the pages an agent would care about, not every page (spec §4)."""
import asyncio
import hashlib
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from app.context import Ctx
from app.db import now_iso
from app.extract import parse_page
from app.models import CrawlResult, Page, PageInfo
from app.render import looks_empty
from app.safety import Fetched, UnsafeURL, in_scope, safe_get, scope_path, site_key, strip_www

ACTION_WORDS = {
    "signup", "sign-up", "register", "get-started", "start", "trial", "demo", "pricing", "plans", "login",
    "log-in", "signin", "sign-in", "contact", "contact-sales", "book", "docs", "documentation", "api",
    "developers", "support", "help",
}
ASSET_EXT = (".pdf", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".webp", ".ico", ".css", ".js", ".zip", ".mp4",
             ".mp3", ".woff", ".woff2", ".xml", ".json", ".txt", ".gz", ".dmg", ".exe", ".rss", ".atom")
SIGNAL_POINTS = {"nav": 5, "footer": 2, "home": 2, "sitemap": 1}
WHERE_SIGNAL = {"nav": "nav", "footer": "footer", "body": "home"}
CONCURRENCY = 4
MAX_CANDIDATES = 2000
MAX_SITEMAP_URLS = 500
HOME_ALIASES = {"/home", "/index", "/index.html", "/index.php", "/en", "/en-us"}  # the homepage under another name


def score(signals: list[str], inlinks: int, depth: int, action: bool) -> float:
    """Additive and explainable: placement + action words + popularity − depth."""
    s = sum(SIGNAL_POINTS.get(sig, 0) for sig in set(signals))
    s += 3 if action else 0
    s += min(inlinks * 0.5, 3)
    s -= max(0, depth - 1)
    return s


def is_action(url: str, text: str) -> bool:
    """Is this page itself an action (pricing, sign up, docs home)? Judged by its slug or its link text only,
    so every page *under* /docs/ doesn't get the bonus."""
    slug = next((s for s in reversed(urlsplit(url).path.lower().split("/")) if s), "")
    slug = re.sub(r"\.(html?|php|aspx?)$", "", slug)
    phrase = text.lower().strip().replace(" ", "-")
    return slug in ACTION_WORDS or phrase in ACTION_WORDS or any(w in ACTION_WORDS for w in text.lower().split())


def clean_url(url: str) -> str:
    """Drop query and fragment so /pricing?ref=nav and /pricing are one page."""
    p = urlsplit(url)
    return f"{p.scheme}://{p.netloc.lower()}{p.path or '/'}"


def page_key(url: str) -> str:
    """Identity for de-duplication: www.acme.com/docs/ and acme.com/docs are the same page."""
    p = urlsplit(url)
    return strip_www(p.hostname or "") + (p.path.rstrip("/") or "/")


@dataclass
class Candidate:
    url: str
    signals: set[str] = field(default_factory=set)
    link_text: str = ""
    inlinks: int = 0

    def depth(self, prefix: str) -> int:
        path = urlsplit(self.url).path
        rest = path[len(prefix):] if path.startswith(prefix) else path
        return len([s for s in rest.split("/") if s])

    def score(self, prefix: str) -> float:
        action = is_action(self.url, self.link_text)
        return score(list(self.signals | ({"action"} if action else set())), self.inlinks, self.depth(prefix), action)


class Robots:
    """Per-host robots.txt, fetched lazily once per crawl. Unreachable robots.txt means allow-all."""

    def __init__(self, ctx: Ctx):
        self.ctx, self.cache, self.texts = ctx, {}, {}

    async def get(self, url: str) -> RobotFileParser:
        p = urlsplit(url)
        base = f"{p.scheme}://{p.netloc}"
        if base not in self.cache:
            rp = RobotFileParser()
            try:
                f = await safe_get(self.ctx.client, base + "/robots.txt", self.ctx.settings, max_bytes=500_000)
                if f.status == 200:
                    self.texts[base] = f.text
                    rp.parse(f.text.splitlines())
                else:
                    rp.allow_all = True
            except Exception:
                rp.allow_all = True
            self.cache[base] = rp
        return self.cache[base]

    async def allowed(self, url: str) -> bool:
        return (await self.get(url)).can_fetch(self.ctx.settings.user_agent, url)


def disallowed_prefixes(robots_text: str) -> list[str]:
    """The Disallow paths in the `User-agent: *` group, for the llms.txt details block."""
    out, applies = [], False
    for raw in robots_text.splitlines():
        line = raw.split("#")[0].strip()
        if ":" not in line:
            continue
        key, value = (s.strip() for s in line.split(":", 1))
        key = key.lower()
        if key == "user-agent":
            applies = value == "*"
        elif key == "disallow" and applies and value and value not in out:
            out.append(value)
    return out[:10]


class Pacer:
    """Space requests to the same host at least 1/rate seconds apart."""

    def __init__(self, rate: float):
        self.gap, self.next_at, self.lock = 1.0 / max(rate, 0.01), {}, asyncio.Lock()

    async def wait(self, url: str) -> None:
        host = urlsplit(url).netloc
        async with self.lock:
            now = time.monotonic()
            at = max(now, self.next_at.get(host, now))
            self.next_at[host] = at + self.gap
        await asyncio.sleep(at - now)


async def read_sitemaps(ctx: Ctx, urls: list[str]) -> list[tuple[str, str]]:
    """Return (url, lastmod) pairs from sitemaps, following one level of sitemap indexes."""
    found, queue, seen = [], list(urls), set()
    while queue and len(found) < MAX_SITEMAP_URLS and len(seen) < 6:
        sm = queue.pop(0)
        if sm in seen or sm.endswith(".gz"):
            continue
        seen.add(sm)
        try:
            f = await safe_get(ctx.client, sm, ctx.settings)
        except Exception:
            continue
        if f.status != 200:
            continue
        for kind, block in re.findall(r"<(sitemap|url)\b[^>]*>(.*?)</\1>", f.text, re.S | re.I):
            loc = re.search(r"<loc>\s*(.*?)\s*</loc>", block, re.S | re.I)
            if not loc:
                continue
            lastmod = re.search(r"<lastmod>\s*(.*?)\s*</lastmod>", block, re.S | re.I)
            if kind.lower() == "sitemap":
                queue.append(loc.group(1))
            else:
                found.append((loc.group(1).replace("&amp;", "&"), lastmod.group(1) if lastmod else ""))
    return found[:MAX_SITEMAP_URLS]


async def fetch_page(ctx: Ctx, url: str, render_mode: str) -> tuple[Fetched, PageInfo | None, bool]:
    """Fetch one page; returns (fetched, parsed info or None if not HTML/OK, rendered?).

    Plain HTTP first. In "always" mode, or when the page looks like an empty JS shell, re-load it in
    Chromium (render.py). If rendering fails we keep the plain-HTML result rather than lose the page.
    """
    f = await safe_get(ctx.client, url, ctx.settings)
    if f.status != 200 or "html" not in f.content_type:
        return f, None, False
    info = parse_page(f.text, f.url)
    if ctx.renderer and (render_mode == "always" or looks_empty(info, same_site_links(info, f.url))):
        try:
            html = await ctx.renderer.render(f.url, ctx.settings)
            return f, parse_page(html, f.url), True
        except Exception:  # noqa: BLE001 — fall back to what plain HTTP gave us
            pass
    return f, info, False


def same_site_links(info: PageInfo, page_url: str) -> int:
    host = strip_www(urlsplit(page_url).hostname or "")
    return sum(1 for link in info.links if in_scope(link.url, {host}))


def best_description(info: PageInfo) -> str:
    return info.description or info.og_description or info.first_paragraph


async def crawl(root_url: str, *, ctx: Ctx, render_mode: str = "auto",
                on_progress: Callable[[dict], None] | None = None) -> CrawlResult:
    s = ctx.settings
    deadline = time.monotonic() + s.crawl_timeout_s
    cap = s.max_pages_rendered if render_mode == "always" else s.max_pages
    prefix = scope_path(root_url)
    result = CrawlResult(root_url=root_url, domain=site_key(root_url))
    robots, pacer = Robots(ctx), Pacer(s.rate_per_domain)
    counts = {"found": 0, "fetched": 0, "rendered": 0}

    def emit(event: str, url: str) -> None:
        if on_progress:
            on_progress({"event": event, "url": url, **counts})

    # 1. Homepage: identity, summary, and the site's own map of what matters (its nav).
    try:
        home, info, rendered = await fetch_page(ctx, root_url, render_mode)
    except Exception as e:  # noqa: BLE001 — UnsafeURL, network errors: reported on the run, not raised
        result.errors.append(f"Homepage could not be fetched: {e}")
        emit("error", root_url)
        return result
    if info is None:
        result.errors.append(f"Homepage returned HTTP {home.status} ({home.content_type or 'no content type'}).")
        emit("error", root_url)
        return result
    result.homepage_ok = True
    counts["fetched"] += 1
    counts["rendered"] += rendered
    emit("rendered" if rendered else "fetched", home.url)
    domains = {strip_www(urlsplit(root_url).hostname or ""), strip_www(urlsplit(home.url).hostname or "")}
    result.site_name = info.og_site_name or re.split(r"\s+[|–—:·•-]\s+", info.title)[0].strip() or result.domain
    result.summary = info.description or info.og_description

    rp_home = await robots.get(root_url)
    robots_text = robots.texts.get(f"{urlsplit(root_url).scheme}://{urlsplit(root_url).netloc}", "")
    result.disallowed = disallowed_prefixes(robots_text)
    sitemap_urls = list(dict.fromkeys((rp_home.site_maps() or []) + [urljoin(root_url, "sitemap.xml")]))
    if prefix != "/":
        sitemap_urls.append(urljoin(root_url, "/sitemap.xml"))

    candidates: dict[str, Candidate] = {}  # keyed by page_key
    visited = {page_key(root_url), page_key(home.url)}  # page_keys fetched, queued, or recorded

    def add(url: str, signal: str | None, text: str = "", inlink: bool = True) -> None:
        url, key = clean_url(url), page_key(url)
        path = urlsplit(url).path.lower()
        if (key in visited or not in_scope(url, domains, prefix) or path.endswith(ASSET_EXT)
                or path.rstrip("/") in HOME_ALIASES):
            return
        c = candidates.get(key)
        if c is None:
            if len(candidates) >= MAX_CANDIDATES:
                return
            c = candidates[key] = Candidate(url)
            counts["found"] += 1
        if signal:
            c.signals.add(signal)
        if text and (not c.link_text or signal == "nav"):
            c.link_text = text
        c.inlinks += 1 if inlink else 0

    for link in info.links:
        add(link.url, WHERE_SIGNAL[link.where], link.text, inlink=False)
    sitemap_pairs = await read_sitemaps(ctx, sitemap_urls)
    if sitemap_pairs:
        result.sitemap_url = next((u for u in sitemap_urls if u in (rp_home.site_maps() or [])), sitemap_urls[0])
    for url, _lastmod in sitemap_pairs:
        add(url, "sitemap", inlink=False)

    # 2. Best-first: always fetch the highest-scoring unvisited candidates next.
    async def visit(c: Candidate) -> None:
        if not await robots.allowed(c.url):
            emit("skipped", c.url)
            return
        await pacer.wait(c.url)
        try:
            f, page_info, was_rendered = await fetch_page(ctx, c.url, render_mode)
        except Exception as e:  # noqa: BLE001
            result.errors.append(f"{c.url}: {e}")
            emit("error", c.url)
            return
        final_key = page_key(f.url)
        if (page_info is None or (final_key != page_key(c.url) and final_key in visited)
                or not in_scope(f.url, domains, prefix)):
            emit("skipped", c.url)  # not HTML/OK, a redirect to a page we have, or a redirect off-site
            return
        visited.add(final_key)
        counts["fetched"] += 1
        counts["rendered"] += was_rendered
        result.pages.append(Page(
            url=clean_url(f.url), title=page_info.title, description=best_description(page_info), link_text=c.link_text,
            signals=sorted(c.signals | ({"action"} if is_action(c.url, c.link_text) else set())),
            inlinks=c.inlinks, depth=c.depth(prefix), score=c.score(prefix), status=f.status,
            rendered=was_rendered, fetched_at=now_iso(), sha256=hashlib.sha256(f.text.encode()).hexdigest()))
        for link in page_info.links:
            add(link.url, None, link.text)
        emit("rendered" if was_rendered else "fetched", c.url)

    while candidates and len(result.pages) < cap and time.monotonic() < deadline:
        ranked = sorted(candidates.values(), key=lambda c: (-c.score(prefix), c.url))
        batch = ranked[: min(CONCURRENCY, cap - len(result.pages))]
        for c in batch:
            visited.add(page_key(c.url))
            del candidates[page_key(c.url)]
        await asyncio.gather(*(visit(c) for c in batch))
    if time.monotonic() >= deadline:
        result.errors.append("Crawl time limit reached; results are partial.")

    # Final scores reflect inlinks discovered after each page was fetched.
    result.pages.sort(key=lambda p: (-p.score, p.url))
    return result


async def fingerprint(root_url: str, ctx: Ctx) -> str:
    """Cheap change signal: robots.txt + sitemap URLs/lastmods + homepage nav/footer links (spec §6)."""
    parts = []
    robots = Robots(ctx)
    rp = await robots.get(root_url)
    parts.append(next(iter(robots.texts.values()), ""))
    pairs = await read_sitemaps(ctx, list(dict.fromkeys((rp.site_maps() or []) + [urljoin(root_url, "sitemap.xml")])))
    parts.extend(sorted(f"{u} {m}" for u, m in pairs))
    try:
        _, info, _ = await fetch_page(ctx, root_url, "auto")
    except Exception:  # noqa: BLE001
        info = None
    if info:
        parts.extend(sorted(f"{link.where} {link.url} {link.text}" for link in info.links if link.where != "body"))
    return hashlib.sha256("\n".join(parts).encode()).hexdigest()
