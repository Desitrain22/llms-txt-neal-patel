from pathlib import Path

from app.extract import parse_page

SAAS = (Path(__file__).parent / "fixtures" / "saas" / "index.html").read_text(encoding="utf-8")


def test_parse_page_groups_links():
    info = parse_page(SAAS, "https://acme.test/")
    where = {link.url: link.where for link in info.links}
    assert where["https://acme.test/pricing"] == "nav"
    assert where["https://app.acme.test/signup"] == "nav"
    assert where["https://acme.test/"] == "nav"  # header logo link counts as nav
    assert where["https://acme.test/about"] == "footer"
    assert where["https://acme.test/customers"] == "body"  # fragment dropped
    assert "mailto:sales@acme.test" not in where  # http(s) only
    texts = {link.url: link.text for link in info.links}
    assert texts["https://acme.test/pricing"] == "Pricing"


def test_parse_page_metadata():
    info = parse_page(SAAS, "https://acme.test/")
    assert info.title == "Acme | Payments for marketplaces"
    assert info.description == "Acme is a payments platform for marketplaces and platforms."
    assert info.og_site_name == "Acme"
    assert info.og_description == "Accept payments and pay out sellers worldwide."
    assert info.first_paragraph.startswith("Acme lets marketplaces")  # skips the short <p>
    assert info.text_len > 100
    assert "analytics" not in parse_page(SAAS, "https://acme.test/").first_paragraph


def test_empty_app_root_detected():
    html = '<html><head><title>App</title></head><body><div id="root"></div><script src="/app.js"></script></body></html>'
    info = parse_page(html, "https://spa.test/")
    assert info.empty_app_root is True
    assert info.text_len < 20


def test_parse_page_tolerates_garbage():
    info = parse_page("<<<not html", "https://x.test/")
    assert info.links == [] and info.title == ""
