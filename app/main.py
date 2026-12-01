"""App factory: wires settings, database, HTTP client and routers; owns startup/shutdown."""
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import api, db, demo, web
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
        renderer = Renderer()  # Chromium starts lazily, only if a page needs JS rendering
        async with httpx.AsyncClient(timeout=10.0, transport=transport) as client:
            app.state.ctx = Ctx(settings=settings, conn=conn, client=client, renderer=renderer)
            yield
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
