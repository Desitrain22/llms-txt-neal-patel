"""Site-level operations shared by the JSON API and the HTML pages."""
import hashlib
import hmac
import secrets
import sqlite3
from datetime import datetime, timedelta, timezone

from app import db
from app.context import Ctx
from app.diff import line_diff, page_diff, summarize
from app.generator import ORDER, build_doc, clean_title, render
from app.models import CrawlResult, Doc, Override
from app.safety import normalize_url, safe_get, site_key


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def cookie_name(domain: str) -> str:
    """Site keys contain '/' and '.', which cookie names can't; hash them."""
    return "llms_" + hashlib.sha1(domain.encode()).hexdigest()[:12]


def create_site(ctx: Ctx, raw_url: str, render_mode: str) -> tuple[sqlite3.Row, str | None]:
    """Create a draft site and return (site, manage token). An existing domain returns (site, None)."""
    root = normalize_url(raw_url)
    key = site_key(root)
    existing = get_site(ctx, key)
    if existing:
        return existing, None
    token = secrets.token_urlsafe(24)
    mode = render_mode if render_mode in ("auto", "always") else ctx.settings.render_mode_default
    db.ex(ctx.conn, "INSERT INTO sites(domain, root_url, manage_token_hash, render_mode, created_at) VALUES (?,?,?,?,?)",
          key, root, hash_token(token), mode, db.now_iso())
    return get_site(ctx, key), token


def get_site(ctx: Ctx, domain: str) -> sqlite3.Row | None:
    return db.q1(ctx.conn, "SELECT * FROM sites WHERE domain=?", domain)


def verify_token(site: sqlite3.Row, token: str | None) -> bool:
    return bool(token) and hmac.compare_digest(site["manage_token_hash"], hash_token(token))


def is_owner(ctx: Ctx, site: sqlite3.Row, token: str | None) -> bool:
    """The one ownership check. With OWNER_TOKENS off (open mode) everyone is treated as the owner."""
    return not ctx.settings.owner_tokens or verify_token(site, token)


def latest_version(ctx: Ctx, site_id: int) -> sqlite3.Row | None:
    return db.q1(ctx.conn, "SELECT * FROM versions WHERE site_id=? ORDER BY number DESC LIMIT 1", site_id)


def latest_run(ctx: Ctx, site_id: int) -> sqlite3.Row | None:
    return db.q1(ctx.conn, "SELECT * FROM runs WHERE site_id=? ORDER BY id DESC LIMIT 1", site_id)


def load_overrides(ctx: Ctx, site_id: int) -> list[Override]:
    rows = db.q(ctx.conn, "SELECT * FROM overrides WHERE site_id=?", site_id)
    return [Override(url=r["url"], title=r["title"], description=r["description"], section=r["section"],
                     hidden=bool(r["hidden"]), position=r["position"]) for r in rows]


def later(hours: float) -> str:
    return (datetime.now(timezone.utc) + timedelta(hours=hours)).isoformat(timespec="seconds")


def publish(ctx: Ctx, site: sqlite3.Row) -> None:
    """Make the hosted URL live and start monitoring (D3: review once, then automatic)."""
    db.ex(ctx.conn, "UPDATE sites SET published_at=COALESCE(published_at, ?), next_check_at=? WHERE id=?",
          db.now_iso(), later(ctx.settings.check_interval_h), site["id"])


def status(ctx: Ctx, site: sqlite3.Row) -> str:
    """One word for the dashboard pill: running · held · failed · draft · live."""
    if site["checking_since"]:
        return "running"
    if site["held_reason"]:
        return "held"
    run = latest_run(ctx, site["id"])
    if run and run["status"] == "failed" and latest_version(ctx, site["id"]) is None:
        return "failed"
    return "live" if site["published_at"] else "draft"


def site_dict(ctx: Ctx, site: sqlite3.Row) -> dict:
    v = latest_version(ctx, site["id"])
    run = latest_run(ctx, site["id"])
    return {
        "domain": site["domain"], "root_url": site["root_url"], "render_mode": site["render_mode"],
        "status": status(ctx, site), "published_at": site["published_at"], "created_at": site["created_at"],
        "hosted_url": hosted_url(ctx, site["domain"]),
        "latest_version": {"number": v["number"], "created_at": v["created_at"]} if v else None,
        "last_run": run_dict(run) if run else None,
        "next_check_at": site["next_check_at"], "held_reason": site["held_reason"],
    }


def hosted_url(ctx: Ctx, domain: str) -> str:
    """Where we serve a site's published file; the owner points {site}/llms.txt here (D1)."""
    return f"{ctx.settings.app_url.rstrip('/')}/s/{domain}/llms.txt"


async def check_connection(ctx: Ctx, site: sqlite3.Row) -> dict:
    """Has the owner done D1's one step? True if {site}/llms.txt serves our current file, by proxy or redirect."""
    url = f"{site['root_url']}llms.txt"
    try:
        got = await safe_get(ctx.client, url, ctx.settings)
    except Exception:  # noqa: BLE001 — an unreachable site is an answer for the owner, not an error
        return {"connected": False, "url": url, "status": None, "reason": f"Couldn't reach {url}"}
    latest = latest_version(ctx, site["id"])
    same = got.status == 200 and latest is not None and got.text.strip() == latest["content"].strip()
    connected = same or got.url == hosted_url(ctx, site["domain"])
    if connected:
        reason = "Serving the current hosted file"
    elif got.status == 200:
        reason = "Found an llms.txt, but it isn't ours (or is out of date)"
    else:
        reason = f"No llms.txt at {url} (HTTP {got.status})"
    return {"connected": connected, "url": url, "status": got.status, "reason": reason}


def run_dict(run: sqlite3.Row, full: bool = False) -> dict:
    d = {k: run[k] for k in ("id", "trigger", "status", "started_at", "finished_at", "pages_found",
                             "pages_fetched", "pages_rendered", "current_url", "error", "version_id")}
    if full:
        d["log"] = db.loads(run["log"]) or []
        d["pages"] = db.loads(run["pages"]) or []
    return d


def list_sites(ctx: Ctx) -> list[dict]:
    return [site_dict(ctx, s) for s in db.q(ctx.conn, "SELECT * FROM sites ORDER BY created_at DESC")]


class NotFound(LookupError):
    """A site/version the caller asked for doesn't exist (the API turns this into a 404)."""


def version_row(ctx: Ctx, site_id: int, number: int) -> sqlite3.Row | None:
    return db.q1(ctx.conn, "SELECT * FROM versions WHERE site_id=? AND number=?", site_id, number)


def diff_versions(ctx: Ctx, site: sqlite3.Row, frm: str | int = "previous", to: str | int = "latest") -> dict:
    """Compare two versions. frm: 'previous' | 'original' | number; to: 'latest' | number (D10: v1 is the baseline)."""
    latest = latest_version(ctx, site["id"])
    if not latest:
        raise NotFound("This site has no versions yet.")
    to_n = latest["number"] if str(to) in ("latest", "") else int(to)
    from_n = {"previous": to_n - 1, "": to_n - 1, "original": 1}.get(str(frm))
    from_n = int(frm) if from_n is None else from_n
    new = version_row(ctx, site["id"], to_n)
    if new is None:
        raise NotFound(f"No version {to_n}.")
    old = version_row(ctx, site["id"], from_n) if 1 <= from_n < to_n else None
    old_doc = Doc.from_dict(db.loads(old["items"])) if old else None
    pages = page_diff(old_doc, Doc.from_dict(db.loads(new["items"])))
    return {"from_version": old["number"] if old else None, "to_version": to_n,
            "summary": summarize(pages), "pages": pages,
            "hunks": line_diff(old["content"] if old else "", new["content"])}


def add_version(ctx: Ctx, site_id: int, doc: Doc, content: str, run_id: int | None) -> int:
    """Store version N+1 with its page-level changes against version N (or all-added for v1)."""
    latest = latest_version(ctx, site_id)
    prev_doc = Doc.from_dict(db.loads(latest["items"])) if latest else None
    number = latest["number"] + 1 if latest else 1
    return db.ex(ctx.conn, "INSERT INTO versions(site_id, number, content, items, changes, run_id, created_at) "
                 "VALUES (?,?,?,?,?,?,?)", site_id, number, content, db.dumps(doc.to_dict()),
                 db.dumps(page_diff(prev_doc, doc)), run_id, db.now_iso())


def accept_held(ctx: Ctx, site: sqlite3.Row, run_id: int) -> int:
    """The owner reviewed a held update and accepts it: publish the stored candidate as the next version."""
    run = db.q1(ctx.conn, "SELECT * FROM runs WHERE id=? AND site_id=? AND status='held'", run_id, site["id"])
    if not run or not run["candidate"]:
        raise NotFound(f"Run {run_id} has no held update to accept.")
    candidate = db.loads(run["candidate"])
    version_id = add_version(ctx, site["id"], Doc.from_dict(candidate["doc"]), candidate["content"], run_id)
    db.ex(ctx.conn, "UPDATE runs SET status='accepted', version_id=? WHERE id=?", version_id, run_id)
    db.ex(ctx.conn, "UPDATE sites SET held_reason=NULL WHERE id=?", site["id"])
    return db.q1(ctx.conn, "SELECT number FROM versions WHERE id=?", version_id)["number"]


def latest_crawl(ctx: Ctx, site_id: int) -> CrawlResult | None:
    """The newest *trusted* crawl (not a held one): what owner edits are re-applied to."""
    row = db.q1(ctx.conn, "SELECT crawl FROM runs WHERE site_id=? AND crawl IS NOT NULL "
                "AND status IN ('published','no_change','accepted') ORDER BY id DESC LIMIT 1", site_id)
    return CrawlResult.from_dict(db.loads(row["crawl"])) if row else None


def save_overrides(ctx: Ctx, site: sqlite3.Row, overrides: list[Override], name: str | None,
                   summary: str | None) -> int | None:
    """Replace the owner's edits, regenerate from the last crawl, and version the result (trigger 'edit').

    Returns the new version number, or None if the file didn't change. Order matters here (unlike crawls):
    an owner's reorder is a real edit.
    """
    crawl = latest_crawl(ctx, site["id"])
    if crawl is None:
        raise NotFound("There is no successful crawl to edit yet.")
    db.ex(ctx.conn, "DELETE FROM overrides WHERE site_id=?", site["id"])
    for o in overrides:
        db.ex(ctx.conn, "INSERT OR REPLACE INTO overrides(site_id, url, title, description, section, hidden, position) "
              "VALUES (?,?,?,?,?,?,?)", site["id"], o.url, o.title or None, o.description or None, o.section or None,
              int(bool(o.hidden)), o.position)
    db.ex(ctx.conn, "UPDATE sites SET name_override=?, summary_override=? WHERE id=?", name or None,
          summary or None, site["id"])
    doc = build_doc(crawl, overrides, name or None, summary or None)
    content = render(doc)
    latest = latest_version(ctx, site["id"])
    if latest and latest["content"] == content:
        return None
    now = db.now_iso()
    run_id = db.ex(ctx.conn, "INSERT INTO runs(site_id, trigger, status, started_at, finished_at) "
                   "VALUES (?, 'edit', 'published', ?, ?)", site["id"], now, now)
    version_id = add_version(ctx, site["id"], doc, content, run_id)
    db.ex(ctx.conn, "UPDATE runs SET version_id=? WHERE id=?", version_id, run_id)
    return db.q1(ctx.conn, "SELECT number FROM versions WHERE id=?", version_id)["number"]


def editor_rows(ctx: Ctx, site: sqlite3.Row) -> dict | None:
    """Everything the editor shows: current items per section (with the generated values, so the page can
    send only real edits), hidden pages, and edits whose page wasn't in the last crawl."""
    crawl = latest_crawl(ctx, site["id"])
    if crawl is None:
        return None
    overrides = load_overrides(ctx, site["id"])
    by_url = {o.url: o for o in overrides}
    generated = {i.url: (s.title, i) for s in build_doc(crawl).sections for i in s.items}
    current = build_doc(crawl, overrides, site["name_override"], site["summary_override"])
    latest = latest_version(ctx, site["id"])
    added = {c["url"] for c in db.loads(latest["changes"]) or [] if c["change"] == "added"} \
        if latest and latest["number"] > 1 else set()
    by_section = {s.title: s.items for s in current.sections}
    sections = [{"title": name, "items": [
        {"url": i.url, "title": i.title, "description": i.description, "new": i.url in added,
         "generated": {"title": generated[i.url][1].title if i.url in generated else "",
                       "description": generated[i.url][1].description if i.url in generated else "",
                       "section": generated[i.url][0] if i.url in generated else name}}
        for i in by_section.get(name, [])]} for name in ORDER]
    crawled = {p.url for p in crawl.pages}
    pages = {p.url: p for p in crawl.pages}
    hidden = [{"url": o.url, "title": o.title or clean_title(pages[o.url], current.name), "hidden": True}
              for o in overrides if o.hidden and o.url in crawled]
    missing = [{"url": o.url, "title": o.title or o.url} for o in overrides if o.url not in crawled]
    return {"sections": sections, "hidden": hidden, "missing": missing, "section_names": ORDER,
            "name": current.name, "summary": current.summary,
            "generated_name": build_doc(crawl).name, "generated_summary": crawl.summary, "by_url": by_url}
