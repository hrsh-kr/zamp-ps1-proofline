"""Health: is each dependency up? Cheap checks only (no billed calls)."""

import hmac
from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel

from app import __version__, auth
from app.config import get_settings
from app.db import db_is_up, session_scope
from app.spend import SpendGuard

router = APIRouter(tags=["health"])


class SpendStatus(BaseModel):
    spent_today_usd: Decimal
    daily_cap_usd: Decimal


class Health(BaseModel):
    status: Literal["ok", "degraded"]
    version: str
    env: str
    time: datetime
    database: Literal["up", "down"]
    reader_a_model: str | None
    spend: SpendStatus | None


@router.get("/health", response_model=Health)
def health(request: Request) -> Health:
    """Public (the sign-in page shows it). Model and spend only for a signed-in viewer."""
    settings = get_settings()
    db_up = db_is_up()
    token = request.headers.get("x-admin-token")
    signed_in = (
        not auth.enabled(settings)
        or bool(auth.read_token(settings, request.cookies.get(auth.COOKIE)))
        or bool(token and settings.admin_token and hmac.compare_digest(token, settings.admin_token))
    )
    spend: SpendStatus | None = None
    if db_up and signed_in:
        with session_scope() as session:
            guard = SpendGuard(session, settings.daily_spend_cap_usd)
            spend = SpendStatus(
                spent_today_usd=guard.spent_today(), daily_cap_usd=settings.daily_spend_cap_usd
            )
    return Health(
        status="ok" if db_up else "degraded",
        version=__version__,
        env=settings.env,
        time=datetime.now(UTC),
        database="up" if db_up else "down",
        reader_a_model=settings.reader_a_model if signed_in else None,
        spend=spend,
    )
