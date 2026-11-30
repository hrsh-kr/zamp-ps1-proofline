"""Spend guard: no billed AI/OCR call runs once today's spend reaches the daily cap.

This is the in-app half of cost control; AWS Budgets alerts are the account-level half
(infra/budget/). Every reader call goes through `SpendGuard.charge` before and after it runs.
"""

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import Date, DateTime, Numeric, String, func, select
from sqlalchemy.orm import Mapped, Session, mapped_column

from app.db import Base


class SpendCapReached(RuntimeError):
    """Raised before a billed call when the daily cap is already used up. Callers HOLD the run."""


class SpendEntry(Base):
    __tablename__ = "spend_entries"

    id: Mapped[int] = mapped_column(primary_key=True)
    day: Mapped[date] = mapped_column(Date, index=True)
    service: Mapped[str] = mapped_column(String(64))  # e.g. "bedrock:qwen3-vl", "textract"
    usd: Mapped[Decimal] = mapped_column(Numeric(12, 6))
    run_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )


class SpendGuard:
    def __init__(self, session: Session, daily_cap_usd: Decimal) -> None:
        self._session = session
        self._cap = daily_cap_usd

    def spent_today(self, today: date | None = None) -> Decimal:
        day = today or datetime.now(UTC).date()
        total = self._session.scalar(
            select(func.coalesce(func.sum(SpendEntry.usd), 0)).where(SpendEntry.day == day)
        )
        return Decimal(str(total))

    def ensure_budget(self, estimated_usd: Decimal, today: date | None = None) -> None:
        """Call BEFORE a billed request. Fails closed: a run that can't afford a read is held."""
        if self.spent_today(today) + estimated_usd > self._cap:
            raise SpendCapReached(f"daily cap ${self._cap} reached; holding instead of calling")

    def record(
        self, service: str, usd: Decimal, run_id: str | None = None, today: date | None = None
    ) -> None:
        """Call AFTER a billed request with the actual cost."""
        self._session.add(
            SpendEntry(
                day=today or datetime.now(UTC).date(), service=service, usd=usd, run_id=run_id
            )
        )
        self._session.flush()
