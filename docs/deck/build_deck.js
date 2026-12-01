// Builds llms-txt-deck.pptx. Every PR that changes the product updates the SLIDES below (AGENTS.md).
// Palette from tryprofound.com/brand: black, white, Profound Blue. Arial everywhere (renders identically on any laptop).
const pptxgen = require("pptxgenjs");

const INK = "000000", PAPER = "FFFFFF", BLUE = "376CFF", MUTED = "5B5F66", SOFT = "F3F4F6", LINE = "E6E7EA";
const GREEN = "0F7B3E", AMBER = "9A6700";
const FONT = "Arial";
const W = 13.333, H = 7.5, M = 0.6;

const pres = new pptxgen();
pres.layout = "LAYOUT_WIDE";
pres.title = "llms.txt Generator";
pres.author = "Neal Patel";
pres.theme = { headFontFace: FONT, bodyFontFace: FONT };

pres.defineSlideMaster({
  title: "DARK",
  background: { color: INK },
  objects: [{ text: { text: "llms.txt Generator  ·  Neal Patel", options: { x: M, y: H - 0.55, w: 6, h: 0.3, fontFace: FONT, fontSize: 10, color: "9AA0A6", margin: 0 } } }],
});
pres.defineSlideMaster({
  title: "CONTENT",
  background: { color: PAPER },
  objects: [
    { placeholder: { options: { name: "title", type: "title", x: M, y: 0.45, w: W - 2 * M, h: 0.8, fontFace: FONT, fontSize: 32, bold: true, color: INK, margin: 0, valign: "top" }, text: "" } },
    { text: { text: "llms.txt Generator  ·  Neal Patel", options: { x: M, y: H - 0.5, w: 6, h: 0.3, fontFace: FONT, fontSize: 10, color: "9AA0A6", margin: 0 } } },
  ],
  slideNumber: { x: W - M - 0.5, y: H - 0.5, w: 0.5, h: 0.3, fontFace: FONT, fontSize: 10, color: "9AA0A6", align: "right" },
});

// ---------- helpers ----------
function txt(slide, text, o) {
  slide.addText(text, Object.assign({ fontFace: FONT, color: INK, margin: 0, isTextBox: true, valign: "top" }, o));
}
function card(slide, x, y, w, h, fill = SOFT) {
  slide.addShape(pres.shapes.ROUNDED_RECTANGLE, { x, y, w, h, fill: { color: fill }, line: { color: fill }, rectRadius: 0.12 });
}
function badge(slide, n, x, y, color = BLUE) {
  slide.addShape(pres.shapes.OVAL, { x, y, w: 0.46, h: 0.46, fill: { color }, line: { color } });
  txt(slide, String(n), { x, y: y + 0.08, w: 0.46, h: 0.3, fontSize: 14, bold: true, color: PAPER, align: "center" });
}
function content(title, notes) {
  const s = pres.addSlide({ masterName: "CONTENT" });
  s.addText(title, { placeholder: "title" });
  if (notes) s.addNotes(notes);
  return s;
}

// ---------- slides ----------
function titleSlide() {
  const s = pres.addSlide({ masterName: "DARK" });
  txt(s, "Take-home for Profound", { x: M, y: 1.7, w: 8, h: 0.4, fontSize: 16, color: BLUE, bold: true });
  txt(s, "llms.txt Generator", { x: M, y: 2.2, w: 11, h: 1.1, fontSize: 54, bold: true, color: PAPER });
  txt(s, "Drop in a URL. Get a curated, hosted llms.txt that keeps itself current.", { x: M, y: 3.45, w: 10, h: 0.6, fontSize: 22, color: "C9CCD1" });
  txt(s, "Presented by Neal Patel", { x: M, y: 5.2, w: 6, h: 0.4, fontSize: 16, color: PAPER });
  txt(s, "Live: web-production-a315d0da.up.railway.app", { x: M, y: 5.65, w: 8, h: 0.35, fontSize: 13, color: BLUE });
  s.addNotes("Open with the one-line pitch. This talk covers the ambiguities in the prompt, the positions I took, the architecture, a live demo, and what production would need.");
}

function problemSlide() {
  const s = content("Agents read sites built for humans", "llms.txt is a curated map for AI agents: a short markdown file of the routes that matter. The hard parts are curation (what matters?) and freshness (sites change). Both are ongoing work nobody wants to own, which is the opening for Profound.");
  const cols = [
    ["Noisy", "Pages are built for people: nav chrome, scripts, cookie banners. Every wasted token costs an agent time and money."],
    ["Uncurated", "sitemap.xml lists everything. An agent needs the few routes that answer: sign up? pricing? docs? support?"],
    ["Stale", "A hand-written llms.txt is right the day it ships. Then the site changes and nobody updates it."],
  ];
  cols.forEach(([h, b], i) => {
    const x = M + i * 4.1;
    card(s, x, 1.6, 3.85, 3.6);
    txt(s, h, { x: x + 0.3, y: 1.9, w: 3.3, h: 0.5, fontSize: 22, bold: true, color: i === 2 ? BLUE : INK });
    txt(s, b, { x: x + 0.3, y: 2.55, w: 3.3, h: 2.4, fontSize: 15, color: MUTED });
  });
  txt(s, "Goal: take curation and freshness off the brand's plate entirely.", { x: M, y: 5.65, w: 12, h: 0.5, fontSize: 18, bold: true });
}

function ambiguitySlide() {
  const s = content("The prompt is open on purpose: the positions I took", "A forward-deployed engineer names the ambiguity, picks a position, and says why. These six had the biggest effect on what got built. Each is a numbered decision in DECISIONS.md.");
  const rows = [
    ["Who is the user?", "A marketer or agency managing several sites: Profound's customer (D1)"],
    ["What does \"update\" mean when we don't own the site?", "We host the canonical file and keep it current; the owner adds one redirect (D1)"],
    ["What counts as a \"key page\"?", "Agent utility: what can I do here and where? Deterministic, explainable rules (D2)"],
    ["Who has the final say?", "The owner reviews once; after that, updates are automatic and keep their edits (D3)"],
    ["\"A large variety of websites\"", "Plain fetch first, headless browser only when a page looks empty, with an Always toggle (D4)"],
    ["How do you prove it updates?", "Every sweep is diffed against the previous version and the original v1 (D5, D10)"],
  ];
  const y0 = 1.55, rh = 0.78;
  rows.forEach(([q, a], i) => {
    const y = y0 + i * rh;
    if (i % 2 === 0) card(s, M, y - 0.06, W - 2 * M, rh - 0.06);
    txt(s, q, { x: M + 0.25, y: y + 0.12, w: 4.6, h: 0.5, fontSize: 15, bold: true });
    txt(s, a, { x: M + 5.0, y: y + 0.12, w: 7.0, h: 0.5, fontSize: 15, color: MUTED });
  });
}

function userSlide() {
  const s = content("Profound hosts and owns the whole job", "D1 and D3. The owner's only ongoing task is zero: one redirect at install, one optional review. Everything after is ours: crawl, generate, host, monitor, regenerate.");
  const steps = [
    ["Drop a URL", "We crawl live and propose a sectioned llms.txt in under a minute."],
    ["Review once", "Rename, reorder, hide, re-section. Publish to a stable hosted URL."],
    ["Install once", "One redirect from yoursite.com/llms.txt to the hosted copy."],
    ["Forget about it", "Daily checks, re-crawl on change, edits preserved, every update diffed."],
  ];
  steps.forEach(([h, b], i) => {
    const x = M + i * 3.07;
    card(s, x, 1.8, 2.85, 3.3, i === 3 ? "EEF3FF" : SOFT);
    badge(s, i + 1, x + 0.3, 2.1, i === 3 ? BLUE : INK);
    txt(s, h, { x: x + 0.3, y: 2.8, w: 2.3, h: 0.5, fontSize: 19, bold: true });
    txt(s, b, { x: x + 0.3, y: 3.35, w: 2.35, h: 1.6, fontSize: 14, color: MUTED });
  });
  txt(s, "No login for the take-home: a private manage link gates edits; the hosted file is public by nature.", { x: M, y: 5.6, w: 12, h: 0.5, fontSize: 14, color: MUTED });
}

function designSlide() {
  const s = content("Design at a glance", "Four choices that shape everything else. Rules over an LLM for generation (explainable, free, deterministic); the LLM is used only to test the output.");
  const cards = [
    ["Utility-first rules", "Rank pages by nav/footer placement, sitemap, depth, inlinks and action words. Section by what an agent can do: Get started, Docs & API, Product…"],
    ["Review once, then automatic", "Owner edits are stored as overrides keyed by URL and re-applied to every fresh crawl."],
    ["Render only when needed", "Fetch HTML first; fall back to headless Chromium when a page is an empty JS shell."],
    ["Never overwrite good with broken", "A failed crawl or a >50% item drop is held for review; the live file is untouched."],
  ];
  cards.forEach(([h, b], i) => {
    const x = M + (i % 2) * 6.15, y = 1.55 + Math.floor(i / 2) * 2.35;
    card(s, x, y, 5.95, 2.15);
    txt(s, h, { x: x + 0.3, y: y + 0.25, w: 5.3, h: 0.45, fontSize: 19, bold: true, color: i === 3 ? BLUE : INK });
    txt(s, b, { x: x + 0.3, y: y + 0.8, w: 5.35, h: 1.2, fontSize: 14, color: MUTED });
  });
}

// Build status: update as PRs merge. state: "done" | "next" | "todo"
const PLAN = [
  ["Scaffold, DB, CI, deck", "done"], ["Safety + crawler", "done"], ["Generator + validator", "done"],
  ["Submit, live progress, hosting", "done"], ["JS render fallback", "done"], ["Diffs + demo site", "done"],
  ["Monitor loop + guard", "done"], ["Owner editor", "done"], ["Agent test", "done"],
  ["Deploy to Railway", "done"], ["Install + polish", "done"], ["One-command Docker run", "done"],
];
function planSlide() {
  const s = content("Shipped as 17 reviewed PRs", "Each PR carries before/after screenshots, a Mermaid code-flow diagram and a deck update, and is merged with a merge commit so the history tells the story.");
  PLAN.forEach(([label, state], i) => {
    const col = i < 6 ? 0 : 1, row = i < 6 ? i : i - 6;
    const x = M + col * 6.15, y = 1.5 + row * 0.78;
    const color = state === "done" ? GREEN : state === "next" ? BLUE : "9AA0A6";
    badge(s, i + 1, x, y, color);
    txt(s, label, { x: x + 0.65, y: y + 0.08, w: 4.3, h: 0.35, fontSize: 16, bold: state !== "todo", color: state === "todo" ? MUTED : INK });
    txt(s, state === "done" ? "merged" : state === "next" ? "in progress" : "", { x: x + 4.6, y: y + 0.1, w: 1.3, h: 0.3, fontSize: 12, color, bold: true });
  });
}

function outputSlide() {
  const s = content("What it produces on a real site", "Generated from a live crawl of resend.com with no hand edits. The rules found the sign-up and pricing routes, separated product features from docs, and pushed changelog entries into the long tail. Running it on real sites caught four bugs the fixtures had missed; each became a test.");
  card(s, M, 1.45, 7.3, 5.3, "F7F7F8");
  const sample = [
    "# Resend", "", "> The best way to reach humans instead of spam folders…", "",
    "- Sitemap: https://resend.com/sitemap.xml", "", "## Get started", "",
    "- [Pricing](https://resend.com/pricing): Start for free and scale…",
    "- [Get started](https://resend.com/signup): Create a Resend account.",
    "- [Log in](https://resend.com/login): …", "", "## Docs & API", "",
    "- [Documentation](https://resend.com/docs/introduction): Resend is the…", "", "## Product", "",
    "- [Broadcasts](https://resend.com/features/broadcasts): Send email blasts…",
  ].join("\n");
  txt(s, sample, { x: M + 0.3, y: 1.7, w: 6.8, h: 4.9, fontFace: "Courier New", fontSize: 11, color: INK });
  const points = [
    ["Sectioned by intent", "Get started · Docs & API · Product · Resources · Company · Pages · Optional"],
    ["Absolute links", "The file is hosted on our domain, so relative links would break"],
    ["Spec-validated", "Every file is checked against the llmstxt.org structure before it ships"],
    ["4 real-site bugs → 4 tests", "Action words, www/slash duplicates, off-site redirects, changelog noise"],
  ];
  points.forEach(([h, b], i) => {
    const y = 1.55 + i * 1.3;
    badge(s, i + 1, 8.3, y, i === 3 ? BLUE : INK);
    txt(s, h, { x: 8.95, y: y + 0.02, w: 3.8, h: 0.4, fontSize: 16, bold: true });
    txt(s, b, { x: 8.95, y: y + 0.45, w: 3.8, h: 0.75, fontSize: 13, color: MUTED });
  });
}

function diffSlide() {
  const s = content("Proof of every update: diffs against v1", "D5 and D10. The first crawl is v1, the baseline. Every sweep is recorded, including those with no change. Each new version can be compared with the previous version or with the original. The API returns the deltas as data (line hunks plus page-level changes), and the UI renders them in green and red. A version is created only when pages, titles, descriptions or sections change, never for reordering noise. Demo: the built-in Acme Cloud site has three revisions to step through live.");
  const rows = [
    ["v1", "submit", "+12", "baseline: first crawl"],
    ["v2", "scheduled", "+2  ~1", "Teams pricing, Webhooks docs; pricing copy edited"],
    ["v3", "Crawl now", "−1  ~1", "Careers removed; Product renamed Platform"],
  ];
  rows.forEach(([v, trig, chips, what], i) => {
    const y = 1.6 + i * 0.95;
    card(s, M, y, 6.6, 0.8, i === 2 ? "EEF3FF" : SOFT);
    txt(s, v, { x: M + 0.25, y: y + 0.22, w: 0.6, h: 0.4, fontSize: 18, bold: true, color: i === 2 ? BLUE : INK });
    txt(s, trig, { x: M + 0.9, y: y + 0.26, w: 1.3, h: 0.35, fontSize: 12, color: MUTED });
    txt(s, chips, { x: M + 2.2, y: y + 0.24, w: 1.2, h: 0.35, fontSize: 14, bold: true, color: GREEN });
    txt(s, what, { x: M + 3.4, y: y + 0.26, w: 3.1, h: 0.35, fontSize: 12, color: MUTED });
  });
  const diff = [["  ## Get started", INK, PAPER], ["- [Pricing](…/pricing): Free for hobby… Pro at $20/month.", "B42318", "FFEBE9"],
    ["+ [Pricing](…/pricing): …Teams from $50/month with SSO.", GREEN, "E6FFED"],
    ["+ [Teams pricing](…/pricing/teams): Shared projects, SSO…", GREEN, "E6FFED"],
    ["  ## Company", INK, PAPER], ["- [Careers](…/careers): Join the team building Acme Cloud.", "B42318", "FFEBE9"]];
  diff.forEach(([line, color, fill], i) => {
    const y = 4.65 + i * 0.36;
    s.addShape(pres.shapes.RECTANGLE, { x: M, y, w: 6.6, h: 0.34, fill: { color: fill }, line: { color: fill } });
    txt(s, line, { x: M + 0.15, y: y + 0.06, w: 6.4, h: 0.26, fontFace: "Courier New", fontSize: 10.5, color });
  });
  const points = [
    ["Every sweep is recorded", "Even 'no change': you can see the system is alive"],
    ["vs previous · vs original v1", "One toggle: what this sweep changed, or total drift"],
    ["Deltas are data", "GET /api/sites/{site}/diff → hunks + page changes"],
    ["No noise versions", "Reordering alone never creates a version"],
  ];
  points.forEach(([h, b], i) => {
    const y = 1.6 + i * 1.25;
    badge(s, i + 1, 7.7, y, i === 1 ? BLUE : INK);
    txt(s, h, { x: 8.35, y: y + 0.02, w: 4.4, h: 0.4, fontSize: 16, bold: true });
    txt(s, b, { x: 8.35, y: y + 0.45, w: 4.4, h: 0.6, fontSize: 13, color: MUTED });
  });
}

function monitorSlide() {
  const s = content("Monitoring that runs itself, and fails safe", "D5 and D6. The schedule is a column in SQLite (next_check_at), so a restart or redeploy loses nothing: overdue sites simply run on the next tick. A lease column stops double runs, and a stale lease from a crash expires. Scheduled checks fingerprint the cheap signals first and only re-crawl fully when they move, or weekly. The guard holds any update that drops more than half the pages; the owner can accept it.");
  const flow = [
    ["Every 60s", "Find published sites whose next_check_at is due and that nobody is checking"],
    ["Lease", "An atomic UPDATE takes the site; a crashed run's lease expires"],
    ["Fingerprint", "robots.txt + sitemap + nav links. Unchanged → done, recorded as 'no change'"],
    ["Full crawl", "If something moved, weekly anyway, or on Crawl now"],
    ["Guard", ">50% fewer pages? Hold it, keep the live file, ask the owner"],
  ];
  flow.forEach(([h, b], i) => {
    const y = 1.5 + i * 1.0;
    badge(s, i + 1, M, y, i === 4 ? BLUE : INK);
    txt(s, h, { x: M + 0.65, y: y + 0.06, w: 2.2, h: 0.4, fontSize: 16, bold: true });
    txt(s, b, { x: M + 2.9, y: y + 0.08, w: 4.1, h: 0.75, fontSize: 13, color: MUTED });
  });
  card(s, 7.9, 1.5, 4.85, 4.6, "EEF3FF");
  txt(s, "Why no queue or cron service?", { x: 8.2, y: 1.75, w: 4.3, h: 0.45, fontSize: 17, bold: true });
  txt(s, "One process, one SQLite file. The schedule lives in the database, so about 20 lines of loop replace a scheduler, a queue and a second service. Railway cron runs as a separate service, and a volume can't be shared between services.\n\nProduction path: Postgres plus a worker pool pulling from a real queue.", { x: 8.2, y: 2.3, w: 4.3, h: 3.6, fontSize: 13, color: INK });
}

function agentSlide() {
  const s = content("Beyond the baseline: the agent test", "D7. The spec itself says to test an llms.txt by giving an agent only the file. We made that a feature. Claude gets the file and six utility questions, and must answer each with a URL from the file or null. Scoring is deterministic: the URL must be in the file and load with a 2xx. The model only routes, so the score is repeatable and explainable. It's the only AI call in the product, it runs after each publish, and without a key it's simply hidden. This is Profound's business in miniature: can AI find and use a brand?");
  const qs = [["How do I create an account?", true], ["Where can I see pricing?", true],
    ["Where are the docs / API?", true], ["How do I contact sales or support?", false],
    ["How do I log in?", true], ["What does this company do?", true]];
  card(s, M, 1.5, 6.4, 4.7);
  txt(s, "5/6", { x: M + 0.3, y: 1.7, w: 2, h: 0.9, fontSize: 48, bold: true, color: BLUE });
  txt(s, "example: questions routable using only the llms.txt", { x: M + 2.1, y: 1.95, w: 4, h: 0.6, fontSize: 14, color: MUTED });
  qs.forEach(([q, ok], i) => {
    const y = 2.85 + i * 0.52;
    txt(s, ok ? "✓" : "✗", { x: M + 0.3, y, w: 0.4, h: 0.4, fontSize: 16, bold: true, color: ok ? GREEN : "B42318" });
    txt(s, q, { x: M + 0.75, y: y + 0.02, w: 5.4, h: 0.4, fontSize: 14 });
  });
  txt(s, "Miss → 'No route found. Add the relevant page to Get started.'", { x: M + 0.3, y: 5.95, w: 6, h: 0.3, fontSize: 11, color: MUTED });
  const points = [
    ["The model only routes", "Our code checks that the URL is in the file and loads (2xx)"],
    ["One call, structured output", "messages.parse → validated JSON; refusals are recorded, never crash"],
    ["Runs after every publish", "Scores are stored per version, so quality is tracked over time"],
    ["Optional by design", "No key? The card hides; everything else works"],
  ];
  points.forEach(([h, b], i) => {
    const y = 1.5 + i * 1.2;
    badge(s, i + 1, 7.4, y, i === 0 ? BLUE : INK);
    txt(s, h, { x: 8.05, y: y + 0.02, w: 4.7, h: 0.4, fontSize: 16, bold: true });
    txt(s, b, { x: 8.05, y: y + 0.45, w: 4.7, h: 0.6, fontSize: 13, color: MUTED });
  });
}

function installSlide() {
  const s = content("The owner's only step: one redirect", "D1. LLMs look for yoursite.com/llms.txt, and we can't write to the owner's server. So we host the canonical file and the owner points that path at it, once. The install card gives copy-ready snippets for Vercel, Netlify, Cloudflare and nginx, plus a Check connection button that fetches their /llms.txt live and confirms it serves our current file. After that, every update we publish is live on their domain automatically.");
  const snippets = [
    ["Vercel", '{"rewrites": [{"source": "/llms.txt",\n  "destination": "https://<app>/s/acme.com/llms.txt"}]}'],
    ["Netlify  _redirects", "/llms.txt  https://<app>/s/acme.com/llms.txt  200"],
    ["nginx", "location = /llms.txt {\n  proxy_pass https://<app>/s/acme.com/llms.txt; }"],
  ];
  snippets.forEach(([h, code], i) => {
    const y = 1.5 + i * 1.55;
    txt(s, h, { x: M, y, w: 6.5, h: 0.35, fontSize: 14, bold: true });
    card(s, M, y + 0.4, 6.6, 1.0, "F7F7F8");
    txt(s, code, { x: M + 0.2, y: y + 0.52, w: 6.3, h: 0.8, fontFace: "Courier New", fontSize: 11 });
  });
  card(s, 7.6, 1.5, 5.15, 4.4, "EEF3FF");
  txt(s, "Check connection", { x: 7.9, y: 1.75, w: 4.6, h: 0.45, fontSize: 18, bold: true });
  txt(s, "✓ Serving the current hosted file", { x: 7.9, y: 2.35, w: 4.6, h: 0.4, fontSize: 15, bold: true, color: GREEN });
  txt(s, "We fetch https://acme.com/llms.txt live. It counts as connected if it matches our latest version or redirects to our hosted URL.\n\nProduction would add ownership verification (a DNS TXT record) and zero-touch CDN integrations.", { x: 7.9, y: 2.9, w: 4.6, h: 2.8, fontSize: 13, color: INK });
}

function renderSlide() {
  const s = content("Sites built entirely in JavaScript", "D4. Fetch plain HTML first because it's fast and cheap. Only when a page looks like an empty JS shell (thin text and no links, or an empty #root) do we load it in headless Chromium. An owner can force rendering for every page with the Always toggle. Chromium runs inside our SSRF gate: every sub-request is checked, and images, fonts and media are blocked.");
  const stats = [["0", "routes with plain HTTP", MUTED], ["20", "routes with Auto rendering", BLUE]];
  stats.forEach(([n, label, color], i) => {
    const x = M + i * 3.2;
    card(s, x, 1.6, 2.95, 2.3, i === 1 ? "EEF3FF" : SOFT);
    txt(s, n, { x: x + 0.3, y: 1.8, w: 2.4, h: 1.1, fontSize: 60, bold: true, color });
    txt(s, label, { x: x + 0.3, y: 3.0, w: 2.5, h: 0.7, fontSize: 14, color: MUTED });
  });
  txt(s, "excalidraw.com: the homepage HTML is an empty <div id=\"root\">", { x: M, y: 4.15, w: 6.2, h: 0.4, fontSize: 13, color: MUTED });
  const steps = [
    ["Fetch HTML", "Fast path: most marketing and docs sites render on the server"],
    ["Looks empty?", "Thin text and no links, or an empty app root"],
    ["Render in Chromium", "Shared browser, 2 tabs at a time, sub-requests SSRF-checked"],
    ["Always toggle", "The owner's override when the check misses"],
  ];
  steps.forEach(([h, b], i) => {
    const y = 1.6 + i * 1.2;
    badge(s, i + 1, 7.3, y, i === 2 ? BLUE : INK);
    txt(s, h, { x: 7.95, y: y + 0.02, w: 4.8, h: 0.4, fontSize: 16, bold: true });
    txt(s, b, { x: 7.95, y: y + 0.45, w: 4.8, h: 0.6, fontSize: 13, color: MUTED });
  });
  txt(s, "Respecting robots.txt is non-negotiable: tldraw.com disallows all crawlers, so we index nothing there.", { x: M, y: 6.3, w: 12, h: 0.4, fontSize: 13, color: MUTED });
}

titleSlide();
problemSlide();
ambiguitySlide();
userSlide();
designSlide();
outputSlide();
renderSlide();
diffSlide();
monitorSlide();
agentSlide();
installSlide();
planSlide();

// Write, then drop ZIP folder entries (some cloud viewers refuse decks that contain them).
const OUT = __dirname + "/llms-txt-deck.pptx";
pres.write({ outputType: "nodebuffer" }).then(async (buf) => {
  const JSZip = require("jszip");
  const src = await JSZip.loadAsync(buf);
  // Copy only file entries into a fresh archive. (zip.remove() on a folder is recursive: it emptied the deck once.)
  const clean = new JSZip();
  for (const [name, entry] of Object.entries(src.files)) {
    if (!entry.dir) clean.file(name, await entry.async("nodebuffer"), { createFolders: false });
  }
  if (!clean.file("ppt/presentation.xml")) throw new Error("deck is missing ppt/presentation.xml");
  const out = await clean.generateAsync({ type: "nodebuffer", compression: "DEFLATE" });
  require("fs").writeFileSync(OUT, out);
  console.log("wrote", OUT, Object.keys(clean.files).length, "entries");
});
