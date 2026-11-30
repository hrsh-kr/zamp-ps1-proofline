"""Versioned policy. The active version is the highest in the `policies` table; the packaged
default.yaml seeds version 1. Decisions store the version they were made under."""

from decimal import Decimal
from pathlib import Path

import yaml
from pydantic import BaseModel, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.master import PolicyVersion

DEFAULT_YAML = (Path(__file__).parent / "default.yaml").read_text()


class Tolerances(BaseModel):
    price_pct: Decimal = Field(ge=0)
    price_abs_inr: Decimal = Field(ge=0)
    header_pct: Decimal = Field(ge=0)


class Matching(BaseModel):
    three_way: bool = True
    allow_inferred_po: bool = True


class Duplicates(BaseModel):
    window_days: int = Field(ge=1)
    possible_threshold: float = Field(gt=0, le=1)
    max_gap_days: int = Field(default=25, ge=0)


class Risk(BaseModel):
    bank_details_changed: str = "hold"


class Approvals(BaseModel):
    second_approver_over_inr: Decimal = Field(ge=0)


class Policy(BaseModel):
    tolerances: Tolerances
    matching: Matching
    duplicates: Duplicates
    risk: Risk
    approvals: Approvals


def parse(text: str) -> Policy:
    return Policy.model_validate(yaml.safe_load(text))


def active(session: Session) -> tuple[int, Policy, str]:
    version = session.scalar(select(func.max(PolicyVersion.version)))
    if version is None:
        session.add(PolicyVersion(version=1, yaml=DEFAULT_YAML, author="system"))
        session.flush()
        return 1, parse(DEFAULT_YAML), DEFAULT_YAML
    row = session.get(PolicyVersion, version)
    assert row is not None
    return version, parse(row.yaml), row.yaml


def price_tolerance(policy: Policy, po_price: Decimal) -> Decimal:
    """Allowed absolute difference per unit: the lower of pct-of-price and the per-line cap."""
    return min(po_price * policy.tolerances.price_pct / 100, policy.tolerances.price_abs_inr)
