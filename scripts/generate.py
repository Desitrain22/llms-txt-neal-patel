"""Crawl a live site from the command line.

  python scripts/generate.py https://example.com            # print the generated llms.txt
  python scripts/generate.py https://example.com --pages    # print the ranked pages the crawler found
"""
import argparse
import asyncio
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Settings  # noqa: E402
from app.context import Ctx  # noqa: E402
from app.crawler import crawl  # noqa: E402
from app.generator import build_doc, render  # noqa: E402
from app.render import Renderer  # noqa: E402
from app.safety import normalize_url  # noqa: E402


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--pages", action="store_true")
    ap.add_argument("--render", default="auto", choices=["auto", "always"])
    ap.add_argument("--no-render", action="store_true", help="plain HTTP only (no Chromium fallback)")
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    settings = Settings.from_env()
    renderer = None if a.no_render else Renderer()
    async with httpx.AsyncClient(timeout=10.0) as client:
        ctx = Ctx(settings=settings, conn=None, client=client, renderer=renderer)
        try:
            result = await crawl(normalize_url(a.url), ctx=ctx, render_mode=a.render,
                                 on_progress=lambda e: print(f"  {e['event']:8} {e['url']}", file=sys.stderr))
        finally:
            if renderer:
                await renderer.close()
    if a.pages:
        print(f"{result.site_name} — {result.summary}\n")
        print(f"{'score':>6}  {'signals':28} url")
        for p in result.pages:
            print(f"{p.score:6.1f}  {','.join(p.signals):28} {p.url}")
        for e in result.errors:
            print("! " + e)
        return
    print(render(build_doc(result)), end="")


if __name__ == "__main__":
    asyncio.run(main())
