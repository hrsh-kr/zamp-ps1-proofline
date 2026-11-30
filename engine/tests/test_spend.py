from datetime import date
from decimal import Decimal

import pytest

from app.spend import SpendCapReached, SpendGuard

DAY = date(2026, 12, 1)


def test_spend_accumulates_per_day(session):
    guard = SpendGuard(session, Decimal("1.00"))
    guard.record("textract", Decimal("0.015"), today=DAY)
    guard.record("bedrock:qwen3-vl", Decimal("0.002"), today=DAY)
    guard.record("textract", Decimal("0.5"), today=date(2026, 11, 30))  # other day, not counted
    assert guard.spent_today(DAY) == Decimal("0.017")


def test_guard_blocks_before_exceeding_cap(session):
    guard = SpendGuard(session, Decimal("0.02"))
    guard.record("textract", Decimal("0.015"), today=DAY)
    guard.ensure_budget(Decimal("0.005"), today=DAY)  # exactly at the cap is allowed
    with pytest.raises(SpendCapReached):
        guard.ensure_budget(Decimal("0.006"), today=DAY)


def test_zero_cap_blocks_everything(session):
    with pytest.raises(SpendCapReached):
        SpendGuard(session, Decimal("0")).ensure_budget(Decimal("0.0001"), today=DAY)
