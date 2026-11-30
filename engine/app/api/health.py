"""Health: is each dependency up? Cheap checks only (no billed calls)."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from app import __version__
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
    reader_a_model: str
    spend: SpendStatus | None


@router.get("/health", response_model=Health)
def health() -> Health:
    settings = get_settings()
    db_up = db_is_up()
    spend: SpendStatus | None = None
    if db_up:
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
        reader_a_model=settings.reader_a_model,
        spend=spend,
    )
