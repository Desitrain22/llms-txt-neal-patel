"""A small fictional SaaS site with three revisions, so monitoring and diffs can be demonstrated live.

r1 → r2: adds a Teams pricing page and a Webhooks docs page, and edits the pricing description.
r2 → r3: removes Careers and renames "Product" to "Platform".
The revision lives in memory: a restart resets it to r1 (which, to the monitor, is just another site change).
"""
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from app.safety import strip_www

BASE = "/demo/acme"
REVISIONS = 3
STATE = {"rev": 1}
router = APIRouter(include_in_schema=False)
templates = Jinja2Templates(directory=Path(__file__).parent / "templates")


def site(rev: int) -> dict[str, dict]:
    """path → page for a revision. Paths are relative to BASE ('' is the homepage)."""
    product = "Platform" if rev >= 3 else "Product"
    pages = {
        "": {"title": "Acme Cloud | Deploy web apps in seconds",
             "desc": "Acme Cloud deploys web apps from git in seconds, with preview environments, logs and a global CDN.",
             "body": [("Read the docs", "/docs"), ("See pricing", "/pricing")]},
        "/product": {"title": f"{product} | Acme Cloud",
                     "desc": "Git deploys, preview environments, logs and a global edge network."},
        "/pricing": {"title": "Pricing | Acme Cloud",
                     "desc": "Free for hobby projects. Pro at $20/month per member."
                     + (" Teams from $50/month with SSO." if rev >= 2 else ""),
                     "body": [("Teams pricing", "/pricing/teams")] if rev >= 2 else []},
        "/docs": {"title": "Docs | Acme Cloud", "desc": "Guides and references for deploying on Acme Cloud.",
                  "body": [("API reference", "/docs/api"), ("CLI", "/docs/cli")]
                  + ([("Webhooks", "/docs/webhooks")] if rev >= 2 else [])},
        "/docs/api": {"title": "API reference | Acme Cloud",
                      "desc": "REST API for deployments, domains and environment variables."},
        "/docs/cli": {"title": "CLI | Acme Cloud", "desc": "Install the acme CLI and deploy from your terminal."},
        "/signup": {"title": "Sign up | Acme Cloud", "desc": "Create a free Acme Cloud account."},
        "/login": {"title": "Log in | Acme Cloud", "desc": "Sign in to your Acme Cloud dashboard."},
        "/about": {"title": "About | Acme Cloud", "desc": "We build the fastest way to ship web apps."},
        "/blog": {"title": "Blog | Acme Cloud", "desc": "Product news and engineering stories from the Acme team."},
        "/legal/terms": {"title": "Terms of Service | Acme Cloud", "desc": "The terms that govern your use of Acme Cloud."},
        "/legal/privacy": {"title": "Privacy Policy | Acme Cloud", "desc": "How Acme Cloud collects and uses data."},
    }
    if rev >= 2:
        pages["/pricing/teams"] = {"title": "Teams pricing | Acme Cloud",
                                   "desc": "Shared projects, SSO and audit logs for teams of five or more."}
        pages["/docs/webhooks"] = {"title": "Webhooks | Acme Cloud",
                                   "desc": "Get notified when deployments start, succeed or fail."}
    if rev < 3:
        pages["/careers"] = {"title": "Careers | Acme Cloud", "desc": "Join the team building Acme Cloud."}
    nav = [(product, "/product"), ("Pricing", "/pricing"), ("Docs", "/docs"), ("Sign up", "/signup"),
           ("Log in", "/login")]
    footer = [("About", "/about")] + ([("Careers", "/careers")] if rev < 3 else []) + [
        ("Blog", "/blog"), ("Terms", "/legal/terms"), ("Privacy", "/legal/privacy")]
    for page in pages.values():
        page.setdefault("body", [])
        page["nav"], page["footer"] = nav, footer
    return pages


@router.post(f"{BASE}/_next")
def next_revision(request: Request):
    STATE["rev"] = STATE["rev"] % REVISIONS + 1
    back = request.headers.get("referer") or f"{BASE}/"
    return RedirectResponse(back if BASE in back else f"{BASE}/", status_code=303)


@router.get(f"{BASE}/sitemap.xml")
def sitemap(request: Request):
    origin = str(request.base_url).rstrip("/")
    urls = "".join(f"<url><loc>{origin}{BASE}{path or '/'}</loc></url>" for path in site(STATE["rev"]))
    return Response(f'<?xml version="1.0" encoding="UTF-8"?><urlset xmlns="http://www.sitemaps.org/schemas/'
                    f'sitemap/0.9">{urls}</urlset>', media_type="application/xml")


@router.get(f"{BASE}/llms.txt")
def llms_txt(request: Request):
    """The demo owner has done D1's one step: /llms.txt redirects to the file we host, so its check shows ✓."""
    key = strip_www(request.url.hostname or "") + BASE  # the site key create_site gives this demo
    return RedirectResponse(f"/s/{key}/llms.txt", status_code=302)


@router.get(BASE + "/{path:path}", response_class=HTMLResponse)
def demo_page(path: str, request: Request):
    key = "/" + path.strip("/") if path.strip("/") else ""
    page = site(STATE["rev"]).get(key)
    if page is None:
        return HTMLResponse("<h1>Not found</h1>", status_code=404)
    origin = str(request.base_url).rstrip("/")
    return templates.TemplateResponse(request, "demo/page.html", {
        "page": page, "base": BASE, "rev": STATE["rev"], "revisions": REVISIONS,
        "generate_url": f"/?url={origin}{BASE}/"})
