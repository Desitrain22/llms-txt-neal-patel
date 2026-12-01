# llms.txt Generator — Design Brief & Decision Log

A running record of what we decided, why, and what we gave up. It becomes the
talk track for the onsite presentation ("walk us through your decisions and
tradeoffs"). The setup and deploy guide will live in `README.md`.

---

## 1. The problem in one paragraph

Build a **deployed web app**: a user enters a URL and gets back an
**llms.txt file that follows the llmstxt.org spec**. Under the hood it needs
(a) a **crawler** that finds key pages and pulls titles, descriptions and
URLs, (b) a **generator** that produces spec-conformant output, and (c) a
**monitoring system** that notices when the site changes and **updates the
file**. It should work on as many kinds of real websites as possible, be
easy to set up from the README, and be small enough to explain line by line.

## 2. What the prompt leaves open (the forward-deployed lens)

The prompt is deliberately vague. A senior FDE's job is to name the
ambiguity, pick a position, and say why. These are the places where the
choice changes what gets built:

| # | Ambiguity | Why it matters |
|---|-----------|----------------|
| A1 | **Who is the user?** The site owner, a marketer or agency (Profound's customer), or anyone curious | This decides whether "updates" means editing the site, hosting the file for them, or notifying them |
| A2 | **What does "updates the llms.txt" mean** when we don't control the site? | We can't write to someone else's server. Options: a hosted canonical URL, a diff plus notification, a webhook, or a PR to their repo |
| A3 | **What counts as a "key page"?** | llms.txt is a *curated* index, not a sitemap dump. Curation is the core quality question |
| A4 | **Use an LLM or not?** For summaries, section grouping, page ranking | Output quality vs. cost, latency, determinism, and an API key dependency |
| A5 | **Breadth of real websites** | SPAs that need JS rendering, bot walls, 100k-page sites, no sitemap, non-English sites |
| A6 | **Monitoring mechanics** | Cadence, change signal (sitemap lastmod, ETag, content hash, semantic diff), what counts as a *meaningful* change |
| A7 | **Public URL-input service risks** | SSRF, crawl abuse, robots.txt politeness, rate limits, cost runaway |
| A8 | **Long-running work on a web host** | Crawls outlast serverless request timeouts, so we need jobs, progress reporting and persistence |
| A9 | **Scope vs. time** | What to cut so the result is polished and explainable |

## 3. Decisions

_Format: decision → why → what we traded off._

### D1. Users and update model: Profound hosts and owns everything (option C)
- **Decision:** The user is a **marketer or agency managing several sites**,
  which is Profound's customer. We crawl, generate, **host**, monitor and
  regenerate. The customer does nothing ongoing. Each site gets a stable
  hosted URL, e.g. `/s/{domain}/llms.txt`, that we keep current. The product
  centres on a **dashboard of tracked sites** showing status, last change and
  version history.
- **Why:** The prompt asks us to *keep the file updated*, and we can't write
  to someone else's server. Hosting the canonical copy is the only way to
  update it for real rather than just telling someone it's stale. It also
  matches Profound's role as infrastructure for AI visibility: take the work
  off the brand entirely.
- **Tradeoffs:**
  - LLMs look for `example.com/llms.txt`, so the owner still has to make
    **one** change: a redirect, a rewrite, or a proxy to our URL. We keep that
    to a single copy-paste step with snippets for each platform (Vercel,
    Netlify, Cloudflare, nginx) and a "connected?" check. A zero-touch version
    would need DNS or CDN integration, which is out of scope.
  - Persistence, a scheduler, versioning and a multi-site UI make this the
    most infrastructure-heavy of the three options.
- **No login (confirmed).** Anyone can drop a link and get an llms.txt hosted
  at a stable URL. We assume the person owns the site they submit. Proving
  ownership (a DNS TXT record or a meta-tag check, as Google Search Console
  does) and multi-tenancy are listed as production gaps.

### D2. Key-page selection: rules-based and utility-first, no LLM in the core path
- **Decision:** Pages are found, ranked and sectioned by **deterministic
  rules**. The organising principle is **agent utility**: the file should tell
  an agent *what it can do on this site and where to go to do it* (sign up,
  see pricing, read the docs, call the API, contact sales). It is not a list
  of every page. Site identity (name, summary, base URL) sits at the top.
- **Why:** The spec's stated purpose is a *curated* overview with routes an
  agent can follow, small enough to fit in a context window. Unlike a
  sitemap, it should point an agent to the right place. Rules are
  predictable, free, fast and fully explainable in a code walkthrough.
- **Tradeoffs:** Descriptions are only as good as the site's own metadata.
  A page with no meta description gets a templated or extracted one. Unusual
  sites may be sectioned imperfectly. An LLM polish pass is a possible
  later enhancement, but it is not part of the core path.
- **Draft rule set (to refine):**
  - *Importance signals:* appears in the header nav (strong), the footer
    (medium) or the sitemap; shallow URL depth; number of internal links
    pointing at it; and whether the link text or URL matches an action
    ("pricing", "signup", "docs", "api", "contact").
  - *Utility sections (H2):* Get started / Actions · Product · Docs & API ·
    Resources · Company · **Optional** (legal, archives, socials, long-tail
    blog).
  - *Descriptions:* `meta description` → `og:description` → first heading
    and paragraph → a templated phrase based on the page's role.
  - *Site detail block:* base URL, sitemap location, and areas marked off
    limits in robots.txt (our reading of "the basics you'd find in
    robots.txt").

### D3. Ownership of the file: review once, then automatic (option B)
- **Decision:** On submit we crawl and show a **proposed** llms.txt. The
  owner can rename, remove, reorder or re-section items and edit
  descriptions, then **publish** it to the hosted URL. From then on,
  monitoring regenerates and republishes automatically, **keeping their
  edits**. Every version is stored with a changelog. With no login, editing
  is gated by a **private manage link** (an unguessable token) issued when
  the site is submitted. The public hosted URL is read-only.
- **Why:** The owner gets one moment of control where it matters most: the
  first impression and fixing anything the rules got wrong. After that,
  Profound does the ongoing work, which is the point of D1. Requiring
  approval for every change would let files go stale, which defeats
  "automated updates."
- **Tradeoffs:**
  - Edits are stored as **overrides keyed by normalised page URL**, layered
    on top of each fresh crawl. That is more complex than overwriting the
    whole file, but it is the only way edits survive regeneration.
  - Anyone holding the manage link can edit. That is acceptable for a
    take-home. Real auth is a listed production gap.
  - If a page the owner edited disappears from a crawl, its override is
    **kept but ignored** (a crawl cut short by a cap shouldn't wipe edits)
    and listed as "page not found in last crawl." If a page is new, it is
    placed automatically and flagged "new" in the manage view.
- **Scope note and feature flag.** The original brief says nothing about
  ownership, accounts or editing. The manage link is *our* mechanism, the
  answer to "no login" (D1) combined with "review once" (D3). Because it
  goes beyond the brief, it can be switched off: `OWNER_TOKENS=false` gives
  **open mode**, where anyone can publish, edit and Crawl now, and no link
  is issued. The default stays on, because on a public deployment open mode
  lets anyone rewrite anyone's file. Every ownership check goes through one
  function, `sites.is_owner`, so the flag is a single branch.

- **Revised (Dec 1): publishing is automatic by default.** In use, the review
  step felt clunky and heavy. A new site is now published as soon as its first
  version exists, so people can use the hosted file and start new runs right
  away. The draft-and-Publish flow is still there behind
  `REVIEW_BEFORE_PUBLISH=true`, for teams that need sign-off. Editing through
  the manage link is unchanged. Production runs with review off and in open
  mode (`OWNER_TOKENS=false`), so anyone can start a new crawl (rate limits
  still apply).

### D4. Difficult sites: fetch first, render when needed, with a toggle to always render
- **Decision:** Default mode is **Auto**. Each page is fetched as plain HTML.
  If the result looks like an empty JS shell (very little visible text, few
  or no links, a bare app root `<div>`), we re-fetch it in a headless browser
  (Playwright/Chromium). A **"Render JavaScript: Auto / Always"** toggle
  (option C) forces browser rendering for every page. The toggle is set per
  site in the UI, and a `RENDER_MODE` environment variable sets the default.
- **Why:** breadth across real websites is the core functional goal. Most marketing
  and docs sites render on the server, so plain fetch is fast and enough.
  The fallback covers JS-only apps without making every crawl slower. The
  toggle is an escape hatch for sites the "looks empty" check misses, such
  as partly hydrated pages that pass the check but hide nav links.
- **Tradeoffs:**
  - Running Chromium rules out pure serverless hosting such as Vercel
    functions. We need a container host, which the background jobs for
    monitoring need anyway.
  - The "looks empty" check is a guess and can misfire in either direction.
    The toggle and the manage-view preview are how an owner corrects that.
  - Browser rendering costs roughly 5–10× the time and memory, so crawls in
    Always mode get a tighter page cap.
- **Rejected:** a paid scraping API such as Firecrawl as the fallback. It
  would put an outside dependency, with its own cost, at the heart of the
  product.

### D5. Monitoring: scheduled re-crawls, "Crawl now", and visible proof of every update
- **Two triggers:** a **scheduled re-crawl** (daily, configurable) and a
  **"Crawl now"** button that updates the file live while the user watches
  (D8's live progress view).
- **Scheduled runs check cheaply first.** We hash the signals that cost
  little to fetch: robots.txt, the sitemap's URL set and lastmod dates, the
  homepage's nav and footer links, and ETag or Last-Modified headers on key
  pages. If nothing changed, the run is recorded as "checked, no change"
  with its timestamp, and stops there.
- **"Crawl now" always does a full live crawl** and skips the fingerprint
  shortcut, so the user sees genuinely fresh results on demand.
- **No stale data.** Every fetch sends `Cache-Control: no-cache` so we don't
  get a CDN's cached copy. Each crawl stores, for every page, the time it
  was fetched, its HTTP status and a hash of its content.
- **Each new version builds on the previous one.** We start from the last
  published version plus the owner's edits (D3), then apply what the new
  crawl found: pages added, pages removed, and titles, descriptions or
  sections that changed. Formatting and ordering noise is ignored. If there
  is a real difference, we publish a new version.
- **Every update shows what changed versus the previous crawl:** a
  line-by-line **diff of the llms.txt** (added, removed and changed lines
  highlighted) and a plain-English changelog ("+2 pages: /pricing/teams,
  /docs/webhooks · 1 description updated · 1 page removed"). Each version
  shows the time it was crawled and how many pages were fetched live. This
  proves the app re-crawled the site rather than serving a cached copy, and
  makes it easy to demo.
- **Safety guard:** never replace a good file with a broken one. If a crawl
  fails, or the number of items drops sharply (for example by more than 50%,
  which usually means a bot wall or an outage rather than a redesign), keep
  the last good version live and flag the site for review. The owner can
  **Accept update** after reviewing the held diff, or a later crawl that
  passes the guard releases it. The guard is never skipped, not even by
  Crawl now, because overwriting a good file is the one failure we refuse.

### D6. Stack: Python, one service, few moving parts
- **Decided:** Python. The goal is **robust but concise**, with every
  function explainable in the walkthrough.
- **Proposed specifics:**
  - **Web:** FastAPI, with server-rendered Jinja2 templates and HTMX for
    interactivity and polling crawl progress. SortableJS from a CDN handles
    drag-to-reorder. There is no JS build step.
  - **Crawl:** `httpx` (async) and BeautifulSoup for parsing, with Playwright
    (Python) as the render fallback (D4). Python's built-in
    `urllib.robotparser` handles robots.txt.
  - **Storage:** SQLite in WAL mode on a persistent volume, behind one small
    data module. It holds sites, versions, overrides and fingerprints.
  - **Jobs:** **in-process, scheduled by the database.** There is no scheduler
    library and no queue. Each site row stores `next_check_at`. A
    background loop started with the app (FastAPI `lifespan`) wakes every
    few minutes, selects the sites that are due, and runs them as asyncio
    tasks under a concurrency limit. Each site is "leased" while it runs (a
    `checking_since` timestamp) so it is never checked twice at once. A
    stale lease, left by a crash mid-check, expires and the site is picked up
    again. Because the schedule lives in the database, a restart or redeploy
    loses nothing: overdue sites simply run on the next tick. A user's "Check
    now" and new submissions use the same code path; they just set
    `next_check_at = now`.
  - **Deploy:** one container on **Railway**, built from Microsoft's
    Playwright Python base image, with a volume for SQLite. Python 3.12 is
    pinned because library wheels lag behind newer Python versions.
  - **Local run:** `docker compose up --build` (`compose.yaml`). It builds
    the **same Dockerfile** as production and keeps SQLite in a named
    volume, so a reviewer needs only Docker, with no Python, Chromium or
    database setup. It differs from production in one setting:
    `ALLOW_PRIVATE_HOSTS=true`, so the app can crawl its own demo site on
    localhost. That relaxes the SSRF guard (D9), so the port is published
    on `127.0.0.1` only. CI runs the stack on every PR and drives the demo
    through submit, crawl and publish with `scripts/smoke.py`, so the
    one-liner can't silently rot. **Rejected:** a separate dev image or a
    database container. SQLite is a file, and a second image would drift
    from what Railway runs.
- **Why:** one process, one language and one database file. Little
  infrastructure to explain, and nothing extra to deploy.
- **Hosting: Railway (confirmed).** We rejected GitHub Pages plus Actions.
  Pages serves only fixed files: it can't crawl on submit, store edits, or
  keep a database. Actions takes 30–120 seconds to start a job, can't be
  triggered safely from a browser, and its terms discourage using it as an
  app backend. We also rejected Render's free tier: it sleeps when idle,
  so a reviewer's first click would hit a cold start of about a minute,
  512 MB is tight for Chromium, and it has no free persistent disk. Railway
  costs about $5 a month, stays awake, and has a volume.
- **Rejected for scheduling:** Railway's built-in cron services. A cron job
  runs as a separate service, and a Railway volume (our SQLite file) can't be
  shared between services, so this would force Postgres. APScheduler was
  also rejected, because a loop over the database does the same job in about
  20 lines and survives restarts without extra configuration.
- **Tradeoffs:** a single instance doesn't scale out. The scheduler and
  crawls share a process with the web server, and SQLite allows one writer
  at a time. All of this is fine at take-home scale. The production path is
  Postgres plus a separate worker on a real queue, listed as a gap.

### D7. Beyond the baseline: the agent test
- **Decision:** For any published llms.txt we can run an **agent test**,
  which is the spec's own advice ("test by giving an agent *only* the
  llms.txt") turned into a feature. An AI model gets **only the file** and a
  fixed set of utility questions: *How do I sign up? Where's pricing? Is
  there an API or docs? How do I contact support or sales? How do I log
  in? What does this company do?* For each question it must answer with a
  URL from the file, or say "not found."
- **Scoring is deterministic.** The AI only does the routing. Our code then
  checks that the URL it returned (1) actually appears in the file and
  (2) resolves to HTTP 200. The result is a score such as "5/6 routable,"
  plus **specific fixes** for each miss ("No pricing route found. Add your
  pricing page to *Get started*").
- **Where it runs:** a button in the manage view, and automatically after
  each publish. Results are stored per version, so the score can be
  tracked over time.
- **Why:** it shows the file working for its *real* audience, an AI agent,
  instead of judging by eye. It is also Profound's business in miniature:
  measuring how well AI can find and use a brand.
- **Tradeoffs:**
  - This is the **only AI call in the product**, and it sits *beside* the
    core path, not in it. Without an API key the feature is hidden and
    everything else works.
  - Cost is one small-model call per test, a fraction of a cent.
  - The fixed question set suits SaaS and product sites well and content
    sites less well. Custom questions are a possible later addition.
- **Possible extra if time allows:** run the same test on the site's
  *existing* llms.txt, if it has one, and show "theirs vs ours."

### D8. Visibility: live crawl progress, run history, latest version
- **Dashboard:** every tracked site with a status pill (*queued · crawling
  · rendering · idle · failed · held for review*), its last check, last
  change, current version number and next scheduled check.
- **Live crawl view:** while a crawl runs, the page shows pages discovered,
  fetched and rendered, the URL currently being fetched, and a short log,
  refreshed every ~2 seconds by HTMX. Progress is written to the current
  run's row in the database, so it is real data and not an animation.
- **Run history per site:** each check is stored as a `crawl_runs` row:
  the trigger (submit, scheduled or manual), start time, duration, pages
  crawled, and the outcome (*no change · published vN · failed · held*),
  with the error if any. Combined with D5, this is how an operator
  answers "why did / didn't this update?"
- **Latest version, front and centre:** the site page leads with the
  current published llms.txt, shown both rendered and raw, with copy and
  download buttons, the hosted URL, and the latest agent-test score. Below
  that is the version history with a diff between any two versions.
- **Why:** monitoring that can't be seen can't be trusted. For an
  infrastructure product, being able to say "here's exactly what we did and
  when" is part of the product, and it is also what an FDE needs when a
  customer asks "why does my file say X?"
- **Tradeoff:** with no login, the dashboard is visible to anyone. That is
  acceptable because published llms.txt files are public by nature. Editing
  still requires the manage link (D3).

### D9. Guardrails for a public URL-fetching service
- **SSRF:** accept only `http`/`https`, resolve DNS first, and refuse private,
  loopback, link-local and cloud-metadata IP addresses, including on every
  redirect hop.
- **Politeness:** respect the site's robots.txt for our user agent. Send an
  identifiable `User-Agent`. Make at most ~2 requests per second per domain.
- **Bounds:** cap pages per crawl (about 150, fewer in Always-render mode),
  set per-request timeouts, cap response size, and cap the whole crawl's
  duration.
- **Abuse:** limit submissions per IP. One record per domain: resubmitting
  a domain that is already tracked opens the existing public page. Only the
  original submitter holds the manage link.

### D10. Change history: structured diffs between sweeps, available in the API and the UI
- **Decision:** Every sweep (scheduled or "Crawl now") is a row in the
  audit history, including sweeps that found **no change**. Any two
  versions can be compared. The **API returns the actual deltas**, and the
  UI renders them as a GitHub-style diff with green and red lines.
- **One diff function, two levels**, so the API and the UI never disagree:
  - *Line level* (Python's built-in `difflib`): unified hunks of
    `{op: "+"|"-"|" ", text, old_line, new_line}`, with long unchanged
    stretches collapsed. This drives the green and red lines.
  - *Page level* (keyed by normalised URL): `added`, `removed` and `changed`
    entries, each with `section`, `url`, and the title and description
    `before` and `after`. This drives the summary chips ("+2 pages · 1
    description updated") and the plain-English changelog.
- **API sketch** (JSON, documented automatically by FastAPI's OpenAPI page
  at `/docs`):
  - `POST /api/sites` submits a URL and returns the site, its manage token
    and the run id.
  - `POST /api/sites/{domain}/crawl` is "Crawl now." If a crawl is already
    running, it returns the run in progress (`409` with its `run_id`) rather
    than starting a second one.
  - `GET  /api/sites/{domain}` returns status, the current version and the
    next check.
  - `GET  /api/sites/{domain}/runs` returns the sweep history (trigger,
    timing, pages fetched, outcome).
  - `GET  /api/sites/{domain}/versions` and `…/versions/{n}` return
    versions and their content.
  - `GET  /api/sites/{domain}/diff?from=3&to=4` returns both diff levels.
    `to` defaults to the latest version and `from` to the one before it.
  - `GET  /s/{domain}/llms.txt` serves the published file as `text/plain`.
- **Robustness:** Pydantic models validate every request and response. One
  error shape is used everywhere: `{error: {code, message}}`. Status codes
  are correct (`404` unknown site, `409` crawl already running, `422` bad
  URL, `429` rate limited). Write endpoints require the manage token (D3).
- **v1 is the baseline.** The first crawl creates v1, and the original file
  stays the reference point for everything after it. Every later version
  can be viewed **against the original (v1 → vN)**, which shows how the file
  has drifted since we first generated it, and **against the previous
  version (vN-1 → vN)**, which shows what that particular sweep changed. The
  API accepts `?from=1` or `?from=previous`. The site page leads with the
  cumulative "since v1" diff.
- **Audit UI:** each site has a timeline of sweeps. Each entry shows that
  sweep's change counts, and clicking it opens the diff with a toggle
  between **[vs previous | vs original v1]**. Summary chips sit on top,
  then the unified diff with line numbers and green and red highlighting,
  with unchanged context collapsed. A version picker allows comparing any
  two versions.
  The HTML pages and the JSON API call the same functions.
- **Why:** an auditor or customer asking "what changed, and when?" gets a
  precise answer. It also makes the monitoring visible, which proves the
  app re-crawls the site rather than serving a cached copy (D5).
- **Interpretation recorded:** "building off the existing llms.txt" means
  each version builds on *our previous version* (D5). Starting from the
  site's own pre-existing llms.txt was discussed and is **not** in scope.
  It is a possible extension.

### D11. Engineering process
- The repo is **public**: `Desitrain22/llms-txt-neal-patel`, with Profound's
  reviewers added as collaborators. The original assignment document is
  never committed or quoted; requirements are paraphrased here.
- Every change goes through a **PR with before/after screenshots (or a
  GIF)** and a **Mermaid code-flow diagram**. PRs are merged with a
  **merge commit, never squashed**, so the commit history tells the story.
  The full rules are in `AGENTS.md`.
- **Why:** reviewers will read the history. A clean trail of PRs, each with
  visual evidence and a diagram, demonstrates the "clear communication"
  Profound says it values, and it doubles as presentation material.

### D12. Presentation deck, built up as we go
- **Decision:** a 5–10 minute slide deck for the onsite, **updated with each
  step of the work** (the design phase, then each merged PR). It uses
  Profound's published brand: black and white as the core palette,
  Profound Blue `#376CFF` as the single accent, and the wordmark only in
  black or white with clear space equal to its height. It is credited as
  "Presented by Neal Patel", not as a Profound document.
- **Format:** a `.pptx` generated from a script in `docs/deck/`
  (`pptxgenjs`), so the slides are reproducible and changes to them show up
  in PRs. It is exported to PDF for the submission. The brand page names no
  typeface, so we use **Arial**: it ships with Office and renders the same
  everywhere, so the deck can't reflow on the presenting laptop.
- **Arc (draft):** the problem → the ambiguities we named → who it's for
  (D1) → how it works (architecture diagram) → key tradeoffs (D2, D4, D6) →
  live demo moments (crawl now, the v1 → vN diff, the agent test) → what
  production would need → Q&A.
- **Revision (Dec 1): a second, engineering deck.** The talk now leads with an
  engineering walkthrough (timeline, process, stack, data model, live view,
  decisions, open issues) built directly in Google Slides from the author's
  outline, in the same brand. Its screenshots and rendered code blocks live in
  `docs/pr-assets/docs-eng-deck/` and are embedded by commit-SHA URL. The
  generated `.pptx` above remains the product pitch.

## 4. Spec notes (from llmstxt.org v2.1 and the llmstxthub guide)

- **Order:** H1 site name (**the only required part**) → `> blockquote`
  summary → an optional `Base URL:` line → free-form detail (paragraphs,
  lists, H3+; H1 and H2 are reserved) → H2 sections, each a list of
  `- [name](url): notes`.
- **Location:** `/llms.txt` at the root *or* at a subpath (`/docs/llms.txt`
  covers `/docs/`). The most specific file wins.
- **Purpose:** mainly for answering questions on demand, not for training.
  It complements robots.txt (what access is allowed) and sitemap.xml (every
  page) by being curated and fitting in a context window.
- **Companions:** a `.md` version of each page (`page.html.md`), discovered
  through `Link: rel="alternate" type="text/markdown"`, and
  `rel="describedby"` pointing at the llms.txt. The spec doesn't define
  `llms-full.txt`; the guide describes it as "all docs in one file."
- **"Optional" section:** the community guide uses it for lower-priority
  links. The current spec page doesn't formally define it. We use it anyway
  because it's the convention in practice.
- **Style:** concise, clear, a brief description for each link, no
  unexplained jargon. Test the file by giving an agent *only* the llms.txt.

## 5. Open questions

1. ~~Who is the primary user, and what do updates give them~~ → D1
2. ~~Key-page selection and the role of an LLM~~ → D2
   - ~~Who has final say over the file~~ → D3
3. ~~How much JS rendering and difficult-site coverage to support~~ → D4
4. ~~Monitoring design~~ → D5
5. ~~Stack and hosting, given long-running crawls~~ → D6 (specifics proposed)
6. ~~Guardrails for a public tool~~ → D9
7. ~~The "beyond baseline" feature we bet on~~ → D7 (agent test), plus D8 (visibility)
8. ~~Repo name~~ → `Desitrain22/llms-txt-neal-patel`, private (D11)

## 6. How it works

_(filled in as the design settles)_
