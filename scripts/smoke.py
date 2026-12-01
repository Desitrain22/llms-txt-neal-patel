"""End-to-end check of a running app: submit the built-in demo site, wait for the crawl, publish, fetch the file.

  python scripts/smoke.py                          # against http://localhost:8000 (e.g. `docker compose up`)
  python scripts/smoke.py http://localhost:9000

Standard library only, so it runs from any Python without installing the app. The app needs
ALLOW_PRIVATE_HOSTS=true to crawl its own demo site, which compose.yaml sets. Use a fresh database
(`docker compose down -v`), because a site that is already tracked returns no manage token.
"""
import json
import sys
import time
import urllib.error
import urllib.request
from urllib.parse import parse_qs, urlparse


def call(method: str, url: str, body: dict | None = None, token: str | None = None) -> tuple[int, str]:
    """One HTTP request returning (status, body text), so error responses can be printed rather than raised."""
    req = urllib.request.Request(url, method=method, data=json.dumps(body).encode() if body is not None else None)
    req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()


def wait_until_healthy(base: str, timeout_s: float = 120) -> None:
    """The container takes a few seconds to start; poll /healthz rather than failing on the first refusal."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            if call("GET", f"{base}/healthz")[0] == 200:
                return
        except OSError:
            pass
        time.sleep(1)
    sys.exit(f"FAIL: {base}/healthz did not answer within {timeout_s:.0f}s")


def wait_for_run(base: str, domain: str, run_id: int, timeout_s: float = 180) -> dict:
    """Poll the run until the crawl finishes (status leaves 'running')."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        run = json.loads(call("GET", f"{base}/api/sites/{domain}/runs/{run_id}")[1])
        if run["status"] != "running":
            return run
        time.sleep(1)
    sys.exit(f"FAIL: run {run_id} still running after {timeout_s:.0f}s")


def main() -> None:
    base = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8000").rstrip("/")
    wait_until_healthy(base)
    print(f"ok   {base}/healthz")

    status, text = call("POST", f"{base}/api/sites", {"url": f"{base}/demo/acme/"})
    if status != 201:
        sys.exit(f"FAIL: submit returned {status}: {text}")
    created = json.loads(text)
    domain, run_id = created["site"]["domain"], created["run_id"]
    token = parse_qs(urlparse(created["manage_url"]).query)["token"][0] if created.get("manage_url") else None
    print(f"ok   submitted {domain} (run {run_id})")

    run = wait_for_run(base, domain, run_id)
    if run["status"] != "published":
        sys.exit(f"FAIL: crawl ended '{run['status']}': {run.get('error')}")
    print(f"ok   crawled {run['pages_fetched']} pages")

    # A no-op when the first crawl auto-published (the default); needed with REVIEW_BEFORE_PUBLISH=true.
    status, text = call("POST", f"{base}/api/sites/{domain}/publish", {}, token)
    if status != 200:
        sys.exit(f"FAIL: publish returned {status}: {text}")
    status, llms_txt = call("GET", f"{base}/s/{domain}/llms.txt")
    if status != 200 or not llms_txt.startswith("# "):
        sys.exit(f"FAIL: hosted file returned {status}: {llms_txt[:200]}")
    print(f"ok   published {base}/s/{domain}/llms.txt\n")
    print(llms_txt)
    if created.get("manage_url"):
        print(f"manage_url: {created['manage_url']}")


if __name__ == "__main__":
    main()
