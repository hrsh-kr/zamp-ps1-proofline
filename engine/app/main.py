"""FastAPI app factory. All routes live under /api so the UI and API share one origin."""

import hmac
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from app import __version__, auth
from app.api import admin, health, insights, mailbox, runs
from app.api import auth as auth_api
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

    @app.middleware("http")
    async def require_sign_in(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """Every /api route needs a signed-in session or the admin token, except PUBLIC."""
        path = request.url.path
        s = get_settings()
        if not path.startswith("/api/") or path in auth.PUBLIC:
            return await call_next(request)
        if auth.misconfigured(s):
            return JSONResponse({"detail": "Sign-in isn't configured on this server."}, 503)
        if not auth.enabled(s):
            return await call_next(request)
        token = request.headers.get("x-admin-token")
        if token and s.admin_token and hmac.compare_digest(token, s.admin_token):
            return await call_next(request)
        if auth.read_token(s, request.cookies.get(auth.COOKIE)):
            return await call_next(request)
        return JSONResponse({"detail": "Sign in first."}, 401)

    app.include_router(auth_api.router, prefix="/api")
    app.include_router(health.router, prefix="/api")
    app.include_router(runs.router, prefix="/api")
    app.include_router(admin.router, prefix="/api")
    app.include_router(insights.router, prefix="/api")
    app.include_router(mailbox.router, prefix="/api")
    return app


app = create_app()
