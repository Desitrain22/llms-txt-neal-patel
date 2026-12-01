# llms.txt Generator

Paste a website URL and get an [llms.txt](https://llmstxt.org/) that follows the spec, hosted at a stable URL and
kept up to date as the site changes. The file is **curated for AI agents**: it says what an agent can *do* on the
site (sign up, see pricing, read the docs, call the API) and where to go, rather than listing every page. We host
the file and keep it current. The site owner does one thing, once: point `their-site.com/llms.txt` at our URL.

Every design decision and its tradeoff is recorded in [`DECISIONS.md`](DECISIONS.md) (D1–D12).

**Live app:** https://web-production-a315d0da.up.railway.app

Try it in about two minutes:
1. **Open the demo site's owner view:** [manage link for the demo](https://web-production-a315d0da.up.railway.app/sites/web-production-a315d0da.up.railway.app/demo/acme/manage?token=lxuUqw5CYdcdfwa26YPzyMux_VtqYAJc). This link is shared on purpose, so anyone can drive the demo.
2. Open the [demo site](https://web-production-a315d0da.up.railway.app/demo/acme/) and click **Advance to next revision**.
3. Back on the owner view, click **Crawl now**. You'll get v2, with a green/red diff against v1.
4. Edit a title, drag an item, hide a page, and **Save**. Your edits survive the next crawl.
5. Live hosted files to look at: [resend.com](https://web-production-a315d0da.up.railway.app/s/resend.com/llms.txt) and [excalidraw.com](https://web-production-a315d0da.up.railway.app/s/excalidraw.com/llms.txt). Excalidraw's site is built entirely in JavaScript and was rendered with Chromium.
6. Submit your own site on the [home page](https://web-production-a315d0da.up.railway.app/). The API docs are at [/docs](https://web-production-a315d0da.up.railway.app/docs).

## Features

- **Crawl → curated, utility-first llms.txt.** A best-first crawl ranks pages using nav, footer, sitemap, link depth
  and action words. It respects robots.txt and groups pages into *Get started · Docs & API · Product · Resources ·
  Company · Optional*. Every file is checked against the spec's structure. ([D2](DECISIONS.md#d2-key-page-selection-rules-based-and-utility-first-no-llm-in-the-core-path))
- **Hosted URL.** `/s/{domain}/llms.txt` serves the latest published version as `text/plain`. An install card gives
  copy-ready snippets for Vercel, Netlify, Cloudflare and nginx, and a live **Check connection** button. ([D1](DECISIONS.md#d1-users-and-update-model-profound-hosts-and-owns-everything-option-c))
- **Live immediately, editable.** The first crawl publishes straight away. There are no accounts: the owner edits
  through a private manage link (or, in open mode, anyone can), and can rename, describe, move, hide and
  drag-to-reorder items. Edits are re-applied on every re-crawl. A review-before-publish step is available behind
  `REVIEW_BEFORE_PUBLISH`.
  ([D3](DECISIONS.md#d3-ownership-of-the-file-review-once-then-automatic-option-b))
- **Scheduled monitoring.** Published sites are re-checked every 24 h by default. A cheap fingerprint (robots.txt,
  sitemap and nav links) skips the full crawl when nothing structural has moved. A **safety guard** holds any update
  that drops more than half the pages, so a bot wall can't replace a good file. **Crawl now** does a full live crawl
  on demand. ([D5](DECISIONS.md#d5-monitoring-scheduled-re-crawls-crawl-now-and-visible-proof-of-every-update))
- **Diffs.** Every sweep is recorded, including those that found no change. Any two versions can be compared
  **vs previous** or **vs the original v1**, with green and red line diffs and page-level changes. The UI and the API
  use the same diff function. ([D10](DECISIONS.md#d10-change-history-structured-diffs-between-sweeps-available-in-the-api-and-the-ui))
- **JavaScript rendering fallback.** Pages are fetched as plain HTML first. Only pages that look like an empty JS
  shell are re-rendered in headless Chromium, and a per-site **Always** toggle renders every page. ([D4](DECISIONS.md#d4-difficult-sites-fetch-first-render-when-needed-with-a-toggle-to-always-render))
- **Agent test.** Claude gets *only* the llms.txt and a fixed set of utility questions. Our code then scores the
  answers deterministically. This is optional and needs `ANTHROPIC_API_KEY`. ([D7](DECISIONS.md#d7-beyond-the-baseline-the-agent-test))
- **JSON API** for everything the UI does, with OpenAPI docs at [`/docs`](http://localhost:8000/docs).
- **Built-in demo site** at `/demo/acme/`, a fictional SaaS site with three revisions. You can watch monitoring
  produce v2 and v3 and read real diffs in about a minute.
- **SSRF-safe fetching.** Only http(s) is allowed. DNS is resolved and private, loopback and metadata addresses
  are refused, and every redirect hop is checked again. Requests are rate-limited per host.
  ([D9](DECISIONS.md#d9-guardrails-for-a-public-url-fetching-service))

| Live crawl progress | Diff vs the original v1 |
|---|---|
| ![Live crawl](docs/pr-assets/feat-submit-flow/after-live-crawl.gif) | ![Diff vs original](docs/pr-assets/feat-diffs-demo/after-diff-vs-original.png) |

![Install card with a passing connection check](docs/pr-assets/feat-install-readme/after-install-card-connected.png)

## Quick start

### With Docker: one command

Requires only Docker (Docker Desktop, or Docker Engine with the Compose plugin).

```bash
docker compose up --build
```

Open <http://localhost:8000>. That's everything: [`compose.yaml`](compose.yaml) builds the same
[`Dockerfile`](Dockerfile) production runs (Python, the app and Chromium for the JS-rendering fallback) and keeps
the SQLite database in a Docker volume, so your sites and versions survive restarts. Nothing else to install or
configure. Locally it also turns on `ALLOW_PRIVATE_HOSTS`, so the [demo site](http://localhost:8000/demo/acme/)
works straight away (the port is bound to `127.0.0.1` only, for that reason).

```bash
python scripts/smoke.py           # optional: submit the demo site, crawl, publish and print the hosted file
docker compose down               # stop (data is kept)
docker compose down -v            # stop and wipe the database
PORT=9000 docker compose up       # if 8000 is taken (PowerShell: $env:PORT=9000; docker compose up)
```

Optional settings are read from your shell or a `.env` file next to `compose.yaml`: `ANTHROPIC_API_KEY` enables
the agent test, `OWNER_TOKENS=false` turns on open mode, and `REVIEW_BEFORE_PUBLISH=true` brings back the draft
step. CI runs this exact stack on every PR (the `docker` job
in [`ci.yml`](.github/workflows/ci.yml)).

### Without Docker

Requires Python 3.12.

```bash
uv venv -p 3.12                          # or: python3.12 -m venv .venv
source .venv/bin/activate                # Windows: .venv\Scripts\activate
uv pip install -r requirements-dev.txt   # or: pip install -r requirements-dev.txt
python -m playwright install chromium    # only needed for the JS-rendering fallback
uvicorn app.main:app --reload
```

Open <http://localhost:8000>, paste a URL and press **Generate llms.txt**. The redirect after submitting carries
your private manage link: save it, because it is how you edit or re-crawl that site.

**Try the demo site locally.** The demo (`/demo/acme/`) is served by this same app on `localhost`. The SSRF guard
refuses loopback and private addresses, so locally you have to allow them:

```bash
ALLOW_PRIVATE_HOSTS=true uvicorn app.main:app --reload
# PowerShell: $env:ALLOW_PRIVATE_HOSTS="true"; uvicorn app.main:app --reload
```

Then open <http://localhost:8000/demo/acme/>, click **Generate llms.txt for this site** (it pre-fills the form),
submit, and wait for the crawl to finish (it publishes automatically). Click **Advance to next revision** on the demo site, then
**Crawl now**, and you get v2 with its diff. The demo has the
install redirect in place, so **Check connection** shows ✓. Never enable `ALLOW_PRIVATE_HOSTS` on a public
deployment. In production the demo is crawled through its public URL, so it doesn't need the flag.

To use a config file, copy `.env.example` to `.env` and run `uvicorn app.main:app --reload --env-file .env`.

To generate an llms.txt from the command line, without the server (this does a live crawl):

```bash
python scripts/generate.py https://example.com            # print the llms.txt
python scripts/generate.py https://example.com --pages    # print the ranked pages instead
```

**Tests**

```bash
pytest -q
```

The suite runs in about 10 seconds with no network access. Sites are served from fixture HTML through
`httpx.MockTransport`. The one test that uses real Chromium skips itself if Chromium isn't installed.

## Configuration

All settings are environment variables, and all are optional. They are read once at startup by
[`app/config.py`](app/config.py). Booleans accept `1/true/yes/on`. [`.env.example`](.env.example) lists them all.

| Variable | Default | What it does |
|---|---|---|
| `DB_PATH` | `./data/app.db` (Docker: `/data/app.db`) | SQLite file. Its directory is created if missing. |
| `APP_URL` | `http://localhost:8000` | Public base URL. Used for hosted URLs, manage links, the connection check and the crawler's `User-Agent`. |
| `RENDER_MODE_DEFAULT` | `auto` | Fallback render mode (`auto` or `always`) when a submission doesn't name a valid one. |
| `RENDER_ENABLED` | `true` | `false` never starts Chromium, so JS-only pages are kept as fetched. Useful on low-memory hosts. |
| `MAX_PAGES` | `60` | Maximum pages per crawl. |
| `MAX_PAGES_RENDERED` | `25` | Page cap for sites set to "Render JavaScript: Always". |
| `CRAWL_TIMEOUT_S` | `90` | Time budget for a whole crawl, in seconds. |
| `RATE_PER_DOMAIN` | `2` | Maximum requests per second to any one host. |
| `CHECK_INTERVAL_H` | `24` | Hours between scheduled checks of a published site. |
| `TICK_S` | `60` | How often, in seconds, the monitor loop looks for sites that are due. |
| `LEASE_S` | `900` | A check holds the site's lease for this many seconds at most. An older lease (left by a crash) is treated as stale. |
| `FULL_CRAWL_DAYS` | `7` | When the fingerprint is unchanged, scheduled checks skip the full crawl, but never for longer than this. |
| `SUBMIT_LIMIT_PER_HOUR` | `10` | New sites per client IP per hour, through the form or `POST /api/sites`. |
| `CRAWL_NOW_PER_MINUTE` | `1` | How many times per minute Crawl now can be used on one site. |
| `ANTHROPIC_API_KEY` | unset | Enables the agent test (D7). Everything else works without it. |
| `AGENT_TEST_MODEL` | `claude-opus-5-5` | Model used by the agent test. |
| `ALLOW_PRIVATE_HOSTS` | `false` | Turns off the SSRF guard's private-address and port checks. **For the local demo and tests only.** |
| `REVIEW_BEFORE_PUBLISH` | `false` | `true` = the first version is a draft (404 at the hosted URL) until the owner clicks **Publish**. Off: live immediately. |
| `OWNER_TOKENS` | `true` | Private manage links gate publish, edit, Crawl now and the agent test. `false` = **open mode**: anyone can do them, and no manage link is shown. |

### Feature flags

There is no separate flag service. The toggles are these environment variables, read into one `Settings` object:

| Flag | Off / on | Why it's a flag |
|---|---|---|
| `REVIEW_BEFORE_PUBLISH` | live immediately (default) / draft + Publish button | A review gate is heavier than most owners want; it's available for teams that need sign-off. |
| `OWNER_TOKENS` | open mode / private manage links (default) | Ownership is our design call (D3), not part of the original brief. Open mode suits demos and trusted internal use. |
| `RENDER_ENABLED` | never start Chromium / headless fallback (default) | Chromium needs about 300 MB; it can be turned off on small hosts. |
| `RENDER_MODE_DEFAULT` | `auto` (default) / `always` | The default for sites that don't choose. Each site can also be toggled on its manage page. |
| `ANTHROPIC_API_KEY` | unset: the agent test is hidden / set: the agent test runs | The only AI call in the product, and optional by design (D7). |
| `ALLOW_PRIVATE_HOSTS` | SSRF guard on (default) / off | Local demo and tests only. |

## How it works

One Python process runs everything: the FastAPI web pages, the JSON API, the hosted-file route and the monitor loop.
State lives in a single SQLite file. ([D6](DECISIONS.md#d6-stack-python-one-service-few-moving-parts))

```mermaid
flowchart LR
  subgraph P["One process: uvicorn, 1 worker"]
    W["Web pages<br/>web.py"]
    API["JSON API /api<br/>api.py"]
    H["Hosted file route"]
    L["Monitor loop<br/>every TICK_S"]
    M["monitor.execute_run<br/>lease → crawl → generate → guard → version"]
    C["crawler + extract"]
    R["Playwright render<br/>(only empty-looking pages)"]
    G["generator<br/>sections, titles, overrides"]
    D["diff<br/>lines + pages"]
  end
  U[Browser] -->|HTML + HTMX| W
  X[API clients] -->|JSON| API
  AG[AI agents] -->|"GET /s/{domain}/llms.txt"| H
  W & API -->|"submit / Crawl now"| M
  L -->|due sites| M
  M --> C --> G --> D
  C -.->|looks empty?| R
  C -->|"safe_get: SSRF-checked, rate-limited"| S[(Target sites)]
  M & W & API & H --> DB[("SQLite (WAL)<br/>sites · runs · versions · overrides")]
```

**Lifecycle of a site**

1. **Submit.** `POST /submit` (form) or `POST /api/sites` normalises the URL and SSRF-checks it (`422` if it's bad).
   It creates one row per domain and issues a manage token; only the token's hash is stored. Resubmitting a domain
   that is already tracked opens its public page and issues no token. A run starts immediately in the background.
   ([D3](DECISIONS.md#d3-ownership-of-the-file-review-once-then-automatic-option-b),
   [D9](DECISIONS.md#d9-guardrails-for-a-public-url-fetching-service))
2. **Crawl.** robots.txt, sitemaps and the homepage's nav and footer seed a best-first crawl (4 pages at a time, up
   to `MAX_PAGES`). Pages that look like an empty JS shell are rendered in Chromium. Progress is written to the run's
   row, and the site page polls it every 1.5 s, so the live view shows real data.
   ([D4](DECISIONS.md#d4-difficult-sites-fetch-first-render-when-needed-with-a-toggle-to-always-render),
   [D8](DECISIONS.md#d8-visibility-live-crawl-progress-run-history-latest-version))
3. **Draft v1.** The generator sorts pages into utility sections, picks titles and descriptions (meta description,
   then og:description, then the first paragraph, then a template), applies the owner's saved edits, renders the
   markdown and validates it against the spec. This becomes version 1, the baseline for every later diff.
   ([D2](DECISIONS.md#d2-key-page-selection-rules-based-and-utility-first-no-llm-in-the-core-path))
4. **Publish.** v1 goes live at `/s/{domain}/llms.txt` as soon as it exists, and the site is scheduled for
   monitoring. With `REVIEW_BEFORE_PUBLISH=true` it stays a draft until the owner clicks **Publish**. The
   install card gives the owner one redirect or rewrite to add, and **Check connection** fetches
   `https://{domain}/llms.txt` to confirm it now serves our file.
   ([D1](DECISIONS.md#d1-users-and-update-model-profound-hosts-and-owns-everything-option-c))
5. **Monitor.** Every `TICK_S` the loop leases sites that are due, up to 3 at once. A lease is one atomic `UPDATE`,
   so a site is never checked twice at the same time, and the schedule survives restarts. A scheduled check
   fingerprints the site first and stops if nothing moved. **Crawl now** always crawls fully. A new crawl is compared
   page by page, so reordering alone isn't a change. If the crawl finds fewer than half the previous pages, the
   update is **held**: the live file stays and the owner can **Accept update**.
   ([D5](DECISIONS.md#d5-monitoring-scheduled-re-crawls-crawl-now-and-visible-proof-of-every-update),
   [D6](DECISIONS.md#d6-stack-python-one-service-few-moving-parts))
6. **Diff.** Each new version stores its page-level changes against the one before it. The sweep timeline, the diff
   viewer and `GET /api/sites/{domain}/diff` all call the same function.
   ([D10](DECISIONS.md#d10-change-history-structured-diffs-between-sweeps-available-in-the-api-and-the-ui))

## API

Interactive docs live at [`/docs`](http://localhost:8000/docs). Errors always have the shape
`{"error": {"code", "message"}}`. Write endpoints need the site's manage token, sent as
`Authorization: Bearer <token>`, as `?token=`, or through the cookie the manage link sets.

```bash
BASE=http://localhost:8000

# Submit: 201 returns {site, manage_url, run_id}; an already-tracked domain returns 200 with {site} and no token
curl -s -X POST $BASE/api/sites -H 'content-type: application/json' \
  -d '{"url": "https://example.com", "render_mode": "auto"}'
TOKEN=...   # the token= part of manage_url

# Status: latest version, last run, next check, held reason
curl -s $BASE/api/sites/example.com
curl -s $BASE/api/sites/example.com/runs          # sweep history; /runs/{id} adds live progress and the log

# Publish a draft (only needed with REVIEW_BEFORE_PUBLISH=true)
curl -s -X POST $BASE/api/sites/example.com/publish -H "Authorization: Bearer $TOKEN"

# Crawl now (owner): 202 {run_id}; 409 with the active run_id if one is running; 429 if pressed too often
curl -s -X POST $BASE/api/sites/example.com/crawl -H "Authorization: Bearer $TOKEN"

# Owner edits (D3): replace the overrides and regenerate; a changed file becomes a new version
curl -s -X PUT $BASE/api/sites/example.com/overrides -H "Authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' \
  -d '{"overrides": [{"url": "https://example.com/pricing", "title": "Plans and pricing", "section": "Get started"}]}'

# Render JavaScript: auto | always (owner)
curl -s -X PATCH $BASE/api/sites/example.com -H "Authorization: Bearer $TOKEN" \
  -H 'content-type: application/json' -d '{"render_mode": "always"}'

# Diff: from = previous | original | N, to = latest | N
curl -s "$BASE/api/sites/example.com/diff"
curl -s "$BASE/api/sites/example.com/diff?from=original&to=latest"

# Versions, and whether example.com/llms.txt serves our file yet
curl -s $BASE/api/sites/example.com/versions       # /versions/{n} returns content + structured items
curl -s $BASE/api/sites/example.com/connection     # {connected, url, status, reason}

# The hosted file agents fetch
curl -s $BASE/s/example.com/llms.txt
```

A held update is accepted with `POST /api/sites/{domain}/runs/{run_id}/accept`, which needs the owner's token.

## Deploy to Railway

The repo is ready to deploy as is. [`railway.json`](railway.json) selects the [`Dockerfile`](Dockerfile), which is
built on Microsoft's Playwright image so Chromium is already installed. It also sets the `/healthz` health check,
restart-on-failure and one replica.

1. **Create the service.** In Railway, choose *New Project → Deploy from GitHub repo* and pick this repo. Railway
   reads `railway.json` and builds the Dockerfile.
2. **Add a volume** to the service, mounted at **`/data`**. The image sets `DB_PATH=/data/app.db`, so the SQLite
   database lives on the volume and survives redeploys.
3. **Give it a public URL.** Go to *Settings → Networking → Generate Domain*.
4. **Set variables.**
   - `APP_URL` = that public URL, e.g. `https://your-app.up.railway.app`. Hosted URLs, manage links and the
     connection check are built from it.
   - `ANTHROPIC_API_KEY`: optional, enables the agent test.
   - Leave `ALLOW_PRIVATE_HOSTS` unset. Railway provides `PORT` itself.
5. **Keep exactly one replica**, with one uvicorn worker (the Dockerfile's `CMD` does this). The scheduler runs
   inside the web process and SQLite lives on that one volume. A second replica would run a second scheduler
   against a database it can't share, and the in-memory rate limits would split. Scaling out means Postgres plus a
   separate worker (see below).
6. **Deploy.** Railway waits for `GET /healthz` to return 200 before routing traffic. To check it works, open the
   URL, go to *Demo site → Generate llms.txt for this site*, submit, and once it finishes **Check connection** should
   show ✓.

**Same thing from the CLI**, which is how the live app was deployed. With Git Bash on Windows, prefix
`MSYS_NO_PATHCONV=1`, or `/data` gets rewritten into a Windows path.

```bash
railway init -n llms-txt-generator
railway add -s web && railway service link web
railway volume add -m /data
railway domain                                   # prints the public URL
railway variables --set "APP_URL=https://<domain>" --set "DB_PATH=/data/app.db"
railway up --detach                              # uploads the working tree and builds the Dockerfile
```

`railway up` deploys whatever is checked out, so run it from a clean `main`. If you want every merge to deploy
automatically, connect the repo in the Railway dashboard. That gives Railway's GitHub app access to the private
repo.

If memory is tight, set `RENDER_ENABLED=false`. Chromium is the only large consumer, and it starts only the first
time a page needs rendering.

## Project layout

```
app/
  main.py        App factory and lifespan: opens the DB, recovers interrupted runs, starts/stops the monitor loop
  config.py      Settings dataclass read from environment variables
  context.py     Ctx: the settings, DB connection, HTTP client and renderer passed to every service function
  db.py          SQLite in WAL mode, the schema, and three tiny query helpers (plain SQL, no ORM)
  safety.py      URL normalisation, the SSRF check, and safe_get (redirects followed by hand, each hop re-checked)
  crawler.py     robots.txt, sitemaps, best-first ranking, politeness pacing, and the change fingerprint
  extract.py     Pure HTML → PageInfo: title, descriptions, and links grouped by nav, footer or body
  render.py      Headless-Chromium fallback for pages that look empty, with SSRF checks on browser requests
  generator.py   Pages → sections → llms.txt markdown, owner overrides applied; plus the spec validator
  diff.py        Line-level hunks (difflib) and page-level changes between two versions
  monitor.py     One check (lease → crawl → generate → guard → version), the scheduler loop, stale-run recovery
  sites.py       Site operations shared by the API and pages: create, publish, edits, diff, accept, connection check
  api.py         JSON API under /api: one error shape, token auth, rate limits
  web.py         HTML pages and HTMX partials; delegates to the same functions as api.py
  demo.py        The fictional Acme Cloud site with three revisions, used for demos and as a test fixture
  models.py      Dataclasses passed between the crawler, generator, diff and storage
  templates/     Jinja2 pages and partials
  static/        One CSS file, app.js (tabs, copy, download) and editor.js (the owner's drag-and-drop editor)
scripts/         generate.py (crawl from the CLI), capture.py (PR screenshots and GIFs), smoke.py (end-to-end check)
compose.yaml     One-command local run: the production Dockerfile plus a volume for SQLite
tests/           pytest suite; fake sites via httpx.MockTransport and saved HTML fixtures
docs/            Design spec, plan, PR evidence images and the presentation deck
```

## Decisions, tradeoffs, and what production would need

The reasoning behind every call is in [`DECISIONS.md`](DECISIONS.md): who the user is and why we host the file
(D1), rules instead of an LLM for curation (D2), review once and then automatic updates (D3), rendering only when
needed (D4), the monitoring design and safety guard (D5), one process with SQLite (D6), the agent test (D7), and
the guardrails (D9). Contributor rules are in [`AGENTS.md`](AGENTS.md).

**What production would need** (deliberately out of scope for a take-home):

- **Ownership verification.** Anyone can submit any site today. Production would verify ownership with a DNS TXT
  record or a meta tag before hosting, and replace manage links with real accounts.
- **Postgres and a worker queue.** This would move crawls out of the web process and allow more than one replica.
  The lease-based scheduler maps directly onto `SELECT … FOR UPDATE SKIP LOCKED`.
- **DNS-rebinding-safe fetching.** `safe_get` checks the resolved IPs and then lets httpx resolve again. Pinning
  the connection to the IP that was checked would close that gap.
- **Per-tenant limits.** Rate limits are in memory and keyed by IP or site. Production needs them per account,
  shared across instances, with crawl budgets.
- **Observability.** Structured logs, metrics (crawl duration, failure and held rates, render share) and alerts on
  failed or held runs.
