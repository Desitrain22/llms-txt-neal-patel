# llms.txt Generator Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A deployed FastAPI app that crawls a submitted site, proposes a
utility-first llms.txt, hosts it at `/s/{domain}/llms.txt`, and keeps it
current with scheduled and on-demand re-crawls, visible diffs, owner edits
and an agent test.

**Architecture:** One Python process. FastAPI serves Jinja2/HTMX pages, a
JSON API and the hosted files. An asyncio loop started in the app's
lifespan runs due checks from SQLite. Pure modules (`extract`, `generator`,
`diff`) are kept separate from I/O modules (`safety`, `crawler`, `render`,
`monitor`, `agent_test`).

**Tech Stack:** Python 3.12, FastAPI, Jinja2, HTMX 2 and SortableJS from a
CDN, httpx, BeautifulSoup and lxml, Playwright 1.65.2, sqlite3, the
anthropic SDK, pytest and pytest-asyncio. The deck uses Node and pptxgenjs.

**Spec:** `docs/superpowers/specs/2026-11-30-llms-txt-generator-design.md`.
The *why* is in `DECISIONS.md`, and the process rules are in `AGENTS.md`.

## Global Constraints

- Python 3.12 (`.python-version`). Docker base image is `mcr.microsoft.com/playwright/python:v1.65.2-noble` with `playwright==1.65.2`.
- Runtime dependencies are limited to: fastapi, uvicorn[standard], jinja2, python-multipart, httpx, beautifulsoup4, lxml, playwright, anthropic. Dev dependencies: pytest, pytest-asyncio, pillow (for GIFs).
- Plain `sqlite3`, no ORM. Schema is created with `CREATE TABLE IF NOT EXISTS`. All timestamps are ISO-8601 UTC strings.
- Every outbound fetch goes through `safety.safe_get` and sends `User-Agent: LlmsTxtGenerator/1.0 (+{APP_URL})` and `Cache-Control: no-cache`, with a 10 s timeout, a 2 MB cap and at most 5 redirects.
- Generated llms.txt uses **absolute URLs** only. Section order: Get started · Docs & API · Product · Resources · Company · Pages · Optional.
- One error shape for the API: `{"error": {"code": str, "message": str}}`.
- Agent test: `AGENT_TEST_MODEL` defaults to `claude-opus-5-5`, with `output_config={"effort": "low"}` and `client.messages.parse(output_format=...)`.
- The UI palette is black `#000000`, white `#FFFFFF` and accent `#376CFF`. The app must not use Profound's logo or name itself "Profound".
- Every PR follows AGENTS.md: a branch, before/after screenshots or a GIF in `docs/pr-assets/<branch>/` linked by commit SHA, a Mermaid diagram, a test log, and an update to the deck and DECISIONS. Merge with `gh pr merge --merge`.
- Single uvicorn worker (the scheduler lives in-process).

## Review Focus

1. **Homepage-only sites** (no sitemap, no `<nav>`, a few body links) must still produce a spec-valid file, not an empty one or an error. Owned by Task 3 (`test_homepage_only_site_produces_valid_doc`).
2. **A bot wall on the homepage** (403/429/503) must give a `failed` run with a readable error, and on later runs must never replace a published version. Owned by Task 4 (`test_homepage_403_marks_run_failed`).
3. **Messy input URLs** (`  HTTP://WWW.Example.COM/path?x=1#y `, `example.com`, `ftp://x`, `http://localhost:8000`, `http://169.254.169.254/`) must normalise or be rejected with a `422`. Owned by Task 2 (`test_normalize_url_variants`, `test_rejects_unsafe_targets`).
4. **A double-clicked Crawl now** must yield one run and a `409` carrying the existing `run_id`. Owned by Task 7 (`test_crawl_now_twice_returns_409`).
5. **Markdown-hostile text** (titles containing `]`, `[`, newlines, 400-character descriptions, emoji) must be escaped or truncated so `validate()` stays clean. Owned by Task 3 (`test_hostile_text_is_escaped_and_valid`).

## File map

```
app/__init__.py
app/config.py        Settings (env) + get_settings()
app/db.py            connect(), init_db(), q(), q1(), ex(), now_iso()
app/models.py        dataclasses: Link, PageInfo, Page, CrawlResult, Item, Section, Doc, Override (+ to/from dict)
app/context.py       Ctx(settings, conn, client, renderer) shared by monitor/sites/web/api
app/safety.py        normalize_url, site_domain, in_scope, check_host, safe_get, UnsafeURL, Fetched
app/extract.py       parse_page(html, base_url) -> PageInfo
app/crawler.py       crawl(...), fingerprint(...), score(...)
app/render.py        Renderer (Playwright), looks_empty(PageInfo)
app/generator.py     classify, build_doc, render, validate
app/diff.py          line_diff, page_diff, summarize
app/monitor.py       run_check, start_check, AlreadyRunning, loop, recover_stale
app/sites.py         create_site, get_site, verify_token, publish, save_overrides, accept_held, list_sites
app/agent_test.py    QUESTIONS, run_agent_test, ask_model
app/demo.py          demo site router (/demo/acme/...) with revisions r1..r3
app/api.py           /api routes (Pydantic models, error handlers)
app/web.py           HTML routes + HTMX partials + /s/{domain}/llms.txt
app/main.py          create_app(), lifespan, app
app/templates/*.html base, home, site, manage, partials/*
app/static/app.css
tests/conftest.py    tmp db, MockTransport site builder, Ctx fixture
tests/fixtures/{saas,docs,jsshell,homeonly}/*.html
tests/test_*.py      one per module
scripts/capture.py   Playwright screenshots + GIF (Pillow)
docs/deck/{package.json,build_deck.js,llms-txt-deck.pptx}
Dockerfile, railway.json, requirements.txt, requirements-dev.txt, .python-version, .env.example
.github/workflows/ci.yml
```

---

### Task 1 (PR 1): Scaffold, DB, CI, capture tool, first deck

**Files:** create `app/{__init__,config,db,models,context,main}.py`,
`app/templates/base.html`, `app/static/app.css`, `requirements*.txt`,
`.python-version`, `.env.example`, `Dockerfile`, `railway.json`,
`.github/workflows/ci.yml`, `scripts/capture.py`, `docs/deck/*`,
`tests/conftest.py`, `tests/test_db.py`, `tests/test_main.py`.

**Interfaces (produces):**
- `config.Settings` (frozen dataclass) with fields `db_path="./data/app.db"`, `app_url="http://localhost:8000"`, `render_mode_default="auto"`, `max_pages=60`, `max_pages_rendered=25`, `crawl_timeout_s=90`, `rate_per_domain=2.0`, `check_interval_h=24`, `tick_s=60`, `lease_s=900`, `anthropic_api_key: str|None`, `agent_test_model="claude-opus-5-5"`, `allow_private_hosts=False`. `Settings.from_env()` reads the upper-case env vars. `get_settings()` is cached.
- `db.connect(path) -> sqlite3.Connection` (WAL, `row_factory=sqlite3.Row`, `check_same_thread=False`, foreign keys on). `db.init_db(conn)` creates the tables `sites, runs, versions, overrides, agent_tests, kv` exactly as in spec §3. `kv(key TEXT PK, value TEXT)` is for demo state. Also `q(conn, sql, *args) -> list[Row]`, `q1(...) -> Row|None`, `ex(...) -> int` (lastrowid, commits), `now_iso() -> str`, `dumps(obj) -> str`, `loads(s) -> Any`.
- `models`: dataclasses `Link(url, text, where)`, `PageInfo(title, description, og_site_name, og_description, first_paragraph, links, text_len, empty_app_root)`, `Page(url, title, description, link_text, signals: list[str], inlinks, depth, score, status, rendered, fetched_at, sha256)`, `CrawlResult(root_url, domain, site_name, summary, sitemap_url, disallowed, pages, errors, homepage_ok)`, `Item(url, title, description)`, `Section(title, items)`, `Doc(name, summary, details, sections)`, `Override(url, title, description, section, hidden, position)`. Each has `to_dict()` (`asdict`) and a classmethod `from_dict()`.
- `context.Ctx(settings, conn, client: httpx.AsyncClient, renderer)`.
- `main.create_app(settings: Settings|None=None) -> FastAPI`. Its lifespan connects the DB, runs `init_db`, creates the shared `httpx.AsyncClient`, and stores `Ctx` on `app.state.ctx`. `GET /healthz` returns `{"ok": true}`.

- [ ] **Step 1:** Write the tests. `test_init_db_creates_tables` expects the set of table names to include `{sites, runs, versions, overrides, agent_tests, kv}`, and running `init_db` twice must not raise. `test_healthz` uses `TestClient(create_app(Settings(db_path=tmp)))`, expects `GET /healthz` to return 200 with `{"ok": True}`, and checks that `GET /` renders 200.
- [ ] **Step 2:** Run `pytest -q`. Expected: FAIL (modules missing).
- [ ] **Step 3:** Implement the modules above. `GET /` renders `base.html`, with the header "llms.txt Generator" and an empty dashboard placeholder.
- [ ] **Step 4:** Run `pytest -q`. Expected: PASS.
- [ ] **Step 5:** Write `scripts/capture.py`. The CLI is `capture.py URL OUT.png [--width 1280] [--full]`, and `capture.py URL OUT.gif --frames N --interval S` takes N screenshots and saves them with Pillow (`save(..., save_all=True, duration=S*1000, loop=0)`). `--click SELECTOR` clicks before capturing.
- [ ] **Step 6:** Add the Dockerfile (Playwright base image, `pip install -r requirements.txt`, `CMD uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8000}`), `railway.json` (Dockerfile builder and `/healthz` healthcheck), and CI (`ubuntu-latest`, Python 3.12, `pip install -r requirements-dev.txt`, `pytest -q`).
- [ ] **Step 7:** Write `docs/deck/build_deck.js` (pptxgenjs, structured deck). The theme is black, white and `376CFF`, fonts are Arial, and the layouts are title / section / title-only. The first slides are: title, problem, ambiguities, who it's for (D1), decisions so far, build plan. Build it, then validate with the pptx skill's `validate.py`.
- [ ] **Step 8:** Commit, open PR 1 with screenshots of the home page and a deck thumbnail, and merge.

### Task 2 (PR 2a): Safety and extraction

**Files:** create `app/safety.py`, `app/extract.py`, `tests/test_safety.py`, `tests/test_extract.py`, `tests/fixtures/saas/*.html`.

**Interfaces (produces):**
- `class UnsafeURL(ValueError)`.
- `normalize_url(raw: str) -> str` returns the root URL `scheme://host/` and raises `UnsafeURL` on a bad scheme or an empty host.
- `site_domain(url_or_host: str) -> str` returns the lowercased host without `www.`.
- `in_scope(url: str, scope_domains: set[str]) -> bool` checks for an equal host or a `.domain` suffix after stripping `www.`.
- `check_host(host, port, settings, resolve=socket.getaddrinfo) -> None` raises `UnsafeURL` for ports other than 80/443/None, and for any resolved IP that is private, loopback, link-local, multicast, reserved or unspecified. Skipped when `settings.allow_private_hosts`.
- `@dataclass Fetched(url, status, headers, text, content_type)`.
- `async safe_get(client, url, settings, *, max_redirects=5, max_bytes=2_000_000, resolve=socket.getaddrinfo) -> Fetched` sets `follow_redirects=False`, re-checks the host on each `Location`, streams the body up to `max_bytes`, and decodes the text with the charset from headers, falling back to utf-8 with `errors="replace"`.
- `extract.parse_page(html: str, base_url: str) -> PageInfo` resolves links with `urljoin`, drops fragments, and keeps http(s) links only. `where` is `"nav"` for links inside `<nav>` or `<header>`, `"footer"` for links inside `<footer>`, and `"body"` otherwise. `text_len` is the length of the visible text after removing script, style and noscript. `empty_app_root` is True when `#root`, `#__next` or `#app` exists and has fewer than 50 characters of text.

- [ ] **Step 1:** Write the tests.
  - `test_normalize_url_variants`: `"  HTTP://WWW.Example.COM/path?x=1#y "` → `"http://www.example.com/"`, `"example.com"` → `"https://example.com/"`, and `"ftp://x"` raises.
  - `test_site_domain_strips_www`.
  - `test_in_scope_subdomains`: `docs.acme.com` is in scope for `{"acme.com"}`, and `notacme.com` is not.
  - `test_rejects_unsafe_targets`: with a fake resolver, `127.0.0.1`, `10.0.0.5`, `169.254.169.254`, `::1` and port 8080 all raise.
  - `test_safe_get_rechecks_redirect_hops`: a MockTransport 302 to `http://169.254.169.254/` raises `UnsafeURL`.
  - `test_safe_get_caps_body`.
  - `test_parse_page_groups_links`: on the saas fixture, the nav, footer and body links and their `where` are correct.
  - `test_parse_page_metadata`: title, meta description, og fields, first paragraph of at least 40 characters.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit. This lands together with Task 3 as PR 2.

### Task 3 (PR 2b + PR 3): Crawler and generator

**Files:** create `app/crawler.py`, `app/generator.py`, `tests/test_crawler.py`, `tests/test_generator.py`, `tests/fixtures/{docs,homeonly}/*.html`, and `tests/conftest.py::site_transport(pages: dict[str, str|tuple[int,str]])`.

**Interfaces:**
- Consumes: `safe_get`, `parse_page`, `in_scope`, `site_domain`, `models.*`.
- Produces:
  - `ACTION_WORDS: set[str]`.
  - `score(signals: list[str], inlinks: int, depth: int, action: bool) -> float` computes `nav+5, footer+2, home+2, sitemap+1, action+3, +0.5/inlink (≤3), −1 per segment beyond the first`.
  - `async crawl(root_url: str, *, ctx: Ctx, render_mode: str = "auto", on_progress: Callable[[dict], None] | None = None) -> CrawlResult` is a best-first crawl using `heapq`, with per-host `RobotFileParser` loaded lazily, per-host spacing of `1/rate_per_domain`, 4 concurrent fetches, the `max_pages` cap (or `max_pages_rendered` when rendering always), and the `crawl_timeout_s` deadline. Sitemaps come from robots.txt or `/sitemap.xml`, follow index files one level deep, and read at most 500 URLs. Assets are skipped by extension. Progress events look like `{"event": "fetched"|"rendered"|"skipped"|"error", "url": str, "found": int, "fetched": int, "rendered": int}`.
  - `async fingerprint(root_url: str, ctx: Ctx) -> str` returns the sha256 of the robots.txt text, the sorted sitemap URL and lastmod pairs, and the sorted homepage nav and footer links.
  - `generator.SECTIONS: list[tuple[str, tuple[str, ...]]]` holds the spec §5 table, in order.
  - `classify(page: Page) -> str`.
  - `build_doc(crawl: CrawlResult, overrides: list[Override] = (), name: str | None = None, summary: str | None = None) -> Doc`.
  - `render(doc: Doc) -> str`.
  - `validate(md: str) -> list[str]` returns error strings, and an empty list means valid.
  - `doc_urls(doc) -> set[str]`.

- [ ] **Step 1:** Write the crawler tests against MockTransport sites.
  - `test_crawl_ranks_nav_pages_first`: `/pricing` (nav) outranks `/blog/2019/post` (sitemap only).
  - `test_crawl_respects_robots_disallow`: `/admin` is never requested, and it appears in `result.disallowed`.
  - `test_crawl_stops_at_max_pages`.
  - `test_crawl_includes_subdomain_links`: the nav link to `app.acme.test/signup` appears.
  - `test_crawl_reads_sitemap_index`.
  - `test_fingerprint_changes_when_nav_changes`.
- [ ] **Step 2:** Write the generator tests.
  - `test_classify_examples`: pricing → Get started, `/docs/api` → Docs & API, `/legal/terms` → Optional, `/blog` → Resources, `/blog/2024/x` → Optional, `/about` → Company.
  - `test_title_prefers_nav_text_then_clean_title`: `"Pricing | Acme"` → `"Pricing"`.
  - `test_description_fallback_chain`.
  - `test_render_has_spec_shape`: starts with `"# Acme\n\n> "`, every list line matches `^- \[[^\]]+\]\(https?://[^)]+\)(: .+)?$`, and the sections are in order.
  - `test_overrides_rename_hide_move_reorder`.
  - `test_override_for_missing_page_is_ignored`.
  - `test_homepage_only_site_produces_valid_doc`: `validate(render(doc)) == []`, and there is at least one item.
  - `test_hostile_text_is_escaped_and_valid`.
  - `test_validate_flags_bad_structure`: no H1, two H1s, or H2 content that isn't a list item → errors.
- [ ] **Step 3:** Run the tests. Expected: FAIL.
- [ ] **Step 4:** Implement `crawler.py` and `generator.py`. The rendering hook in `crawl` is `fetch_html(url) -> (Fetched, rendered: bool)`, which in this task never renders.
- [ ] **Step 5:** Run the tests. Expected: PASS.
- [ ] **Step 6:** Add `scripts/generate.py URL` (a CLI that prints the llms.txt for a URL), used for PR evidence. Commit, then open and merge PR 2 (safety, extract, crawler) and PR 3 (generator), with screenshots of the CLI output for a real site.

### Task 4 (PR 4): run_check, submit flow, site page, hosted route

**Files:** create `app/monitor.py`, `app/sites.py`, `app/api.py`, `app/web.py`, `app/templates/{home,site}.html`, `app/templates/partials/{progress,llms}.html`, `tests/test_monitor.py`, `tests/test_api.py`.

**Interfaces:**
- Produces:
  - `sites.create_site(ctx, raw_url, render_mode) -> tuple[Row, str | None]` returns `(site, token)`, where `token` is None if the domain already exists. The token is `secrets.token_urlsafe(24)`, stored as sha256.
  - `get_site(ctx, domain) -> Row | None`.
  - `verify_token(site, token) -> bool` uses `hmac.compare_digest`.
  - `latest_version(ctx, site_id) -> Row | None`.
  - `publish(ctx, site) -> None` sets `published_at`, and `next_check_at = now + interval`.
  - `list_sites(ctx) -> list[dict]`.
  - `monitor.AlreadyRunning(Exception)` carries `.run_id`.
  - `async run_check(ctx, site_id, trigger) -> int` follows spec §6 steps 1–7. It writes the run's progress from `on_progress`, saves `runs.crawl` and `runs.pages`, creates the next version when the content changed, and always releases the lease in `finally`.
  - `start_check(ctx, site_id, trigger) -> int` acquires the lease synchronously, creates the run row, schedules `asyncio.create_task(_execute(...))`, and returns `run_id`. It raises `AlreadyRunning`. Split run_check: `begin_run(ctx, site_id, trigger) -> int` holds the lease and the row, and `async execute_run(ctx, run_id)` does the rest. `run_check` = begin + execute.
  - Web routes: `GET /` (home and dashboard), `POST /submit` (form; redirects to `/sites/{d}/manage?token=…` for a new site, or to `/sites/{d}` for an existing one), `GET /sites/{d}`, `GET /sites/{d}/runs/{id}/progress` (HTMX partial; polls every 1.5 s while running), `GET /s/{d}/llms.txt`.
  - API: `POST /api/sites`, `GET /api/sites`, `GET /api/sites/{d}`, `GET /api/sites/{d}/runs`, `GET /api/sites/{d}/runs/{id}`, `GET /api/sites/{d}/versions`, `GET /api/sites/{d}/versions/{n}`.
- [ ] **Step 1:** Write the tests, using a Ctx whose client wraps `site_transport`.
  - `test_first_run_creates_v1_draft`: the run is `published`, versions has one row with `number=1`, and `published_at` is NULL.
  - `test_second_identical_run_is_no_change`.
  - `test_homepage_403_marks_run_failed`: the run status is `failed`, and the error mentions 403.
  - `test_lease_released_after_exception`.
  - `test_hosted_route_404_until_published_then_text_plain`.
  - `test_post_api_sites_201_then_200_for_same_domain` (the second response has no `manage_url`).
  - `test_post_api_sites_422_on_unsafe_url` (the body has the error shape).
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement. Templates: home has a URL form with an Auto/Always toggle and a dashboard table. The site page has a status header, the progress card (when running), and the latest llms.txt in rendered and raw tabs with copy, download, hosted URL and the spec-valid badge.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Manual check: `uvicorn app.main:app`, submit a real site, and watch the progress. Capture a GIF of the progress card and a screenshot of the result. Open and merge PR 4.

### Task 5 (PR 5): Playwright render fallback and toggle

**Files:** create `app/render.py`, `tests/fixtures/jsshell/index.html`, and `tests/test_render.py`. Modify `app/crawler.py` (the `fetch_html` hook) and `app/main.py` (renderer lifecycle).

**Interfaces:**
- Produces:
  - `render.looks_empty(info: PageInfo, same_site_links: int) -> bool` returns True when `text_len < 200 or same_site_links < 3 or info.empty_app_root`.
  - `class Renderer` has `async render(url: str, settings) -> str`. It launches Chromium lazily on first use, shares one browser, opens at most 2 pages at a time, and routes every request through `check_host`, aborting disallowed ones. `goto(wait_until="networkidle", timeout=15000)` falls back to `"load"`. It also has `async close()`.
  - `Ctx.renderer: Renderer | None` (None disables rendering).
- [ ] **Step 1:** Write the tests.
  - `test_looks_empty_on_js_shell`, plus a counter-test on the saas fixture.
  - `test_crawl_auto_renders_empty_pages`: a fake renderer returns full HTML for the shell, `page.rendered` is True, and the links are found.
  - `test_crawl_always_mode_renders_everything_and_uses_lower_cap`.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement. The renderer is created in the lifespan and closed on shutdown.
- [ ] **Step 4:** Run the tests. Expected: PASS. Then do a manual crawl of a known SPA in Always mode and screenshot it.
- [ ] **Step 5:** Open and merge PR 5. Update the deck with the "difficult sites" slide.

### Task 6 (PR 6): Diffs, timeline, diff viewer, demo site

**Files:** create `app/diff.py`, `app/demo.py`, `app/templates/demo/*.html`, `app/templates/partials/{timeline,diff}.html`, `tests/test_diff.py`, `tests/test_demo.py`. Modify `app/api.py`, `app/web.py`, `app/monitor.py` (cache `versions.changes`).

**Interfaces:**
- Produces:
  - `diff.line_diff(old: str, new: str, context: int = 3) -> list[dict]`, where each hunk is `{old_start, new_start, lines: [{op, text, old_no, new_no}]}`, and `op` is one of `" "`, `"+"`, `"-"`.
  - `page_diff(old: Doc | None, new: Doc) -> list[dict]` of `{change, section, url, before, after}`, where `change` is one of `added`, `removed`, `changed`, `moved`, `site`.
  - `summarize(changes) -> {"added", "removed", "changed", "text"}`.
  - `diff_versions(ctx, site_id, frm: str | int, to: str | int) -> dict`, where `frm` is `"previous" | "original" | int` and `to` is `"latest" | int`.
  - API: `GET /api/sites/{d}/diff?from=previous&to=latest`.
  - Web: `GET /sites/{d}/diff?from=&to=` (partial).
  - Demo: `GET /demo/acme/{path}` serves revision `kv['demo_rev']` (1–3). `POST /demo/acme/_next` advances the revision and wraps from 3 back to 1.
- [ ] **Step 1:** Write the tests.
  - `test_line_diff_marks_added_removed_with_line_numbers`.
  - `test_line_diff_collapses_context`.
  - `test_page_diff_added_removed_changed_moved`.
  - `test_summarize_text`: `"+2 pages · −1 page · 1 changed"`.
  - `test_diff_api_previous_and_original`: three versions; `from=original` compares v1 with v3.
  - `test_demo_revisions_change_content`.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement. The timeline lists the runs (newest first) with outcome chips. The diff viewer has the [vs previous | vs original v1] toggle and version pickers, renders green and red lines with line numbers, and shows a "⋯ N unchanged lines" separator between hunks.
- [ ] **Step 4:** Run the tests. Expected: PASS. Manual: crawl the demo site, click Next revision, Crawl now, then capture the diff screenshots and a GIF.
- [ ] **Step 5:** Open and merge PR 6. Add the deck slide "proof of update".

### Task 7 (PR 7): Monitor loop, fingerprint, guard, held/accept, Crawl now

**Files:** modify `app/monitor.py`, `app/sites.py`, `app/api.py`, `app/web.py`, and `app/main.py` (start the loop and run `recover_stale`). Tests go in `tests/test_monitor.py` and `tests/test_api.py`.

**Interfaces:**
- Produces:
  - `monitor.due_sites(ctx) -> list[int]`.
  - `async loop(ctx, stop: asyncio.Event)` uses a semaphore of 3.
  - `recover_stale(ctx) -> int`.
  - The guard inside `execute_run` decides `held` and stores `runs.candidate`.
  - `sites.accept_held(ctx, site, run_id) -> int`, returning the new version number.
  - API: `POST /api/sites/{d}/crawl` (token) returns 202 `{run_id}` or 409 `{error, run_id}`. `POST /api/sites/{d}/runs/{id}/accept` (token).
  - Rate limiting: `RateLimiter(limit, window_s).hit(key) -> bool` in `api.py`, applied to submits (10/h per IP) and Crawl now (1/min per site), returning 429.
- [ ] **Step 1:** Write the tests.
  - `test_due_sites_only_published_and_due_and_unleased`.
  - `test_scheduled_run_skips_when_fingerprint_same`: no crawl requests beyond the fingerprint inputs, and the status is `no_change`.
  - `test_scheduled_run_full_crawls_after_7_days`.
  - `test_item_drop_over_50pct_is_held_and_live_untouched`.
  - `test_accept_held_publishes_candidate`.
  - `test_recover_stale_marks_running_failed`.
  - `test_crawl_now_twice_returns_409`.
  - `test_crawl_requires_token` (401).
  - `test_submit_rate_limited` (429).
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement.
- [ ] **Step 4:** Run the tests. Expected: PASS. Manual: set `TICK_S=5` and `CHECK_INTERVAL_H=0.002`, and screenshot the timeline filling up with scheduled runs.
- [ ] **Step 5:** Open and merge PR 7. Update the deck's monitoring architecture slide.

### Task 8 (PR 8): Manage link, editor, overrides, publish

**Files:** create `app/templates/manage.html` and `app/templates/partials/editor.html`. Modify `app/sites.py`, `app/api.py`, `app/web.py`. Tests go in `tests/test_sites.py`.

**Interfaces:**
- Produces:
  - `sites.save_overrides(ctx, site, overrides: list[Override], name: str | None, summary: str | None) -> int | None` regenerates from the latest run's stored `crawl` and returns the new version number, or None if unchanged. It creates a `trigger='edit'` run row.
  - `token_from_request(request, domain) -> str | None` checks the Bearer header, then `?token=`, then the `llms_{domain}` cookie.
  - API: `POST /api/sites/{d}/publish`, `PATCH /api/sites/{d}`, `PUT /api/sites/{d}/overrides`.
  - Web: `GET /sites/{d}/manage` sets the HttpOnly cookie on a valid token and returns 403 otherwise. `POST /sites/{d}/manage/save` takes JSON from the editor.
- [ ] **Step 1:** Write the tests.
  - `test_save_overrides_creates_edit_version`.
  - `test_overrides_survive_next_crawl`.
  - `test_manage_requires_token`.
  - `test_publish_sets_published_at_and_schedule`.
  - `test_patch_render_mode`.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement the editor: SortableJS lists for each section, inline inputs, a section dropdown, a hide toggle, Save, and Publish. Show "missing page" overrides and flag new pages as "new" (pages not present in the previous version).
- [ ] **Step 4:** Run the tests. Expected: PASS. Capture a GIF of a drag-and-drop reorder followed by Save.
- [ ] **Step 5:** Open and merge PR 8.

### Task 9 (PR 9): Agent test

**Files:** create `app/agent_test.py`, `app/templates/partials/agent_test.html`, `tests/test_agent_test.py`. Modify `app/monitor.py` (run it after publish when enabled), `app/api.py`, `app/web.py`.

**Interfaces:**
- Produces:
  - `QUESTIONS: list[tuple[str, str, str]]`, holding `(id, question, suggested_section)` for: signup, pricing, docs, contact, login, about.
  - Pydantic models `Answer(question_id: str, url: str | None, reason: str)` and `AgentAnswers(answers: list[Answer])`.
  - `ask_model(llms_txt: str, settings) -> list[Answer]` uses `anthropic.Anthropic().messages.parse(model=settings.agent_test_model, max_tokens=4000, output_config={"effort": "low"}, system=..., messages=[...], output_format=AgentAnswers)`, checks `stop_reason == "refusal"`, and runs in `asyncio.to_thread`.
  - `async run_agent_test(ctx, version_id, ask=ask_model) -> dict` returns `{score, total, results: [{id, question, url, passed, reason, hint}]}`. An answer passes when its URL is in `doc_urls(doc)` and `safe_get` returns 2xx. The result is stored in `agent_tests`.
  - `enabled(settings) -> bool`.
- [ ] **Step 1:** Write the tests, with `ask` stubbed.
  - `test_scores_only_urls_present_in_file`: a hallucinated URL fails.
  - `test_url_must_resolve_200`.
  - `test_hint_names_section_on_miss`.
  - `test_disabled_without_key_returns_503`.
  - `test_refusal_records_error`.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement. The card shows the score ring, the per-question rows (✓/✗, the URL, the hint) and a "Run agent test" button.
- [ ] **Step 4:** Run the tests. Expected: PASS. Manual run with a real key if one is available. Otherwise screenshot the stubbed result card, labelled as such.
- [ ] **Step 5:** Open and merge PR 9. Add the deck slide for the agent test.

### Task 10 (PR 10): Deploy to Railway, README

**Files:** modify `README.md`, `Dockerfile`, `railway.json`, `.env.example`.

- [ ] **Step 1:** README sections: what it is, a screenshot, quick start (`uv venv -p 3.12`, `uv pip install -r requirements-dev.txt`, `playwright install chromium`, `uvicorn app.main:app --reload`), configuration (a table of env vars), architecture (Mermaid), the API (link to `/docs`), deploying to Railway (step by step: the volume at `/data`, the env vars), tests, and a link to DECISIONS.
- [ ] **Step 2:** Deploy: create the Railway project and service from the GitHub repo, add a volume at `/data`, and set `DB_PATH=/data/app.db` and `APP_URL`. Verify that `/healthz` and a real crawl work in production. This needs Railway CLI auth; the user logs in once if it's missing.
- [ ] **Step 3:** Screenshots of the live app. Open and merge PR 10. Add the live URL to the README and the deck.

### Task 11 (PR 11): Install snippets, connection check, polish

**Files:** create `app/templates/partials/install.html`. Modify `app/sites.py` (`check_connection(ctx, site) -> dict`), `app/web.py`, `tests/test_sites.py`.

- [ ] **Step 1:** `test_check_connection_matches_hosted_content`: their `/llms.txt` equals ours → connected; it differs → `{"connected": False, "reason": ...}`.
- [ ] **Step 2:** Implement the snippets for Vercel (`vercel.json` rewrites), Netlify (`_redirects` 200 proxy), nginx (`proxy_pass`) and Cloudflare (a Redirect Rule), plus a Check connection button.
- [ ] **Step 3:** Polish pass: empty states, error toasts, mobile width, favicon. Finish the deck (architecture, tradeoffs, what production needs, demo script) and export it to PDF.
- [ ] **Step 4:** Open and merge PR 11. Run the final whole-branch review.
