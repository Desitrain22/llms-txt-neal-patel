"""Plain dataclasses passed between the crawler, generator, diff and storage layers."""
from dataclasses import asdict, dataclass, field, fields
from typing import Any


class _Serde:
    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict[str, Any]):
        names = {f.name for f in fields(cls)}
        return cls(**{k: v for k, v in d.items() if k in names})


@dataclass
class Link(_Serde):
    url: str
    text: str
    where: str  # "nav" | "footer" | "body"


@dataclass
class PageInfo(_Serde):
    """What extract.parse_page learns from one HTML document."""
    title: str = ""
    description: str = ""
    og_site_name: str = ""
    og_description: str = ""
    first_paragraph: str = ""
    links: list[Link] = field(default_factory=list)
    text_len: int = 0
    empty_app_root: bool = False


@dataclass
class Page(_Serde):
    """A crawled page with its ranking signals and fetch evidence."""
    url: str
    title: str = ""
    description: str = ""
    link_text: str = ""
    signals: list[str] = field(default_factory=list)  # nav, footer, home, sitemap, action
    inlinks: int = 0
    depth: int = 0
    score: float = 0.0
    status: int = 0
    rendered: bool = False
    fetched_at: str = ""
    sha256: str = ""


@dataclass
class CrawlResult(_Serde):
    root_url: str
    domain: str
    site_name: str = ""
    summary: str = ""
    sitemap_url: str | None = None
    disallowed: list[str] = field(default_factory=list)
    pages: list[Page] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    homepage_ok: bool = False

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "CrawlResult":
        r = super().from_dict(d)
        r.pages = [Page.from_dict(p) for p in d.get("pages", [])]
        return r


@dataclass
class Item(_Serde):
    url: str
    title: str
    description: str = ""


@dataclass
class Section(_Serde):
    title: str
    items: list[Item] = field(default_factory=list)


@dataclass
class Doc(_Serde):
    """The structured form of an llms.txt; render() turns it into markdown."""
    name: str
    summary: str = ""
    details: list[str] = field(default_factory=list)
    sections: list[Section] = field(default_factory=list)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> "Doc":
        return cls(
            name=d["name"],
            summary=d.get("summary", ""),
            details=list(d.get("details", [])),
            sections=[Section(s["title"], [Item.from_dict(i) for i in s["items"]]) for s in d.get("sections", [])],
        )


@dataclass
class Override(_Serde):
    url: str
    title: str | None = None
    description: str | None = None
    section: str | None = None
    hidden: bool = False
    position: int | None = None
