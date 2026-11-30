"""FastAPI app factory. All routes live under /api so the UI and API share one origin."""

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app import __version__
from app.api import admin, health, insights, mailbox, runs
from app.config import get_settings
from app.db import init_db, session_scope
from app.log import configure_logging
from app.pipeline.runner import recover_interrupted_runs
from app.seed import seed_if_empty

log = logging.getLogger("proofline")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    configure_logging()
    settings = get_settings()
    try:
        init_db()
        with session_scope() as session:
            if seed_if_empty(session):
                log.info("seeded demo master data")
        recovered = recover_interrupted_runs()
        if recovered:
            log.warning("held interrupted runs", extra={"count": recovered})
    except Exception:
        # Start anyway so /api/health can report the database as down instead of crashing.
        log.exception("database init failed")
    log.info("engine started", extra={"env": settings.env, "version": __version__})
    yield


def create_app() -> FastAPI:
    app = FastAPI(title="Proofline engine", version=__version__, lifespan=lifespan)
    app.include_router(health.router, prefix="/api")
    app.include_router(runs.router, prefix="/api")
    app.include_router(admin.router, prefix="/api")
    app.include_router(insights.router, prefix="/api")
    app.include_router(mailbox.router, prefix="/api")
    return app


app = create_app()
