"""CrawlResult (+ owner overrides) → Doc → llms.txt markdown. Pure functions, no I/O (spec §5)."""
import re
from urllib.parse import quote, urlsplit

from app.models import CrawlResult, Doc, Item, Override, Page, Section

# First matching rule wins, checked against the URL's path segments and the link text. Order = output order.
SECTIONS: list[tuple[str, tuple[str, ...]]] = [
    ("Get started", ("signup", "sign-up", "register", "get-started", "start", "trial", "free-trial", "demo",
                     "book-a-demo", "pricing", "plans", "login", "log-in", "signin", "sign-in", "contact",
                     "contact-sales", "contact-us", "book")),
    ("Docs & API", ("docs", "documentation", "api", "reference", "developers", "developer", "sdk", "quickstart",
                    "api-reference")),
    ("Product", ("product", "products", "features", "solutions", "platform", "integrations", "use-cases",
                 "enterprise")),
    ("Resources", ("blog", "resources", "guides", "learn", "case-studies", "customers", "help", "support", "faq",
                   "webinars", "academy", "changelog")),
    ("Company", ("about", "about-us", "company", "careers", "jobs", "team", "press", "news")),
    ("Optional", ("privacy", "terms", "legal", "cookies", "cookie-policy", "security", "status", "sitemap", "tos")),
]
PAGES, OPTIONAL = "Pages", "Optional"
ORDER = [name for name, _ in SECTIONS[:-1]] + [PAGES, OPTIONAL]
CAPS = {OPTIONAL: 12}
DEFAULT_CAP, TOTAL_CAP, DESC_MAX = 10, 50, 160
GENERIC_LINK_TEXT = {"click here", "learn more", "read more", "more", "here", "home", "link", "details", "see more"}
POST_PARENTS = {"blog", "news", "posts", "articles", "stories", "changelog", "releases", "updates"}
TEMPLATES = {
    "pricing": "Pricing and plans", "plans": "Pricing and plans", "signup": "Create an account",
    "sign-up": "Create an account", "register": "Create an account", "login": "Sign in to your account",
    "log-in": "Sign in to your account", "signin": "Sign in to your account", "sign-in": "Sign in to your account",
    "demo": "Request a demo", "contact": "Contact the team", "contact-sales": "Contact sales",
    "docs": "Documentation", "api": "API reference", "blog": "Articles and announcements",
    "about": "About the company", "careers": "Open roles", "terms": "Terms of service", "privacy": "Privacy policy",
}
SECTION_TEMPLATES = {"Get started": "Get started", "Docs & API": "Developer documentation", "Product": "Product overview",
                     "Resources": "Resources", "Company": "Company information", PAGES: "Page", OPTIONAL: "Reference"}
_WS = re.compile(r"\s+")


def one_line(text: str | None) -> str:
    return _WS.sub(" ", text or "").strip()


def segments(url: str, prefix: str = "/") -> list[str]:
    """Path segments below the site's scope (so /demo/acme/docs → ['docs'] when the site is /demo/acme/)."""
    path = urlsplit(url).path.lower()
    if prefix != "/" and path.startswith(prefix.lower()):
        path = path[len(prefix):]
    return [re.sub(r"\.(html?|php|aspx?)$", "", s) for s in path.split("/") if s]


def classify(page: Page, prefix: str = "/") -> str | None:
    """The section a page belongs in, or None if no rule matches (the caller decides Pages vs Optional)."""
    segs = segments(page.url, prefix)
    if len(segs) >= 2 and segs[0] in POST_PARENTS:
        return OPTIONAL  # an individual post/article: long tail
    text = one_line(page.link_text).lower()
    tokens = set(segs) | {text.replace(" ", "-")} | set(text.split())
    for name, words in SECTIONS:
        if tokens & set(words):
            return name
    return None


def clean_title(page: Page, site_name: str) -> str:
    text = one_line(page.link_text)
    if 2 <= len(text) <= 40 and text.lower() not in GENERIC_LINK_TEXT:
        return text
    parts = [p.strip() for p in re.split(r"\s+[|–—:·-]\s+", one_line(page.title)) if p.strip()]
    kept = [p for p in parts if p.lower() != site_name.lower()] or parts
    if kept:
        return kept[0]
    slug = (segments(page.url) or ["home"])[-1]
    return slug.replace("-", " ").replace("_", " ").capitalize()


def truncate(text: str, limit: int = DESC_MAX) -> str:
    text = one_line(text)
    if len(text) <= limit:
        return text
    cut = text[: limit - 1].rsplit(" ", 1)[0].rstrip(",.;:—- ")
    return cut + "…"


def describe(page: Page, section: str) -> str:
    if one_line(page.description):
        return truncate(page.description)
    slug = (segments(page.url) or [""])[-1]
    return TEMPLATES.get(slug, SECTION_TEMPLATES.get(section, "Page"))


def escape_text(text: str) -> str:
    return one_line(text).replace("\\", "\\\\").replace("[", "\\[").replace("]", "\\]")


def escape_url(url: str) -> str:
    return quote(url, safe=":/?#@!$&'*+,;=%~-._")


def build_doc(crawl: CrawlResult, overrides: list[Override] | tuple = (), name: str | None = None,
              summary: str | None = None) -> Doc:
    by_url = {o.url: o for o in overrides}
    prefix = urlsplit(crawl.root_url).path or "/"
    raw_name = re.sub(r"(^|\n)\s*#+\s*", " ", name or crawl.site_name or crawl.domain)  # no smuggled headings
    site_name = one_line(raw_name) or crawl.domain
    grouped: dict[str, list[tuple[int | None, float, Item]]] = {s: [] for s in ORDER}
    unmatched: list[tuple[int | None, float, Item]] = []

    for page in sorted(crawl.pages, key=lambda p: (-p.score, p.url)):
        o = by_url.get(page.url)
        if o and o.hidden:
            continue
        section = (o.section if o and o.section in ORDER else None) or classify(page, prefix)
        item = Item(url=page.url,
                    title=one_line(o.title) if o and o.title else clean_title(page, site_name),
                    description=truncate(o.description) if o and o.description else describe(page, section or PAGES))
        entry = (o.position if o else None, -page.score, item)
        (grouped[section] if section else unmatched).append(entry)

    for entry in unmatched:  # fill Pages, overflow to Optional
        target = PAGES if len(grouped[PAGES]) < DEFAULT_CAP else OPTIONAL
        grouped[target].append(entry)

    sections, total = [], 0
    for title in ORDER:
        entries = sorted(grouped[title], key=lambda e: (e[0] is None, e[0] if e[0] is not None else 0, e[1]))
        items = [e[2] for e in entries][: min(CAPS.get(title, DEFAULT_CAP), max(TOTAL_CAP - total, 0))]
        if items:
            sections.append(Section(title=title, items=items))
            total += len(items)

    details = []
    if crawl.sitemap_url:
        details.append(f"Sitemap: {crawl.sitemap_url}")
    if crawl.disallowed:
        details.append("Not for automated access (robots.txt): " + ", ".join(crawl.disallowed[:6]))
    return Doc(name=site_name, summary=one_line(summary if summary is not None else crawl.summary),
               details=details, sections=sections)


def render(doc: Doc) -> str:
    out = [f"# {escape_text(doc.name)}", ""]
    if doc.summary:
        out += [f"> {one_line(doc.summary)}", ""]
    if doc.details:
        out += [f"- {one_line(d)}" for d in doc.details] + [""]
    for section in doc.sections:
        out += [f"## {section.title}", ""]
        for item in section.items:
            line = f"- [{escape_text(item.title)}]({escape_url(item.url)})"
            out.append(line + (f": {one_line(item.description)}" if item.description else ""))
        out.append("")
    return "\n".join(out).rstrip() + "\n"


LINK_ITEM = re.compile(r"^- \[(?:[^\]\\]|\\.)+\]\(https?://[^\s)]+\)(: .+)?$")


def validate(md: str) -> list[str]:
    """Check our output against the llms.txt structure: one H1 first, then optional blockquote/details,
    then H2 sections that contain only `- [name](absolute-url): notes` items."""
    errors = []
    lines = md.splitlines()
    content = [(i, line) for i, line in enumerate(lines, 1) if line.strip()]
    if not content or not content[0][1].startswith("# "):
        errors.append("The file must start with an H1 title (`# Name`).")
    if sum(1 for _, line in content if line.startswith("# ")) > 1:
        errors.append("Only one H1 is allowed.")
    section = None
    for i, line in content:
        if line.startswith("## "):
            section = line[3:]
            continue
        if section is not None and not LINK_ITEM.match(line):
            errors.append(f"Line {i} in section '{section}' is not a `- [name](https://…): notes` item.")
    return errors


def doc_urls(doc: Doc) -> set[str]:
    return {item.url for section in doc.sections for item in section.items}
