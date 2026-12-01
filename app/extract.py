"""Pure HTML → PageInfo: title, descriptions, and links grouped by where they sit on the page."""
import re
from urllib.parse import urldefrag, urljoin

from bs4 import BeautifulSoup

from app.models import Link, PageInfo

_WS = re.compile(r"\s+")
APP_ROOT_IDS = ("root", "__next", "app")


def clean(text: str | None) -> str:
    return _WS.sub(" ", text or "").strip()


def _meta(soup: BeautifulSoup, **attrs) -> str:
    tag = soup.find("meta", attrs=attrs)
    return clean(tag.get("content")) if tag else ""


def _where(a) -> str:
    """nav/header links are the site's own map of what matters; footer links matter less."""
    if a.find_parent(["nav", "header"]):
        return "nav"
    if a.find_parent("footer"):
        return "footer"
    return "body"


def parse_page(html: str, base_url: str) -> PageInfo:
    soup = BeautifulSoup(html or "", "lxml")
    for tag in soup(["script", "style", "noscript", "template", "svg"]):
        tag.decompose()

    links, seen = [], set()
    for a in soup.find_all("a", href=True):
        url, _ = urldefrag(urljoin(base_url, a["href"].strip()))
        if not url.startswith(("http://", "https://")):
            continue
        where = _where(a)
        if (url, where) in seen:
            continue
        seen.add((url, where))
        text = clean(a.get_text(" ")) or clean(a.get("aria-label")) or clean(a.get("title"))
        links.append(Link(url=url, text=text, where=where))

    body = soup.body or soup
    container = soup.find("main") or body
    first_paragraph = next((t for t in (clean(p.get_text(" ")) for p in container.find_all("p")) if len(t) >= 40), "")
    empty_root = any(
        (el := soup.find(id=i)) is not None and len(clean(el.get_text(" "))) < 50 for i in APP_ROOT_IDS
    )
    return PageInfo(
        title=clean(soup.title.get_text()) if soup.title else "",
        description=_meta(soup, name="description"),
        og_site_name=_meta(soup, property="og:site_name"),
        og_description=_meta(soup, property="og:description"),
        first_paragraph=first_paragraph,
        links=links,
        text_len=len(clean(body.get_text(" "))),
        empty_app_root=empty_root,
    )
