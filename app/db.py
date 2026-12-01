"""SQLite access: one connection, explicit SQL, no ORM (spec §3)."""
import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS sites (
  id INTEGER PRIMARY KEY,
  domain TEXT UNIQUE NOT NULL,
  root_url TEXT NOT NULL,
  manage_token_hash TEXT NOT NULL,
  render_mode TEXT NOT NULL DEFAULT 'auto',
  published_at TEXT,
  name_override TEXT,
  summary_override TEXT,
  next_check_at TEXT,
  checking_since TEXT,
  fingerprint TEXT,
  last_full_crawl_at TEXT,
  held_reason TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY,
  site_id INTEGER NOT NULL REFERENCES sites(id),
  trigger TEXT NOT NULL,
  status TEXT NOT NULL,
  started_at TEXT NOT NULL,
  finished_at TEXT,
  pages_found INTEGER NOT NULL DEFAULT 0,
  pages_fetched INTEGER NOT NULL DEFAULT 0,
  pages_rendered INTEGER NOT NULL DEFAULT 0,
  current_url TEXT,
  log TEXT NOT NULL DEFAULT '[]',
  pages TEXT NOT NULL DEFAULT '[]',
  crawl TEXT,
  candidate TEXT,
  error TEXT,
  version_id INTEGER
);
CREATE TABLE IF NOT EXISTS versions (
  id INTEGER PRIMARY KEY,
  site_id INTEGER NOT NULL REFERENCES sites(id),
  number INTEGER NOT NULL,
  content TEXT NOT NULL,
  items TEXT NOT NULL,
  changes TEXT NOT NULL DEFAULT '[]',
  run_id INTEGER,
  created_at TEXT NOT NULL,
  UNIQUE(site_id, number)
);
CREATE TABLE IF NOT EXISTS overrides (
  site_id INTEGER NOT NULL REFERENCES sites(id),
  url TEXT NOT NULL,
  title TEXT,
  description TEXT,
  section TEXT,
  hidden INTEGER NOT NULL DEFAULT 0,
  position INTEGER,
  PRIMARY KEY (site_id, url)
);
CREATE TABLE IF NOT EXISTS agent_tests (
  id INTEGER PRIMARY KEY,
  version_id INTEGER NOT NULL REFERENCES versions(id),
  score INTEGER NOT NULL,
  total INTEGER NOT NULL,
  results TEXT NOT NULL,
  model TEXT,
  error TEXT,
  created_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS kv (
  key TEXT PRIMARY KEY,
  value TEXT
);
CREATE INDEX IF NOT EXISTS runs_site ON runs(site_id, id);
CREATE INDEX IF NOT EXISTS versions_site ON versions(site_id, number);
"""


def connect(path: str) -> sqlite3.Connection:
    """Open the database in WAL mode; one shared connection serves the whole (single) process."""
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def init_db(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)


# One connection is shared by the event loop (background crawls) and FastAPI's threadpool (sync routes).
# sqlite3 connections must not be used by two threads at once, so every statement takes this lock.
_LOCK = threading.Lock()


def q(conn: sqlite3.Connection, sql: str, *args: Any) -> list[sqlite3.Row]:
    with _LOCK:
        return conn.execute(sql, args).fetchall()


def q1(conn: sqlite3.Connection, sql: str, *args: Any) -> sqlite3.Row | None:
    with _LOCK:
        return conn.execute(sql, args).fetchone()


def ex(conn: sqlite3.Connection, sql: str, *args: Any) -> int:
    """Execute a write (autocommit) and return lastrowid, or rowcount for UPDATE/DELETE."""
    with _LOCK:
        cur = conn.execute(sql, args)
        return cur.lastrowid if sql.lstrip().upper().startswith("INSERT") else cur.rowcount


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def dumps(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False)


def loads(s: str | None) -> Any:
    return json.loads(s) if s else None
