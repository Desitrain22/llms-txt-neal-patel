"""The shared dependencies every service function receives, created once in the app lifespan."""
import sqlite3
from dataclasses import dataclass
from typing import Any

import httpx

from app.config import Settings


@dataclass
class Ctx:
    settings: Settings
    conn: sqlite3.Connection
    client: httpx.AsyncClient
    renderer: Any = None  # render.Renderer | None; None disables JS rendering
