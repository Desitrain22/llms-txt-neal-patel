from app.crawler import crawl, fingerprint, score
from tests.conftest import page

NAV = ('<a href="/product">Product</a><a href="/pricing">Pricing</a><a href="/docs">Docs</a>'
       '<a href="https://app.acme.test/signup">Sign up</a>')
FOOT = '<a href="/about">About</a><a href="/legal/terms">Terms</a><a href="/admin">Admin</a>'
ROBOTS = "User-agent: *\nDisallow: /admin\n\nSitemap: https://acme.test/sitemap.xml\n"
INDEX = ('<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
         '<sitemap><loc>https://acme.test/sitemap-pages.xml</loc></sitemap></sitemapindex>')
URLSET = ('<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
          '<url><loc>https://acme.test/blog/2019/old-post</loc><lastmod>2019-01-01</lastmod></url>'
          '<url><loc>https://acme.test/changelog</loc></url></urlset>')


def acme(**extra) -> dict:
    site = {
        "https://acme.test/": page("Acme | Payments", '<p>Acme is a payments platform for online marketplaces.</p>'
                                   '<a href="/blog">Blog</a>', desc="Payments for marketplaces.", nav=NAV, footer=FOOT),
        "https://acme.test/robots.txt": ROBOTS,
        "https://acme.test/sitemap.xml": INDEX,
        "https://acme.test/sitemap-pages.xml": URLSET,
        "https://acme.test/product": page("Product | Acme", desc="The Acme platform."),
        "https://acme.test/pricing": page("Pricing | Acme", desc="Plans and fees.", body='<a href="/docs/api">API</a>'),
        "https://acme.test/docs": page("Docs | Acme", desc="Developer docs.", body='<a href="/docs/api">API reference</a>'),
        "https://acme.test/docs/api": page("API reference | Acme", desc="REST API."),
        "https://acme.test/blog": page("Blog | Acme", desc="News."),
        "https://acme.test/blog/2019/old-post": page("Old post | Acme"),
        "https://acme.test/changelog": page("Changelog | Acme"),
        "https://acme.test/about": page("About | Acme", desc="Our story."),
        "https://acme.test/legal/terms": page("Terms | Acme"),
        "https://acme.test/admin": page("Admin"),
        "https://app.acme.test/robots.txt": "User-agent: *\nAllow: /\n",
        "https://app.acme.test/signup": page("Sign up | Acme", desc="Create an account."),
    }
    site.update(extra)
    return site


def test_score_is_additive():
    assert score(["nav"], 0, 1, False) == 5
    assert score(["nav", "footer"], 0, 1, True) == 10
    assert score(["sitemap"], 0, 3, False) == 1 - 2
    assert score([], 10, 1, False) == 3  # inlink bonus capped


async def test_crawl_ranks_nav_pages_first(make_ctx):
    result = await crawl("https://acme.test/", ctx=make_ctx(acme()))
    by_url = {p.url: p for p in result.pages}
    assert by_url["https://acme.test/pricing"].score > by_url["https://acme.test/blog/2019/old-post"].score
    assert result.homepage_ok and result.site_name == "Acme"
    assert result.summary == "Payments for marketplaces."
    assert by_url["https://acme.test/pricing"].description == "Plans and fees."
    assert by_url["https://acme.test/pricing"].link_text == "Pricing"
    assert by_url["https://acme.test/pricing"].status == 200 and by_url["https://acme.test/pricing"].sha256


async def test_crawl_respects_robots_disallow(make_ctx):
    log = []
    result = await crawl("https://acme.test/", ctx=make_ctx(acme(), log=log))
    assert "https://acme.test/admin" not in log
    assert "/admin" in result.disallowed
    assert result.sitemap_url == "https://acme.test/sitemap.xml"


async def test_crawl_reads_sitemap_index(make_ctx):
    result = await crawl("https://acme.test/", ctx=make_ctx(acme()))
    urls = {p.url for p in result.pages}
    assert "https://acme.test/changelog" in urls
    assert "sitemap" in next(p for p in result.pages if p.url == "https://acme.test/changelog").signals


async def test_crawl_includes_subdomain_links(make_ctx):
    result = await crawl("https://acme.test/", ctx=make_ctx(acme()))
    signup = next(p for p in result.pages if p.url == "https://app.acme.test/signup")
    assert "nav" in signup.signals and "action" in signup.signals


async def test_crawl_stops_at_max_pages(make_ctx):
    result = await crawl("https://acme.test/", ctx=make_ctx(acme(), max_pages=4))
    assert len(result.pages) <= 4


async def test_crawl_skips_root_and_broken_and_non_html(make_ctx):
    site = acme(**{"https://acme.test/product": (500, "boom"),
                   "https://acme.test/about": (200, "%PDF-1.4", "application/pdf")})
    result = await crawl("https://acme.test/", ctx=make_ctx(site))
    urls = {p.url for p in result.pages}
    assert "https://acme.test/" not in urls
    assert "https://acme.test/product" not in urls and "https://acme.test/about" not in urls


async def test_homepage_failure_is_reported(make_ctx):
    site = acme(**{"https://acme.test/": (403, "blocked")})
    result = await crawl("https://acme.test/", ctx=make_ctx(site))
    assert result.homepage_ok is False
    assert any("403" in e for e in result.errors)


async def test_crawl_scoped_to_directory(make_ctx):
    result = await crawl("https://acme.test/docs/", ctx=make_ctx(acme(**{"https://acme.test/docs/": page(
        "Docs | Acme", '<a href="/docs/api">API</a><a href="/pricing">Pricing</a>')})))
    urls = {p.url for p in result.pages}
    assert "https://acme.test/docs/api" in urls and "https://acme.test/pricing" not in urls


async def test_progress_events_emitted(make_ctx):
    events = []
    await crawl("https://acme.test/", ctx=make_ctx(acme()), on_progress=events.append)
    assert events and events[-1]["fetched"] >= 5
    assert {"event", "url", "found", "fetched", "rendered"} <= set(events[0])


async def test_fingerprint_changes_when_nav_changes(make_ctx):
    a = await fingerprint("https://acme.test/", make_ctx(acme()))
    b = await fingerprint("https://acme.test/", make_ctx(acme()))
    changed = acme(**{"https://acme.test/": page("Acme", nav=NAV + '<a href="/new">New</a>', footer=FOOT)})
    c = await fingerprint("https://acme.test/", make_ctx(changed))
    assert a == b and a != c


def test_action_bonus_only_for_the_page_slug_or_link_text():
    from app.crawler import is_action
    assert is_action("https://x.test/docs", "")
    assert is_action("https://x.test/en/pricing", "")
    assert is_action("https://x.test/whatever", "Sign up")
    assert not is_action("https://x.test/docs/api/cli.html", "")  # deep page under /docs isn't itself an action


async def test_dedupes_www_trailing_slash_and_redirect_variants(make_ctx):
    home = page("Acme", nav='<a href="/docs">Docs</a><a href="https://www.acme.test/docs/">Docs again</a>'
                            '<a href="https://www.acme.test/">Home</a><a href="/old">Old</a>')
    site = {"https://acme.test/": home, "https://acme.test/docs": page("Docs"),
            "https://www.acme.test/docs/": page("Docs"), "https://www.acme.test/": home,
            "https://acme.test/old": (301, "https://acme.test/docs")}
    result = await crawl("https://acme.test/", ctx=make_ctx(site))
    assert [p.url for p in result.pages] == ["https://acme.test/docs"]


async def test_offsite_redirects_and_home_aliases_are_dropped(make_ctx):
    home = page("Resend · Email for developers", nav='<a href="/status">Status</a><a href="/home">Home</a>'
                '<a href="/pricing">Pricing</a>')
    site = {"https://acme.test/": home, "https://acme.test/home": home, "https://acme.test/pricing": page("Pricing"),
            "https://acme.test/status": (302, "https://acme-status.example/"),
            "https://acme-status.example/": page("Status")}
    result = await crawl("https://acme.test/", ctx=make_ctx(site))
    assert [p.url for p in result.pages] == ["https://acme.test/pricing"]
    assert result.site_name == "Resend"
