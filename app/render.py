"""Headless-Chromium fallback for pages that are empty without JavaScript (D4).

Plain HTTP is tried first (fast, cheap). Only pages that *look empty* — or every page in "always" mode — are
rendered. One browser is shared by the whole process and started lazily on first use.
"""
import asyncio
from urllib.parse import urlsplit

from app.config import Settings
from app.models import PageInfo
from app.safety import UnsafeURL, check_host

BLOCKED_RESOURCES = {"image", "media", "font"}  # not needed to discover links; saves time and bandwidth
MAX_OPEN_PAGES = 2
GOTO_TIMEOUT_MS = 15000


def looks_empty(info: PageInfo, same_site_links: int) -> bool:
    """A JS shell: almost no visible text *and* almost no links, or an empty #root/#__next/#app.

    AND, not OR: a short login page with a full nav isn't a shell, and rendering costs 5-10x a plain fetch.
    """
    return (info.text_len < 200 and same_site_links < 3) or info.empty_app_root


def request_allowed(url: str, resource_type: str, settings: Settings, cache: dict[str, bool]) -> bool:
    """Decide for each request the browser makes: block heavy resources and any non-public host (SSRF)."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        return parts.scheme in ("data", "blob")
    if resource_type in BLOCKED_RESOURCES:
        return False
    key = f"{parts.hostname}:{parts.port}"
    if key not in cache:
        try:
            check_host(parts.hostname or "", parts.port, settings)
            cache[key] = True
        except UnsafeURL:
            cache[key] = False
    return cache[key]


class Renderer:
    def __init__(self):
        self._playwright = None
        self._browser = None
        self._start_lock = asyncio.Lock()
        self._slots = asyncio.Semaphore(MAX_OPEN_PAGES)

    async def _browser_ready(self):
        async with self._start_lock:
            if self._browser is None:
                from playwright.async_api import async_playwright
                self._playwright = await async_playwright().start()
                self._browser = await self._playwright.chromium.launch(args=["--disable-dev-shm-usage"])
        return self._browser

    async def render(self, url: str, settings: Settings) -> str:
        """Load the page in Chromium, let scripts run, return the resulting HTML."""
        browser = await self._browser_ready()
        async with self._slots:
            context = await browser.new_context(user_agent=settings.user_agent, java_script_enabled=True)
            try:
                page = await context.new_page()
                hosts: dict[str, bool] = {}

                async def gate(route):
                    req = route.request
                    allowed = await asyncio.to_thread(request_allowed, req.url, req.resource_type, settings, hosts)
                    await (route.continue_() if allowed else route.abort())

                await page.route("**/*", gate)
                try:
                    await page.goto(url, wait_until="networkidle", timeout=GOTO_TIMEOUT_MS)
                except Exception:  # noqa: BLE001 — chatty sites never go idle; use what has loaded
                    pass
                return await page.content()
            finally:
                await context.close()

    async def close(self) -> None:
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()
        self._browser = self._playwright = None
