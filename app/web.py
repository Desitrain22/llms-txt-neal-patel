"""HTML pages (Jinja2 + HTMX). Thin: every route delegates to the same functions as the JSON API."""
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Form, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.templating import Jinja2Templates

from app import agent_test, db, sites
from app.api import (ApiError, OverridesIn, agent_test_now, check_submit_rate, crawl_now, ctx_of, save_edits,
                     submit, token_from_request, validate_target)
from app.diff import page_diff, summarize
from app.generator import validate
from app.models import Doc

templates = Jinja2Templates(directory=Path(__file__).parent / "templates")
router = APIRouter(include_in_schema=False)
COOKIE_AGE = 60 * 60 * 24 * 365


def ago(iso: str | None) -> str:
    """'3m ago' / 'in 23h' for an ISO timestamp."""
    if not iso:
        return ""
    delta = (datetime.fromisoformat(iso) - datetime.now(timezone.utc)).total_seconds()
    secs = abs(delta)
    for unit, size in (("d", 86400), ("h", 3600), ("m", 60)):
        if secs >= size:
            amount = f"{int(secs // size)}{unit}"
            break
    else:
        return "just now"
    return f"in {amount}" if delta > 0 else f"{amount} ago"


templates.env.filters["ago"] = ago
templates.env.filters["fromjson"] = lambda s: db.loads(s) or []


def page(request: Request, name: str, status_code: int = 200, **context) -> HTMLResponse:
    return templates.TemplateResponse(request, name, context, status_code=status_code)


def not_found(request: Request, what: str) -> HTMLResponse:
    return page(request, "message.html", 404, title="Not found", message=what)


@router.get("/", response_class=HTMLResponse)
def home(request: Request, error: str | None = None):
    return page(request, "home.html", sites=sites.list_sites(ctx_of(request)), error=error)


@router.post("/submit")
async def submit_form(request: Request, url: str = Form(...), render_mode: str = Form("auto")):
    ctx = ctx_of(request)
    try:
        root = await validate_target(ctx, url)
        check_submit_rate(request)  # same per-IP limit as POST /api/sites
    except ApiError as e:
        return page(request, "home.html", e.status, sites=sites.list_sites(ctx), error=e.message, url=url)
    site, token, _ = submit(ctx, root, render_mode if render_mode in ("auto", "always") else "auto")
    target = f"/sites/{site['domain']}" + (f"?token={token}" if token else "")
    return RedirectResponse(target, status_code=303)


def site_context(request: Request, domain: str) -> dict | None:
    """Everything the site page shows: status, latest run, latest version (+ rendered doc), ownership."""
    ctx = ctx_of(request)
    site = sites.get_site(ctx, domain)
    if not site:
        return None
    version = sites.latest_version(ctx, site["id"])
    run = sites.latest_run(ctx, site["id"])
    token = token_from_request(request, domain)
    return {
        "site": sites.site_dict(ctx, site), "row": site, "run": run, "version": version,
        "doc": Doc.from_dict(db.loads(version["items"])) if version else None,
        "spec_errors": validate(version["content"]) if version else [],
        "owner": sites.is_owner(ctx, site, token), "token": token,
        "review": ctx.settings.review_before_publish,
        "runs": db.q(ctx.conn, "SELECT * FROM runs WHERE site_id=? ORDER BY id DESC LIMIT 20", site["id"]),
        "changes": diff_context(request, site) if version else None,
        "versions_by_id": version_summaries(request, site["id"]),
        "held": held_context(ctx, site, version),
        "notice": request.query_params.get("notice"),
        "agent_test": agent_test.latest_result(ctx, version["id"]) if version else None,
        "agent_test_enabled": agent_test.enabled(ctx.settings),
    }


def held_context(ctx, site, version) -> dict | None:
    """The held update awaiting review: its run and what it would change versus the live file."""
    if not site["held_reason"]:
        return None
    run = db.q1(ctx.conn, "SELECT * FROM runs WHERE site_id=? AND status='held' ORDER BY id DESC LIMIT 1", site["id"])
    if not run or not run["candidate"]:
        return None
    candidate = Doc.from_dict(db.loads(run["candidate"])["doc"])
    live = Doc.from_dict(db.loads(version["items"])) if version else None
    return {"run": run, "summary": summarize(page_diff(live, candidate))}


def diff_context(request: Request, site, frm: str = "previous", to: str = "latest") -> dict | None:
    """The diff card's data: the comparison itself plus the version numbers for the pickers."""
    ctx = ctx_of(request)
    try:
        diff = sites.diff_versions(ctx, site, frm, to)
    except (sites.NotFound, ValueError):
        return None
    numbers = [r["number"] for r in db.q(ctx.conn, "SELECT number FROM versions WHERE site_id=? ORDER BY number DESC",
                                         site["id"])]
    mode = "original" if frm == "original" else "previous" if frm == "previous" else "custom"
    return {"diff": diff, "numbers": numbers, "mode": mode, "domain": site["domain"]}


def version_summaries(request: Request, site_id: int) -> dict[int, dict]:
    """version id → {number, summary} for the sweep timeline's change chips."""
    rows = db.q(ctx_of(request).conn, "SELECT id, number, changes FROM versions WHERE site_id=?", site_id)
    return {r["id"]: {"number": r["number"], "summary": summarize(db.loads(r["changes"]) or [])} for r in rows}


def with_cookie(response: Response, domain: str, token: str | None) -> Response:
    if token:
        response.set_cookie(sites.cookie_name(domain), token, max_age=COOKIE_AGE, httponly=True, samesite="lax")
    return response


@router.get("/sites/{domain:path}/runs/{run_id}/progress", response_class=HTMLResponse)
def run_progress(domain: str, run_id: int, request: Request):
    ctx = ctx_of(request)
    run = db.q1(ctx.conn, "SELECT runs.* FROM runs JOIN sites ON sites.id=runs.site_id WHERE runs.id=? AND domain=?",
                run_id, domain)
    if not run:
        return not_found(request, "No such run.")
    response = page(request, "partials/progress.html", run=run, domain=domain, log=(db.loads(run["log"]) or [])[-14:])
    if run["status"] != "running":
        response.headers["HX-Refresh"] = "true"  # the run is done: reload to show the result
    return response


@router.get("/sites/{domain:path}/diff", response_class=HTMLResponse)
def diff_partial(domain: str, request: Request):
    site = sites.get_site(ctx_of(request), domain)
    data = diff_context(request, site, request.query_params.get("from", "previous"),
                        request.query_params.get("to", "latest")) if site else None
    if data is None:
        return HTMLResponse('<div class="card" id="changes"><p class="muted">No such versions.</p></div>')
    return page(request, "partials/diff.html", changes=data)


def owner_site(request: Request, domain: str):
    site = sites.get_site(ctx_of(request), domain)
    return site if site and sites.is_owner(ctx_of(request), site, token_from_request(request, domain)) else None


def owner_or_error(request: Request, domain: str):
    """(site, None) for the owner; (None, error page) otherwise — 404 if the site is gone, 403 if not the owner."""
    if not sites.get_site(ctx_of(request), domain):
        return None, not_found(request, f"'{domain}' isn't being tracked (it may have been removed). Submit it again.")
    site = owner_site(request, domain)
    if not site:
        return None, page(request, "message.html", 403, title="Manage link required",
                          message="Only the owner can do this. Open the private manage link you were given.")
    return site, None


@router.post("/sites/{domain:path}/crawl")
async def crawl_form(domain: str, request: Request):
    site, error = owner_or_error(request, domain)
    if error:
        return error
    try:
        crawl_now(request, site)
    except ApiError as e:
        return RedirectResponse(f"/sites/{domain}?notice={quote(e.message)}", status_code=303)
    return RedirectResponse(f"/sites/{domain}", status_code=303)


@router.post("/sites/{domain:path}/runs/{run_id}/accept")
def accept_form(domain: str, run_id: int, request: Request):
    site, error = owner_or_error(request, domain)
    if error:
        return error
    try:
        sites.accept_held(ctx_of(request), site, run_id)
    except sites.NotFound as e:
        return RedirectResponse(f"/sites/{domain}?notice={quote(str(e))}", status_code=303)
    return RedirectResponse(f"/sites/{domain}", status_code=303)


@router.post("/sites/{domain:path}/publish")
def publish_form(domain: str, request: Request):
    site, error = owner_or_error(request, domain)
    if error:
        return error
    if sites.latest_version(ctx_of(request), site["id"]):
        sites.publish(ctx_of(request), site)
    return RedirectResponse(f"/sites/{domain}", status_code=303)


@router.post("/sites/{domain:path}/check-connection", response_class=HTMLResponse)
async def check_connection_partial(domain: str, request: Request):
    """The install card's button: fetch {site}/llms.txt once and swap in a ✓/✗ line. Read-only, so public."""
    ctx = ctx_of(request)
    site = sites.get_site(ctx, domain)
    if not site:
        return not_found(request, f"No site '{domain}' is being tracked.")
    return page(request, "partials/connection.html", result=await sites.check_connection(ctx, site))


@router.post("/sites/{domain:path}/agent-test")
async def agent_test_form(domain: str, request: Request):
    """The owner's "Run agent test" button; the result is stored, so a redirect back shows it."""
    site, error = owner_or_error(request, domain)
    if error:
        return error
    try:
        await agent_test_now(request, site)
    except ApiError as e:
        return RedirectResponse(f"/sites/{domain}?notice={quote(e.message)}", status_code=303)
    return RedirectResponse(f"/sites/{domain}#agent-test", status_code=303)


@router.get("/sites/{domain:path}/manage", response_class=HTMLResponse)
def manage(domain: str, request: Request):
    data = site_context(request, domain)
    if data is None:
        return not_found(request, f"No site '{domain}' is being tracked.")
    if not data["owner"]:
        return page(request, "message.html", 403, title="Manage link required",
                    message="This page needs the private manage link you were given when the site was submitted.")
    editor = sites.editor_rows(ctx_of(request), data["row"])
    return with_cookie(page(request, "site.html", **data, editor=editor), domain, data["token"])


@router.post("/sites/{domain:path}/manage/save")
def manage_save(domain: str, body: OverridesIn, request: Request):
    """The editor posts its full set of edits as JSON; same code path as PUT /api/sites/{site}/overrides."""
    site = owner_site(request, domain)
    if not site:
        raise ApiError(401, "unauthorized", "This action needs the site's manage token.")
    return save_edits(request, site, body)


@router.post("/sites/{domain:path}/settings")
def settings_form(domain: str, request: Request, render_mode: str = Form("auto")):
    site = owner_site(request, domain)
    if site and render_mode in ("auto", "always"):
        db.ex(ctx_of(request).conn, "UPDATE sites SET render_mode=? WHERE id=?", render_mode, site["id"])
    return RedirectResponse(f"/sites/{domain}/manage", status_code=303)


@router.get("/sites/{domain:path}", response_class=HTMLResponse)
def site_page(domain: str, request: Request):
    data = site_context(request, domain)
    if data is None:
        return not_found(request, f"No site '{domain}' is being tracked yet.")
    show_link = data["owner"] and ctx_of(request).settings.owner_tokens  # open mode has no link to keep
    fresh_token = request.query_params.get("token") if show_link else None
    manage_url = f"{ctx_of(request).settings.app_url.rstrip('/')}/sites/{domain}/manage?token={fresh_token}"
    response = page(request, "site.html", **data, new_manage_url=manage_url if fresh_token else None)
    return with_cookie(response, domain, fresh_token)


@router.get("/s/{domain:path}/llms.txt")
def hosted(domain: str, request: Request):
    """The hosted file agents fetch. 404 until the owner publishes (D3)."""
    ctx = ctx_of(request)
    site = sites.get_site(ctx, domain)
    version = sites.latest_version(ctx, site["id"]) if site and site["published_at"] else None
    if not version:
        return PlainTextResponse("No published llms.txt for this site.\n", status_code=404)
    return PlainTextResponse(version["content"], headers={"Cache-Control": "public, max-age=300",
                                                          "X-Llms-Txt-Version": str(version["number"])})
