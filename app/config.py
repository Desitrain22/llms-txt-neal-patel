"""Runtime settings, read once from environment variables (see README for the table)."""
import os
from dataclasses import dataclass, fields
from functools import lru_cache


@dataclass(frozen=True)
class Settings:
    db_path: str = "./data/app.db"
    app_url: str = "http://localhost:8000"
    render_mode_default: str = "auto"  # "auto" | "always" (D4)
    render_enabled: bool = True  # False: never start Chromium (low-memory hosts, tests)
    max_pages: int = 60
    max_pages_rendered: int = 25
    crawl_timeout_s: float = 90
    rate_per_domain: float = 2.0  # requests per second, per host
    check_interval_h: float = 24
    tick_s: float = 60
    lease_s: float = 900
    full_crawl_days: float = 7  # scheduled checks re-crawl fully at least this often, even if the fingerprint holds
    submit_limit_per_hour: int = 10  # per client IP
    crawl_now_per_minute: int = 1  # per site
    anthropic_api_key: str | None = None
    agent_test_model: str = "claude-opus-5-5"
    allow_private_hosts: bool = False  # tests / local demo only
    review_before_publish: bool = False  # True = first version is a draft until the owner clicks Publish
    owner_tokens: bool = True  # False = open mode: anyone can publish, edit and Crawl now (no manage link)

    @classmethod
    def from_env(cls) -> "Settings":
        """Build settings from upper-cased env vars, coercing to each field's default type."""
        values = {}
        for f in fields(cls):
            raw = os.environ.get(f.name.upper())
            if raw is None or raw == "":
                continue
            if f.type in (bool, "bool"):
                values[f.name] = raw.strip().lower() in ("1", "true", "yes", "on")
            elif f.type in (int, "int"):
                values[f.name] = int(raw)
            elif f.type in (float, "float"):
                values[f.name] = float(raw)
            else:
                values[f.name] = raw
        return cls(**values)

    @property
    def user_agent(self) -> str:
        return f"LlmsTxtGenerator/1.0 (+{self.app_url})"


@lru_cache
def get_settings() -> Settings:
    return Settings.from_env()
