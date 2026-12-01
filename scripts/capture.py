"""Capture PR evidence: a screenshot, or a GIF of N frames (AGENTS.md "Before / After").

  python scripts/capture.py URL out.png [--full] [--width 1280] [--click SEL] [--wait SEL]
  python scripts/capture.py URL out.gif --frames 12 --interval 1.0 [--click SEL]
  python scripts/capture.py file.txt out.png --text      # render a text file (e.g. generated llms.txt)
"""
import argparse
import html
import io
import time
from pathlib import Path

from playwright.sync_api import sync_playwright


def text_page(path: str) -> str:
    body = html.escape(Path(path).read_text(encoding="utf-8", errors="replace"))
    return ("<html><body style='margin:0;background:#fff'><pre style='font:13px/1.5 Consolas,monospace;"
            f"padding:24px;white-space:pre-wrap;max-width:1100px'>{body}</pre></body></html>")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("out")
    ap.add_argument("--width", type=int, default=1280)
    ap.add_argument("--height", type=int, default=800)
    ap.add_argument("--full", action="store_true")
    ap.add_argument("--text", action="store_true", help="url is a local text file to render")
    ap.add_argument("--fill", action="append", default=[], help="SELECTOR::VALUE to type before clicking")
    ap.add_argument("--click", help="CSS selector to click before capturing")
    ap.add_argument("--wait", help="CSS selector to wait for before capturing")
    ap.add_argument("--frames", type=int, default=0)
    ap.add_argument("--interval", type=float, default=1.0)
    a = ap.parse_args()

    out = Path(a.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page(viewport={"width": a.width, "height": a.height}, device_scale_factor=1)
        if a.text:
            page.set_content(text_page(a.url))
        else:
            page.goto(a.url, wait_until="networkidle")
        if a.wait:
            page.wait_for_selector(a.wait, timeout=30000)
        for spec in a.fill:
            selector, value = spec.split("::", 1)
            page.fill(selector, value)
        if a.click:
            page.click(a.click)
        if a.frames:
            from PIL import Image
            frames = []
            for _ in range(a.frames):
                frames.append(Image.open(io.BytesIO(page.screenshot(full_page=a.full))).convert("RGB"))
                time.sleep(a.interval)
            frames[0].save(out, save_all=True, append_images=frames[1:], duration=int(a.interval * 1000), loop=0, optimize=True)
        else:
            page.screenshot(path=str(out), full_page=a.full)
        browser.close()
    print(out)


if __name__ == "__main__":
    main()
