# llms.txt Generator — Design

**Status:** approved for build · **Date:** 2026-11-30 · **Decision log:** [`DECISIONS.md`](../../../DECISIONS.md) (D1–D12)

This document is the buildable design. `DECISIONS.md` holds the *why* and
the options we turned down. This document holds the *what* and the *how*.
Where they differ, this document wins and `DECISIONS.md` gets updated.

---

## 1. Intent

Someone pastes a website URL. We crawl it, propose a spec-conformant
llms.txt organised around **what an agent can do on the site**, let the
owner review and edit it, then **host it at a stable URL and keep it
current**: re-crawling on a schedule or on demand, keeping the owner's
edits, and showing exactly what changed between every sweep. In Profound's
terms, we take the whole job off the brand's plate.

**Audience for the build:** the Profound team reviewing a take-home. They
grade working output across many kinds of site, code quality, product
thinking, and docs. The author has to explain every function live, so
**concise, readable code beats cleverness everywhere**.

### Goals
- Produce a correct llms.txt for a wide range of sites, including those
  that need JavaScript to render.
- Host the file and keep it updated automatically, with visible proof of
  each update (diffs against v1 and against the previous version).
- Make crawls observable: live progress, run history, and the reason
  behind every outcome.
- Run an agent test that scores whether an AI can route utility questions
  using only the file.
- Deploy publicly on Railway with clear docs.

### Non-goals
- User accounts, verifying who owns a site, multi-tenancy.
- Using an LLM to write the file. Rules produce it; an LLM is used only in
  the agent test.
- Generating `llms-full.txt` or per-page `.md` files.
- Starting from a site's own pre-existing llms.txt.
- Scaling out horizontally.

### Anti-goals (failure even if it "works")
- The output reads like a sitemap dump rather than a curated set of routes.
- A failed crawl or a bot wall replaces a good published file.
- The tool can be pointed at internal addresses (SSRF).
- Code the author can't explain in a walkthrough.

## 2. Architecture

One Python process on Railway: FastAPI serves the HTML pages, the JSON API
and the hosted files, and a background loop inside the same process runs
crawls. SQLite on a Railway volume stores everything.

```mermaid
flowchart LR
  U[Browser] -->|HTML + HTMX| W[FastAPI web routes]
  A[API clients] -->|JSON| API[FastAPI /api routes]
  LLM[Any agent] -->|GET /s/domain/llms.txt| H[Hosted file route]
  W & API & H --> S[(SQLite on volume)]
  W & API -->|start_check| M[monitor.run_check]
  L[Monitor loop<br/>every 60s] -->|due sites| M
  M --> C[crawler] --> G[generator] --> D[diff] --> S
  C -->|empty page?| R[Playwright render]
  M -->|after publish| T[agent_test] -->|Claude API| X[(Anthropic)]
```

### Modules (`app/`)
Each module should be explainable in about a minute.

| Module | Responsibility |
|---|---|
| `config.py` | Settings from environment variables, with defaults (see §10). |
| `db.py` | SQLite connection (WAL), schema creation, and small query helpers. Plain `sqlite3` with no ORM, so all SQL is visible. |
| `safety.py` | URL normalisation and the SSRF check (scheme, DNS resolution, IP classes), plus a `safe_get` that follows redirects one hop at a time and validates each hop. |
| `crawler.py` | robots.txt, sitemaps, the best-first crawl, the "looks empty" check, progress callbacks. Returns `CrawlResult`. |
| `extract.py` | Pure functions over HTML: page title, description, site name, nav, header and footer links, main-text length. |
| `render.py` | Playwright fallback: render one URL and return its HTML. Blocks requests to disallowed hosts. |
| `generator.py` | Classify pages into sections, choose titles and descriptions, apply overrides, and render llms.txt markdown. Pure functions. |
| `diff.py` | Line-level hunks (`difflib`) and page-level changes between two versions. Pure functions. |
| `monitor.py` | `run_check(site, trigger)`: fingerprint, crawl, generate, guard, publish a version, record the run. Also the background loop, leases and concurrency. |
| `agent_test.py` | Ask Claude the utility questions using only the file, then score the answers deterministically. |
| `api.py` | JSON routes with Pydantic models and one error shape. |
| `web.py` | HTML routes (Jinja2 templates and HTMX partials). Calls the same functions as `api.py`. |
| `main.py` | App factory. Its lifespan initialises the DB, recovers stale runs, and starts and stops the monitor loop. |

`templates/` holds Jinja2 templates. `static/` holds one CSS file, plus HTMX
and SortableJS loaded from a CDN with pinned versions.

## 3. Data model (SQLite)

```sql
sites(
  id INTEGER PK, domain TEXT UNIQUE,        -- normalised host, e.g. "acme.com"
  root_url TEXT,                            -- e.g. "https://acme.com/"
  manage_token_hash TEXT,                   -- sha256 of the manage token
  render_mode TEXT DEFAULT 'auto',          -- 'auto' | 'always'   (D4)
  published_at TEXT NULL,                   -- NULL = draft; hosted URL 404s until set
  name_override TEXT NULL, summary_override TEXT NULL,
  next_check_at TEXT NULL,                  -- the schedule (D6); NULL while draft
  checking_since TEXT NULL,                 -- lease; NULL = not running
  fingerprint TEXT NULL, last_full_crawl_at TEXT NULL,
  held_reason TEXT NULL,                    -- set when the safety guard holds an update
  created_at TEXT)

runs(
  id INTEGER PK, site_id FK, trigger TEXT,  -- 'submit' | 'scheduled' | 'manual' | 'edit'
  status TEXT,                              -- 'running' | 'no_change' | 'published' | 'failed' | 'held'
  started_at TEXT, finished_at TEXT NULL,
  pages_found INT, pages_fetched INT, pages_rendered INT,
  current_url TEXT NULL, log TEXT,          -- JSON list, last 50 lines
  pages TEXT,                               -- JSON evidence: [{url, status, fetched_at, sha256, rendered}]
  crawl TEXT NULL,                          -- JSON CrawlResult (all pages + metadata) so edits regenerate without re-crawling
  candidate TEXT NULL,                      -- JSON {content, doc} of a held update, so the owner can accept it
  error TEXT NULL, version_id INT NULL)

versions(
  id INTEGER PK, site_id FK, number INT,    -- 1, 2, 3… per site; v1 = baseline
  content TEXT,                             -- the llms.txt
  items TEXT,                               -- JSON: structured Doc (see §5) used for page diffs
  changes TEXT,                             -- JSON page-level diff vs previous version (cached)
  run_id INT, created_at TEXT,
  UNIQUE(site_id, number))

overrides(
  site_id FK, url TEXT,                     -- normalised page URL
  title TEXT NULL, description TEXT NULL, section TEXT NULL,
  hidden INT DEFAULT 0, position INT NULL,
  PRIMARY KEY(site_id, url))

agent_tests(
  id INTEGER PK, version_id FK, score INT, total INT,
  results TEXT,                             -- JSON per question
  model TEXT, created_at TEXT)
```

All timestamps are ISO-8601 UTC strings. Schema creation is idempotent
(`CREATE TABLE IF NOT EXISTS`), so no migration tool is needed.

**Versions** are created only when the generated content differs from the
latest version. A run with no difference records `no_change`. Edits made
through the manage link create versions with `trigger='edit'`, so the
audit trail is complete.

## 4. Crawler (`crawler.py`, `extract.py`, `render.py`, `safety.py`)

**Input:** a root URL and a render mode. **Output:** a `CrawlResult` with
the site name, summary, sitemap URL, robots-disallowed prefixes, the
fingerprint inputs, and a list of `Page(url, title, description, link_text,
signals, score, status, rendered)`.

1. **Normalise and validate.** Accept a bare domain or a URL. Default to
   `https`, lowercase the host, drop the fragment, and treat the root as
   `scheme://host/`. Run the SSRF check (§8).
   - **Site identity:** `sites.domain` is the submitted host with a
     leading `www.` removed, so `www.acme.com` and `acme.com` are one site.
     If the homepage redirects to another host (`acme.com` → `acme.io`),
     `root_url` becomes the final URL. The site keeps the domain it was
     submitted under.
   - **Crawl scope:** a URL is *in scope* if its host equals one of the
     **scope domains** (the submitted domain and the domain the homepage
     redirected to, both without `www.`) or is a subdomain of one. So
     `docs.acme.com` and `app.acme.com/signup` count, and `twitter.com`
     doesn't. This is a suffix check: no Public Suffix List dependency is
     needed.
   - robots.txt, rate limiting and concurrency apply **per host**, and
     each host's robots.txt is fetched lazily and cached for the crawl.
2. **robots.txt.** Fetch it and parse it with `urllib.robotparser`. Record
   the `Sitemap:` lines and the `Disallow` prefixes that apply to `*`. URLs
   disallowed for our user agent are never fetched.
3. **Sitemaps.** Use the sitemaps listed in robots.txt, or fall back to
   `/sitemap.xml`. Follow sitemap indexes one level deep. Read at most 500
   URLs and keep their `lastmod`. Skip `.gz` files.
4. **Homepage.** Fetch it, with the render fallback. Extract the site name
   (`og:site_name`, then the cleaned `<title>`), the summary (`meta
   description`, then `og:description`), and links grouped by where they
   appear: `<nav>`/`<header>` → `nav`, `<footer>` → `footer`, and anything
   else → `body`.
5. **Best-first crawl.** Keep a priority queue of candidate URLs
   (same registrable host only, http(s), not a static asset by extension,
   robots-allowed, query strings dropped). Pop the highest-scoring
   candidate, fetch it, extract its metadata and links, and add newly
   found links or boost their scores (inlinks). Stop at the page cap
   (`MAX_PAGES`, default 60; 25 in `always` render mode), when the queue is
   empty, or at the crawl time limit (`CRAWL_TIMEOUT_S`, default 90).
   Concurrency within a crawl is 4, and requests are spaced at least
   `1 / RATE_PER_DOMAIN` seconds apart (default 2/s).
6. **Score** (explainable, additive):
   `nav +5 · footer +2 · homepage body link +2 · in sitemap +1 ·
   action keyword in path or link text +3 · each inlink +0.5 (max +3) ·
   −1 per path segment beyond the first`.
7. **The "looks empty" check (D4).** In `auto` mode, a page fetched without
   rendering is re-fetched with Playwright if its visible main text is under
   200 characters, or it has fewer than 3 same-site links, or it has an
   empty app root (`#root`, `#__next`, `#app`). In `always` mode every
   fetch is rendered. Rendering shares one Chromium browser across the
   process, with at most 2 pages open at a time.
8. **Progress.** The crawler calls `on_progress(event)` after each fetch.
   `monitor` writes these to the run row (counts, `current_url`, log line).

**Every fetch:** `User-Agent: LlmsTxtGenerator/1.0 (+<app url>)`,
`Cache-Control: no-cache`, a 10-second timeout, a 2 MB body cap, HTML
content types only for pages, and at most 5 redirects, each validated
through `safe_get`.

## 5. Generator (`generator.py`)

The generator is a pure function of the crawl result, the overrides and the
site-level overrides. It returns a `Doc`, which `render()` turns into
markdown.

**`Doc`** = `{name, summary, details: [str], sections: [{title, items:
[{url, title, description}]}]}`. This structure is stored as
`versions.items`, and `diff.py` uses it for page-level diffs.

**Sections** are assigned by the first matching rule, checked against the
path segments, link text and title (case-insensitive):

| Section | Keywords |
|---|---|
| Get started | signup, sign-up, register, get-started, start, trial, demo, pricing, plans, login, log-in, sign-in, contact, contact-sales, book |
| Docs & API | docs, documentation, api, reference, developers, developer, sdk, quickstart |
| Product | product, products, features, solutions, platform, integrations, use-cases, enterprise |
| Resources | blog *(index only)*, resources, guides, learn, case-studies, customers, help, support, faq, webinars, academy, changelog |
| Company | about, company, careers, jobs, team, press, news |
| Optional | privacy, terms, legal, cookies, security, status, sitemap, individual blog posts or articles (path depth ≥ 2 under blog/news), social profiles |
| *Pages* | fallback for anything unmatched with score ≥ 3; below that, it goes to Optional |

**Selection:** at most 10 items per section (Optional 12), and about 50 in
total. Within a section, items are sorted by score. Empty sections are
dropped. Section order follows the table.

**Title:** the nav link text if it is 2–40 characters and not generic
("click here", "learn more"). Otherwise the `<title>` with the site-name
segment removed (split on `| – — - :` and keep the segment that isn't the
site name).

**Description:** `meta description` → `og:description` → the first
paragraph of at least 40 characters in `<main>` or the body → a template
by section (e.g. "Pricing and plans", "Documentation"). Whitespace is
collapsed, the result is truncated to 160 characters on a word boundary,
and newlines are removed.

**Overrides** are applied after classification and keyed by normalised
URL. They can set title, description or section, hide an item, or set its
position. An override whose page isn't in the current crawl is **kept but
ignored**, so a crawl cut short by a cap doesn't wipe the owner's edits. It
applies again if the page comes back. The manage view lists such overrides
as "page not found in last crawl".

**Output format** (spec v2.1). The file is hosted on *our* domain, so every
link is **absolute**; relative links would resolve against our host and
break.

```markdown
# {name}

> {summary}

- Sitemap: {sitemap_url}
- Not for automated access (robots.txt): /admin, /checkout

## Get started

- [Pricing](https://acme.com/pricing): Plans and per-transaction fees
...

## Optional

- [Terms of Service](https://acme.com/legal/terms): ...
```

If the summary is empty, the blockquote is omitted. If there's nothing to
say, the details list is omitted. Markdown special characters in titles
(`[`, `]`) are escaped. A `validate(markdown)` function checks the spec
structure: exactly one H1 first, an optional blockquote next, no H1/H2
inside the details, and H2 sections containing only `- [text](url)` or
`- [text](url): notes` list items. Tests use it, and the UI shows its
result as a "Spec valid ✓" badge.

## 6. Monitoring (`monitor.py`)

**The schedule lives in the database.** `loop()` starts in the FastAPI
lifespan and runs every `TICK_S` (60 seconds):

```
due = sites WHERE published_at IS NOT NULL AND next_check_at <= now
            AND (checking_since IS NULL OR checking_since < now - LEASE_S)
for site in due: spawn run_check(site, 'scheduled') under a semaphore of 3
```

**`run_check(site, trigger)`:**
1. **Lease:** an atomic `UPDATE sites SET checking_since=now WHERE id=?
   AND (checking_since IS NULL OR stale)`. If no row was updated, another
   check is running: return the active run. The API turns that into `409`.
2. Insert a `runs` row with `status='running'`.
3. **Scheduled only:** fetch the fingerprint inputs (robots.txt, the sitemap
   URL set and lastmods, the homepage's nav and footer link set) and hash
   them. If the hash equals `sites.fingerprint` and the last full crawl was
   under 7 days ago, finish with `no_change`. (Checking weekly anyway
   catches content changes the cheap signals miss.) `submit` and `manual`
   always crawl fully.
4. Crawl, generate (with overrides), and render the markdown.
5. **Safety guard (D5):** if the crawl failed or the homepage could not be
   fetched → `failed`. If the item count is under 50% of the latest
   version's → `held`, with `held_reason` set, the candidate
   `{content, doc}` stored on the run, and the live version untouched. The
   guard applies to every trigger, Crawl now included. **Leaving `held`:**
   the owner reviews the held run's diff and clicks **Accept update**
   (`POST /api/sites/{domain}/runs/{id}/accept`), which publishes the
   candidate as a new version and clears `held_reason`. Alternatively, a
   later crawl that passes the guard publishes normally and clears it.
6. If the content equals the latest version's content → `no_change`.
   Otherwise insert version N+1 with its cached page-level `changes` →
   `published`.
7. Finally: store the fingerprint and `last_full_crawl_at`, set
   `next_check_at = now + CHECK_INTERVAL_H` (24 hours) if the site is
   published, release the lease, and set `finished_at`. If an agent test
   is configured and a version was created, schedule it in the background.

Every outcome goes through a `try/finally`, so the lease is always
released.

**Startup recovery:** runs still marked `running` from a previous process
are set to `failed` ("interrupted by restart"), and their leases are
cleared.

**Submit** creates the site as a draft and calls `run_check(site,
'submit')` immediately as a background task. **Crawl now** does the same
with `'manual'`. Drafts are crawled only on submit or Crawl now, never by
the loop.

## 7. Diffs (`diff.py`)

- **`line_diff(old, new, context=3)`** uses `difflib.SequenceMatcher`
  opcodes over lines and returns `hunks: [{old_start, new_start, lines:
  [{op, text, old_no, new_no}]}]`. Unchanged stretches longer than the
  context are collapsed out of the hunks.
- **`page_diff(old_doc, new_doc)`** keys items by URL and returns
  `[{change: added|removed|changed|moved, section, url, before, after}]`.
  `moved` means the section changed. The name and summary are compared too
  and reported as `site` changes.
- **`summary(changes)`** returns counts, `{added, removed, changed}`, and a
  one-line English changelog.
- **Comparison modes:** `from` is a version number, or `previous`
  (default) or `1` (the original). `to` defaults to the latest version. In
  the UI, every timeline entry can show **vs previous** and **vs original
  v1**.

## 8. Guardrails (`safety.py` and elsewhere)

- **SSRF:** only `http` and `https`. The host is resolved with
  `getaddrinfo`, and the request is rejected if *any* resolved address is
  private, loopback, link-local, multicast, reserved or unspecified (this
  covers `169.254.169.254`, `::1` and `10/8`). Ports are limited to
  80/443. Every redirect hop is re-checked. The same check guards
  Playwright through `page.route`, which blocks sub-requests to disallowed
  hosts. Known gap: DNS rebinding between the check and the connect. The
  production fix is to pin the resolved IP in a custom transport.
- **Politeness and bounds:** see §4.
- **Rate limits:** an in-memory sliding window per client IP (taking the
  first `X-Forwarded-For` hop behind Railway's proxy): 10 submits per
  hour, and 1 Crawl now per site per minute. Exceeding either returns
  `429`.
- **One site per domain.** Resubmitting a tracked domain redirects to its
  public page. Only the original submitter has the manage token.
- **Manage token:** `secrets.token_urlsafe(24)`, stored as a sha256 hash and
  compared with `hmac.compare_digest`. It is shown once, as a manage link
  (`/sites/{domain}/manage?token=…`), and also set as an HttpOnly cookie
  scoped to that site's path for convenience.

## 9. API and UI

### JSON API (`/api`, OpenAPI docs at `/docs`)
One error shape everywhere: `{"error": {"code": "...", "message": "..."}}`.

| Method & path | Auth | Purpose |
|---|---|---|
| `POST /api/sites` `{url, render_mode?}` | — | Create the site and start the crawl. `201` returns `{site, manage_url, run_id}`. If the domain is already tracked, `200` returns `{site}` and no token. |
| `GET /api/sites` | — | List all sites with status. |
| `GET /api/sites/{domain}` | — | Status, latest version, next check, held reason. |
| `POST /api/sites/{domain}/crawl` | token | Crawl now. `202` returns `{run_id}`; `409` returns `{run_id}` of the active run. |
| `POST /api/sites/{domain}/publish` | token | Publish the draft. `200`. |
| `PATCH /api/sites/{domain}` `{render_mode?, name?, summary?}` | token | Update settings. |
| `PUT /api/sites/{domain}/overrides` `[{url, title?, description?, section?, hidden?, position?}]` | token | Replace the overrides and regenerate from the last crawl, creating a version with `trigger='edit'` if the content changed. |
| `GET /api/sites/{domain}/runs` · `/runs/{id}` | — | Sweep history, or one run with live progress. |
| `GET /api/sites/{domain}/versions` · `/versions/{n}` | — | Version list, or one version's content and items. |
| `GET /api/sites/{domain}/diff?from=previous&to=latest` | — | `{from_version, to_version, summary, pages, hunks}`. |
| `POST /api/sites/{domain}/runs/{id}/accept` | token | Publish a held run's candidate (§6). |
| `POST /api/sites/{domain}/agent-test` | token | Run the agent test on the latest version. |
| `GET /s/{domain}/llms.txt` | — | The published file as `text/plain; charset=utf-8`. `404` while the site is a draft. |

The token is sent as `Authorization: Bearer <token>`, as `?token=`, or via
the site cookie. Requests use Pydantic models, so a malformed body returns
`422` in the shared error shape.

### Pages (Jinja2, HTMX, black and white with a blue accent)
1. **`/`**: a URL input with a "Render JavaScript: Auto / Always" toggle,
   and a dashboard table of sites (status pill, version, last checked,
   last changed, next check, agent score).
2. **`/sites/{domain}`** (public): the status header. While a run is
   active, a **live progress card** refreshes every 1.5 seconds (counts,
   current URL, log tail). Then the **latest llms.txt**: rendered and raw
   tabs, copy and download buttons, the hosted URL and the spec-valid
   badge. Then the agent test card, the **sweep timeline**, and the **diff
   viewer** (vs previous / vs original v1 toggle, version pickers, summary
   chips, unified green and red diff with line numbers and collapsed
   context). Last, an **install card** with snippets for Vercel, Netlify,
   nginx and Cloudflare and a "Check connection" button that fetches
   `https://{domain}/llms.txt` and compares it with ours.
3. **`/sites/{domain}/manage`** (token): everything on the public page,
   plus Crawl now, Publish (while a draft), the render-mode toggle, and the
   **editor**. Items are grouped by section and draggable (SortableJS).
   Each item can have its title and description edited inline, its section
   changed from a dropdown, or be hidden. The name and summary are
   editable. Saving calls the overrides endpoint.

## 10. Agent test (`agent_test.py`)

- **Questions** (fixed): sign up · pricing · docs or API · contact support
  or sales · log in · what the company does (answered with the most
  relevant URL, for example the homepage or about page).
- **One Claude call** per test, using the official `anthropic` SDK's
  `client.messages.parse(..., output_format=AgentAnswers)` with a Pydantic
  model `[{question_id, url | null, reason}]`, so the output is validated
  JSON. The system prompt says to answer using only the provided llms.txt.
  The model is `AGENT_TEST_MODEL`, defaulting to `claude-opus-5-5` (the
  current default model) at `effort: "low"`, since this is a simple routing
  task. Before reading the output, check `stop_reason`: a `refusal` or a
  parse failure records the test as errored and doesn't crash the run.
- **Scoring is deterministic.** An answer passes if its URL appears in the
  file *and* `safe_get` returns 2xx (after redirects). Each miss gets a
  fix-it hint naming the section where a matching page would belong.
- If `ANTHROPIC_API_KEY` is unset, the feature is hidden and the endpoint
  returns `503 {code: "agent_test_disabled"}`.

## 11. Configuration (environment variables)

`DB_PATH` (`./data/app.db`; Railway: `/data/app.db`) · `APP_URL` ·
`RENDER_MODE_DEFAULT` (`auto`) · `MAX_PAGES` (60) · `MAX_PAGES_RENDERED`
(25) · `CRAWL_TIMEOUT_S` (90) · `RATE_PER_DOMAIN` (2) ·
`CHECK_INTERVAL_H` (24) · `TICK_S` (60) · `LEASE_S` (900) ·
`ANTHROPIC_API_KEY` (optional) · `AGENT_TEST_MODEL` ·
`ALLOW_PRIVATE_HOSTS` (false; tests only).

## 12. Testing

- `pytest` with `pytest-asyncio`. HTTP is mocked with
  **`httpx.MockTransport`**, so no extra mocking library is needed. The
  crawler accepts an injected client, and the SSRF resolver is injectable.
- Fixture sites live in `tests/fixtures/<site>/…html`: a SaaS marketing site,
  a docs site, a JS-shell page (to trigger rendering), and a site with no
  sitemap.
- **Coverage targets:** SSRF rules (incl. redirect hops) · robots
  disallow · scoring order · section classification · title and
  description fallbacks · overrides · `validate()` on generated output ·
  line and page diffs · `run_check` outcomes (no_change, published, held,
  failed, lease conflict) on a temporary database · the main API status
  codes via FastAPI's `TestClient`.
- Playwright and Claude are not called in unit tests. `render.py` and the
  model client are injected and stubbed.
- GitHub Actions runs the tests on every PR.

## 13. Deployment

- `Dockerfile` based on `mcr.microsoft.com/playwright/python` (a pinned
  tag, so Chromium is preinstalled), dependencies installed from
  `requirements.txt`, and a single `uvicorn app.main:app --host 0.0.0.0
  --port $PORT` worker. The in-process scheduler requires exactly one
  worker.
- Railway: one service built from the GitHub repo, a volume mounted at
  `/data`, and the environment variables from §11. Python 3.12.
- The README covers local setup with `uv`, running the tests, configuration,
  and deploying to Railway step by step.

## 14. Build order (each step is one PR, merged with a merge commit)

| # | PR | Leaves you able to… |
|---|---|---|
| 1 | Scaffold: app factory, config, db schema, health route, Dockerfile, CI, `scripts/capture.py`, deck generator + first deck | run the app and tests |
| 2 | `safety` + `extract` + `crawler` (no rendering) with fixtures | crawl a site from a test |
| 3 | `generator` + `validate` | produce a spec-valid llms.txt from a crawl |
| 4 | `monitor.run_check` + submit flow + site page with live progress + hosted route | **demo end to end locally** |
| 5 | Playwright render fallback + toggle | JavaScript-heavy sites (graded) |
| 6 | Versions + `diff` + timeline and diff viewer (vs previous / vs v1) + **demo site** | show proof of updates |
| 7 | Monitor loop + fingerprint + guard + held/accept + Crawl now | automated updates |
| 8 | Manage link + editor + overrides + publish | owner review (D3) |
| 9 | Agent test | the "beyond baseline" story |
| 10 | Deploy to Railway + README deploy guide | **share a live URL** |
| 11 | Install snippets + connection check + polish | finished product |

**Demo site (PR 6).** Real sites rarely change during a review, so the app
serves a small fictional SaaS site at `/demo/acme/` with three
**revisions** (r1 → r2 adds a pricing tier and a docs page and edits a
description; r2 → r3 removes a page and renames another). A "Next
revision" button on the demo site's own page advances it, so in one
minute a reviewer can watch Crawl now produce v2 and v3 and read real
diffs against v1. In the deployed app it is crawled through its public
URL like any other site. Locally, `ALLOW_PRIVATE_HOSTS=true` permits
loopback. The same HTML doubles as a test fixture.

Every PR also updates the deck (`docs/deck/`) and `DECISIONS.md` where a
decision changed.

## 15. Calls made in this document (the author should check these)

- Page caps (60, or 25 when rendering) and 4-way crawl concurrency.
- The scoring weights and the keyword tables in §4 and §5.
- A weekly forced full crawl even when the fingerprint is unchanged. This
  is added to D5. The ETag/Last-Modified fingerprint signal from D5 is
  dropped, because the homepage link set already covers structural change.
- Absolute URLs in the output, because the file is hosted on our domain.
- Edits create versions (`trigger='edit'`), so the audit trail is complete.
- Crawl now, publish, edits and the agent test require the manage token.
  Viewing is public.
- Drafts aren't scheduled; only published sites are monitored.
- Crawl scope is the submitted domain plus its subdomains (and those of a
  redirect target), using a suffix check rather than the Public Suffix List.
- Held updates are released by the owner (Accept update) or by a later
  crawl that passes the guard. The guard is never skipped.
- Overrides for missing pages are kept and ignored, not deleted.
- Each run stores its full crawl result, so edits regenerate without
  re-crawling.
- The JavaScript render fallback moves up to PR 5, because coverage across
  many sites is graded.
- A built-in demo site with revisions makes monitoring demonstrable.
