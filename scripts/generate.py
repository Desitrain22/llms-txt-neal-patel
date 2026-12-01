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
from app.safety import normalize_url  # noqa: E402


async def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("--pages", action="store_true")
    ap.add_argument("--render", default="auto", choices=["auto", "always"])
    a = ap.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")
    settings = Settings.from_env()
    async with httpx.AsyncClient(timeout=10.0) as client:
        ctx = Ctx(settings=settings, conn=None, client=client)
        result = await crawl(normalize_url(a.url), ctx=ctx, render_mode=a.render,
                             on_progress=lambda e: print(f"  {e['event']:8} {e['url']}", file=sys.stderr))
    if a.pages or "generator" not in sys.modules and not _has_generator():
        print(f"{result.site_name} — {result.summary}\n")
        print(f"{'score':>6}  {'signals':28} url")
        for p in result.pages:
            print(f"{p.score:6.1f}  {','.join(p.signals):28} {p.url}")
        for e in result.errors:
            print("! " + e)
        return
    from app.generator import build_doc, render
    print(render(build_doc(result)))


def _has_generator() -> bool:
    return (Path(__file__).resolve().parent.parent / "app" / "generator.py").exists()


if __name__ == "__main__":
    asyncio.run(main())
