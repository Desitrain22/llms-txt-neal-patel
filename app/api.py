"""JSON API (/api). One error shape everywhere: {"error": {"code", "message"}}. OpenAPI docs at /docs."""
import asyncio
import time
from typing import Literal
from urllib.parse import urlsplit

from fastapi import APIRouter, FastAPI, Query, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import agent_test, db, sites
from app.context import Ctx
from app.models import Doc, Override
from app.monitor import AlreadyRunning, start_check
from app.safety import UnsafeURL, check_host, normalize_url

router = APIRouter(prefix="/api", tags=["api"])


class ApiError(Exception):
    def __init__(self, status: int, code: str, message: str, **extra):
        self.status, self.code, self.message, self.extra = status, code, message, extra


def error_body(code: str, message: str, **extra) -> dict:
    return {"error": {"code": code, "message": message, **extra}}


def install_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(ApiError)
    async def _api(_: Request, e: ApiError):
        return JSONResponse(error_body(e.code, e.message, **e.extra), status_code=e.status)

    @app.exception_handler(RequestValidationError)
    async def _validation(_: Request, e: RequestValidationError):
        return JSONResponse(error_body("validation_error", "Request body is invalid.", details=e.errors()),
                            status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def _http(_: Request, e: StarletteHTTPException):
        return JSONResponse(error_body("http_error", str(e.detail)), status_code=e.status_code)


def ctx_of(request: Request) -> Ctx:
    return request.app.state.ctx


def token_from_request(request: Request, domain: str) -> str | None:
    """Bearer header, then ?token=, then the per-site cookie set by the manage link."""
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.query_params.get("token") or request.cookies.get(sites.cookie_name(domain))


def require_site(ctx: Ctx, domain: str):
    site = sites.get_site(ctx, domain)
    if not site:
        raise ApiError(404, "not_found", f"No site '{domain}' is being tracked.")
    return site


def require_owner(request: Request, domain: str):
    ctx = ctx_of(request)
    site = require_site(ctx, domain)
    if not sites.is_owner(ctx, site, token_from_request(request, domain)):
        raise ApiError(401, "unauthorized", "This action needs the site's manage token.")
    return site


async def validate_target(ctx: Ctx, raw_url: str) -> str:
    """Normalise and SSRF-check a submitted URL up front, so bad input fails fast with a 422."""
    try:
        root = normalize_url(raw_url)
        parts = urlsplit(root)
        await asyncio.to_thread(check_host, parts.hostname, parts.port, ctx.settings)
        return root
    except UnsafeURL as e:
        raise ApiError(422, "invalid_url", str(e)) from e


def submit(ctx: Ctx, root: str, render_mode: str) -> tuple[dict, str | None, int | None]:
    """Create (or find) the site; a new site starts crawling immediately. Returns (site, token, run_id)."""
    site, token = sites.create_site(ctx, root, render_mode)
    run_id = start_check(ctx, site["id"], "submit") if token else None
    return sites.site_dict(ctx, sites.get_site(ctx, site["domain"])), token, run_id


class RateLimiter:
    """Sliding-window limit: at most `limit` hits per `window_s` per key. In-memory (one process)."""

    def __init__(self, limit: int, window_s: float):
        self.limit, self.window_s, self.hits = limit, window_s, {}

    def hit(self, key: str) -> bool:
        now = time.monotonic()
        recent = [t for t in self.hits.get(key, []) if now - t < self.window_s]
        allowed = len(recent) < self.limit
        self.hits[key] = recent + ([now] if allowed else [])
        return allowed


def limiter(ctx: Ctx, name: str, limit: int, window_s: float) -> RateLimiter:
    return ctx.limits.setdefault(name, RateLimiter(limit, window_s))


def client_ip(request: Request) -> str:
    """Behind Railway's proxy the client is the first X-Forwarded-For hop."""
    forwarded = request.headers.get("x-forwarded-for", "")
    return forwarded.split(",")[0].strip() or (request.client.host if request.client else "unknown")


def check_submit_rate(request: Request) -> None:
    ctx = ctx_of(request)
    if not limiter(ctx, "submit", ctx.settings.submit_limit_per_hour, 3600).hit(client_ip(request)):
        raise ApiError(429, "rate_limited", "Too many sites submitted from this address. Try again later.")


def crawl_now(request: Request, site) -> int:
    """Owner-triggered re-crawl. 409 if one is running (returns its id), 429 if asked too often."""
    ctx = ctx_of(request)
    running = db.q1(ctx.conn, "SELECT id FROM runs WHERE site_id=? AND status='running' ORDER BY id DESC LIMIT 1",
                    site["id"])
    if site["checking_since"] and running:
        raise ApiError(409, "already_running", "A crawl is already running for this site.", run_id=running["id"])
    if not limiter(ctx, "crawl", ctx.settings.crawl_now_per_minute, 60).hit(site["domain"]):
        raise ApiError(429, "rate_limited", "This site was crawled moments ago. Try again in a minute.")
    try:
        return start_check(ctx, site["id"], "manual")
    except AlreadyRunning as e:
        raise ApiError(409, "already_running", str(e), run_id=e.run_id) from e


class SubmitIn(BaseModel):
    url: str
    render_mode: Literal["auto", "always"] = "auto"


@router.post("/sites", status_code=201)
async def create(body: SubmitIn, request: Request):
    ctx = ctx_of(request)
    root = await validate_target(ctx, body.url)
    check_submit_rate(request)
    site, token, run_id = submit(ctx, root, body.render_mode)
    if not token:
        return JSONResponse({"site": site}, status_code=200)
    manage = f"{ctx.settings.app_url.rstrip('/')}/sites/{site['domain']}/manage?token={token}"
    return {"site": site, "manage_url": manage, "run_id": run_id}


@router.get("/sites")
def list_all(request: Request):
    return {"sites": sites.list_sites(ctx_of(request))}


@router.get("/sites/{domain:path}/runs/{run_id}")
def get_run(domain: str, run_id: int, request: Request):
    ctx = ctx_of(request)
    site = require_site(ctx, domain)
    run = db.q1(ctx.conn, "SELECT * FROM runs WHERE id=? AND site_id=?", run_id, site["id"])
    if not run:
        raise ApiError(404, "not_found", f"No run {run_id} for '{domain}'.")
    return sites.run_dict(run, full=True)


@router.get("/sites/{domain:path}/runs")
def list_runs(domain: str, request: Request):
    ctx = ctx_of(request)
    site = require_site(ctx, domain)
    rows = db.q(ctx.conn, "SELECT * FROM runs WHERE site_id=? ORDER BY id DESC LIMIT 100", site["id"])
    return {"runs": [sites.run_dict(r) for r in rows]}


@router.get("/sites/{domain:path}/versions/{number}")
def get_version(domain: str, number: int, request: Request):
    ctx = ctx_of(request)
    site = require_site(ctx, domain)
    v = db.q1(ctx.conn, "SELECT * FROM versions WHERE site_id=? AND number=?", site["id"], number)
    if not v:
        raise ApiError(404, "not_found", f"No version {number} for '{domain}'.")
    return {"number": v["number"], "created_at": v["created_at"], "run_id": v["run_id"], "content": v["content"],
            "doc": Doc.from_dict(db.loads(v["items"])).to_dict()}


@router.get("/sites/{domain:path}/versions")
def list_versions(domain: str, request: Request):
    ctx = ctx_of(request)
    site = require_site(ctx, domain)
    rows = db.q(ctx.conn, "SELECT number, created_at, run_id FROM versions WHERE site_id=? ORDER BY number DESC",
                site["id"])
    return {"versions": [dict(r) for r in rows]}


@router.get("/sites/{domain:path}/diff")
def get_diff(domain: str, request: Request, frm: str = Query("previous", alias="from"), to: str = "latest"):
    """Deltas between two versions: line hunks (green/red) + page-level changes + a summary.
    `from` = previous | original | N, `to` = latest | N."""
    ctx = ctx_of(request)
    site = require_site(ctx, domain)
    try:
        return sites.diff_versions(ctx, site, frm, to)
    except sites.NotFound as e:
        raise ApiError(404, "not_found", str(e)) from e
    except ValueError as e:
        raise ApiError(422, "bad_request", "`from` and `to` must be version numbers, 'previous', 'original' "
                                           "or 'latest'.") from e


@router.post("/sites/{domain:path}/crawl", status_code=202)
async def crawl(domain: str, request: Request):  # async: the background task needs the event loop
    """Crawl now: a full live re-crawl (never the fingerprint shortcut). Needs the manage token."""
    return {"run_id": crawl_now(request, require_owner(request, domain))}


@router.post("/sites/{domain:path}/runs/{run_id}/accept")
def accept(domain: str, run_id: int, request: Request):
    """Publish a held update after reviewing it (the safety guard held it because pages dropped sharply)."""
    ctx = ctx_of(request)
    site = require_owner(request, domain)
    try:
        number = sites.accept_held(ctx, site, run_id)
    except sites.NotFound as e:
        raise ApiError(404, "not_found", str(e)) from e
    return {"version": number}


class OverrideIn(BaseModel):
    url: str
    title: str | None = None
    description: str | None = None
    section: str | None = None
    hidden: bool = False
    position: int | None = None


class OverridesIn(BaseModel):
    overrides: list[OverrideIn] = []
    name: str | None = None
    summary: str | None = None


def save_edits(request: Request, site, body: OverridesIn) -> dict:
    """Shared by the API and the editor page: replace the owner's edits and regenerate."""
    try:
        number = sites.save_overrides(ctx_of(request), site, [Override(**o.model_dump()) for o in body.overrides],
                                      body.name, body.summary)
    except sites.NotFound as e:
        raise ApiError(409, "no_crawl", str(e)) from e
    return {"version": number}


@router.put("/sites/{domain:path}/overrides")
def put_overrides(domain: str, body: OverridesIn, request: Request):
    """Replace the owner's edits (rename / describe / move / hide / reorder) and regenerate. Needs the token."""
    return save_edits(request, require_owner(request, domain), body)


@router.get("/sites/{domain:path}/overrides")
def get_overrides(domain: str, request: Request):
    site = require_owner(request, domain)
    rows = sites.load_overrides(ctx_of(request), site["id"])
    return {"name": site["name_override"], "summary": site["summary_override"],
            "overrides": [o.to_dict() for o in rows]}


class SettingsIn(BaseModel):
    render_mode: Literal["auto", "always"] | None = None


@router.patch("/sites/{domain:path}")
def patch_site(domain: str, body: SettingsIn, request: Request):
    """Per-site settings. Today: the 'Render JavaScript: Auto / Always' toggle (D4)."""
    ctx = ctx_of(request)
    site = require_owner(request, domain)
    if body.render_mode:
        db.ex(ctx.conn, "UPDATE sites SET render_mode=? WHERE id=?", body.render_mode, site["id"])
    return sites.site_dict(ctx, sites.get_site(ctx, domain))


@router.post("/sites/{domain:path}/publish")
def publish(domain: str, request: Request):
    ctx = ctx_of(request)
    site = require_owner(request, domain)
    if not sites.latest_version(ctx, site["id"]):
        raise ApiError(409, "nothing_to_publish", "The first crawl hasn't produced a file yet.")
    sites.publish(ctx, site)
    return {"site": sites.site_dict(ctx, sites.get_site(ctx, domain))}


@router.get("/sites/{domain:path}/connection")
async def connection(domain: str, request: Request):
    """Does {site}/llms.txt serve our hosted file yet (D1's one owner step)? Fetches it live."""
    ctx = ctx_of(request)
    return await sites.check_connection(ctx, require_site(ctx, domain))


async def agent_test_now(request: Request, site) -> dict:
    """Owner-triggered agent test on the latest version. 503 without an API key, 409 before the first version."""
    ctx = ctx_of(request)
    if not agent_test.enabled(ctx.settings):
        raise ApiError(503, "agent_test_disabled", "Set ANTHROPIC_API_KEY to enable the agent test.")
    version = sites.latest_version(ctx, site["id"])
    if not version:
        raise ApiError(409, "no_version", "The first crawl hasn't produced a file yet.")
    return await agent_test.run_agent_test(ctx, version["id"])


@router.post("/sites/{domain:path}/agent-test")
async def post_agent_test(domain: str, request: Request):
    """Can an AI route six utility questions using only this llms.txt? (D7) Needs the manage token."""
    return await agent_test_now(request, require_owner(request, domain))


@router.get("/sites/{domain:path}/agent-test")
def get_agent_test(domain: str, request: Request):
    """The latest stored agent-test result for the latest version."""
    ctx = ctx_of(request)
    version = sites.latest_version(ctx, require_site(ctx, domain)["id"])
    result = agent_test.latest_result(ctx, version["id"]) if version else None
    if not result:
        raise ApiError(404, "not_found", f"The latest version of '{domain}' hasn't been agent-tested yet.")
    return result


@router.get("/sites/{domain:path}")
def get_one(domain: str, request: Request):
    ctx = ctx_of(request)
    return sites.site_dict(ctx, require_site(ctx, domain))


__all__ = ["router", "install_error_handlers", "ApiError", "AlreadyRunning", "token_from_request", "submit",
           "validate_target"]
