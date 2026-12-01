import re

from app.generator import build_doc, classify, doc_urls, render, validate
from app.models import CrawlResult, Override, Page

LINK_LINE = re.compile(r"^- \[(?:[^\]\\]|\\.)+\]\(https?://[^\s)]+\)(: .+)?$")


def pg(path, title="", desc="", text="", signals=("nav",), score=5.0, host="https://acme.test"):
    return Page(url=host + path, title=title, description=desc, link_text=text, signals=list(signals), score=score,
                status=200)


def crawl_result(pages, **kw):
    base = dict(root_url="https://acme.test/", domain="acme.test", site_name="Acme", summary="Payments for marketplaces.",
                sitemap_url="https://acme.test/sitemap.xml", disallowed=["/admin"], pages=pages, homepage_ok=True)
    base.update(kw)
    return CrawlResult(**base)


def test_classify_examples():
    assert classify(pg("/pricing")) == "Get started"
    assert classify(pg("/signup", text="Sign up", host="https://app.acme.test")) == "Get started"
    assert classify(pg("/docs/api")) == "Docs & API"
    assert classify(pg("/legal/terms")) == "Optional"
    assert classify(pg("/blog")) == "Resources"
    assert classify(pg("/blog/2024/launch")) == "Optional"
    assert classify(pg("/about")) == "Company"
    assert classify(pg("/features/payouts")) == "Product"
    assert classify(pg("/something-else")) is None


def test_title_prefers_nav_text_then_clean_title():
    doc = build_doc(crawl_result([pg("/pricing", title="Pricing | Acme", text="Pricing"),
                                  pg("/about", title="About us — Acme", text="Learn more")]))
    titles = {i.url: i.title for s in doc.sections for i in s.items}
    assert titles["https://acme.test/pricing"] == "Pricing"
    assert titles["https://acme.test/about"] == "About us"  # generic link text rejected; site name stripped


def test_description_fallback_and_truncation():
    long = "word " * 80
    doc = build_doc(crawl_result([pg("/pricing", title="Pricing", desc="Plans and fees."),
                                  pg("/login", title="Log in"), pg("/blog", title="Blog", desc=long)]))
    desc = {i.url: i.description for s in doc.sections for i in s.items}
    assert desc["https://acme.test/pricing"] == "Plans and fees."
    assert desc["https://acme.test/login"]  # templated, never empty
    assert len(desc["https://acme.test/blog"]) <= 160 and desc["https://acme.test/blog"].endswith("…")


def test_render_has_spec_shape():
    md = render(build_doc(crawl_result([pg("/pricing", "Pricing", "Plans."), pg("/docs", "Docs", "Docs."),
                                        pg("/legal/terms", "Terms", "Legal.")])))
    assert md.startswith("# Acme\n\n> Payments for marketplaces.\n")
    assert "- Sitemap: https://acme.test/sitemap.xml" in md
    assert "- Not for automated access (robots.txt): /admin" in md
    heads = re.findall(r"^## (.+)$", md, re.M)
    assert heads == ["Get started", "Docs & API", "Optional"]
    body = md.split("## ", 1)[1]
    for line in body.splitlines()[1:]:
        assert line == "" or line.startswith("## ") or LINK_LINE.match(line), line
    assert validate(md) == []


def test_overrides_rename_hide_move_reorder():
    pages = [pg("/pricing", "Pricing", score=9), pg("/demo", "Demo", score=8), pg("/careers", "Careers", score=3)]
    ov = [Override(url="https://acme.test/pricing", title="Plans & pricing", description="All plans."),
          Override(url="https://acme.test/careers", hidden=True),
          Override(url="https://acme.test/demo", section="Product"),
          Override(url="https://acme.test/about", position=0)]  # page not crawled: ignored
    doc = build_doc(crawl_result(pages + [pg("/signup", "Sign up", score=1)]), ov)
    flat = {i.url: (s.title, i.title, i.description) for s in doc.sections for i in s.items}
    assert flat["https://acme.test/pricing"] == ("Get started", "Plans & pricing", "All plans.")
    assert "https://acme.test/careers" not in flat
    assert flat["https://acme.test/demo"][0] == "Product"
    reordered = build_doc(crawl_result(pages + [pg("/signup", "Sign up", score=1)]),
                          [Override(url="https://acme.test/signup", position=0)])
    assert reordered.sections[0].items[0].url == "https://acme.test/signup"


def test_override_for_missing_page_is_ignored():
    doc = build_doc(crawl_result([pg("/pricing", "Pricing")]), [Override(url="https://acme.test/gone", title="X")])
    assert doc_urls(doc) == {"https://acme.test/pricing"}


def test_name_and_summary_overrides():
    doc = build_doc(crawl_result([pg("/pricing", "Pricing")]), name="Acme Inc", summary="Better summary.")
    assert render(doc).startswith("# Acme Inc\n\n> Better summary.")


def test_homepage_only_site_produces_valid_doc():
    pages = [pg("/menu", "Menu | Joe's Diner", signals=("home",), score=2),
             pg("/visit", "Visit us | Joe's Diner", signals=("home",), score=2)]
    doc = build_doc(crawl_result(pages, site_name="Joe's Diner", summary="", sitemap_url=None, disallowed=[]))
    md = render(doc)
    assert validate(md) == []
    assert len(doc_urls(doc)) == 2
    assert "> " not in md  # no empty blockquote


def test_hostile_text_is_escaped_and_valid():
    pages = [pg("/x", title="[Beta] Pricing ] (new)\nline two", desc="Line one\nline two " + "é🚀 " * 100),
             pg("/y(1)", title="Weird (parens)", desc="ok")]
    md = render(build_doc(crawl_result(pages, site_name="Acme\n# Injected", summary="Sum\n## Not a heading")))
    assert validate(md) == []
    assert md.count("\n# ") == 0 and md.startswith("# Acme Injected")
    assert r"\[Beta\]" in md and "%28" in md


def test_validate_flags_bad_structure():
    assert validate("no heading here")
    assert validate("# A\n\n# B\n")
    assert validate("# A\n\n## Docs\n\nfree text line\n")
    assert validate("# A\n\n## Docs\n\n- [x](relative/path)\n")
    assert validate("# A\n\n> s\n\n## Docs\n\n- [Docs](https://a.test/docs): ok\n") == []


def test_changelog_entries_are_long_tail_even_if_they_mention_api():
    assert classify(pg("/changelog/account-usage-api", text="Account Usage API")) == "Optional"
    assert classify(pg("/changelog")) == "Resources"


def test_classify_ignores_the_scope_prefix():
    assert classify(pg("/demo/acme/docs/api"), prefix="/demo/acme/") == "Docs & API"
    assert classify(pg("/demo/acme/about"), prefix="/demo/acme/") == "Company"
    scoped = crawl_result([pg("/demo/acme/legal/terms", "Terms"), pg("/demo/acme/pricing", "Pricing")],
                          root_url="https://acme.test/demo/acme/")
    sections = {s.title for s in build_doc(scoped).sections}
    assert sections == {"Get started", "Optional"}
