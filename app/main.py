"""App factory: wires settings, database, HTTP client and routers; owns startup/shutdown."""
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import db, web
from app.config import Settings, get_settings
from app.context import Ctx

STATIC_DIR = __import__("pathlib").Path(__file__).parent / "static"


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        conn = db.connect(settings.db_path)
        db.init_db(conn)
        async with httpx.AsyncClient(timeout=10.0) as client:
            app.state.ctx = Ctx(settings=settings, conn=conn, client=client)
            yield
        conn.close()

    app = FastAPI(title="llms.txt Generator", lifespan=lifespan)
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
    app.include_router(web.router)

    @app.get("/healthz")
    def healthz() -> dict:
        return {"ok": True}

    return app


app = create_app()
