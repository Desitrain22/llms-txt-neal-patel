"""App factory: wires settings, database, HTTP client and routers; owns startup/shutdown."""
import asyncio
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import api, db, demo, monitor, web
from app.config import Settings, get_settings
from app.context import Ctx
from app.render import Renderer

STATIC_DIR = Path(__file__).parent / "static"


def create_app(settings: Settings | None = None, transport: httpx.AsyncBaseTransport | None = None) -> FastAPI:
    """`transport` lets tests serve a fake web through httpx.MockTransport."""
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        conn = db.connect(settings.db_path)
        db.init_db(conn)
        monitor.recover_stale(Ctx(settings=settings, conn=conn, client=None))  # runs a restart interrupted
        renderer = Renderer() if settings.render_enabled else None  # Chromium starts lazily, only when needed
        async with httpx.AsyncClient(timeout=10.0, transport=transport) as client:
            ctx = app.state.ctx = Ctx(settings=settings, conn=conn, client=client, renderer=renderer)
            stop = asyncio.Event()
            scheduler = asyncio.create_task(monitor.loop(ctx, stop))  # the monitor (D5/D6)
            yield
            stop.set()
            await scheduler
        if renderer:
            await renderer.close()
        conn.close()

    app = FastAPI(title="llms.txt Generator", version="1.0",
                  description="Generate, host and monitor llms.txt files. Write endpoints need the site's manage "
                              "token as `Authorization: Bearer <token>`.", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    api.install_error_handlers(app)
    app.include_router(api.router)
    app.include_router(web.router)
    app.include_router(demo.router)

    @app.get("/healthz", include_in_schema=False)
    def healthz() -> dict:
        return {"ok": True}

    return app


app = create_app()
