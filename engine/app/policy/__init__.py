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


class TaxMaster(BaseModel):
    # GST rate (percent) the buyer's tax master expects for each HSN it buys. Not listed: not checked.
    hsn_gst_rate: dict[str, Decimal] = Field(default_factory=dict)


class Policy(BaseModel):
    tolerances: Tolerances
    matching: Matching
    duplicates: Duplicates
    risk: Risk
    approvals: Approvals
    tax_master: TaxMaster = Field(default_factory=TaxMaster)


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
    if row.author == "system" and row.yaml != DEFAULT_YAML:
        # The packaged default changed (a new release) and nobody has edited the policy since:
        # record it as the next version, so decisions say which rules they were made under.
        session.add(PolicyVersion(version=version + 1, yaml=DEFAULT_YAML, author="system"))
        session.flush()
        return version + 1, parse(DEFAULT_YAML), DEFAULT_YAML
    return version, parse(row.yaml), row.yaml


def expected_gst_rate(policy: Policy, hsn: str | None) -> tuple[str, Decimal] | None:
    """The tax master's rate for an HSN, matching the longest listed prefix (8, 6 or 4 digits)."""
    digits = "".join(ch for ch in (hsn or "") if ch.isdigit())
    for n in (8, 6, 4):
        if len(digits) >= n and digits[:n] in policy.tax_master.hsn_gst_rate:
            return digits[:n], policy.tax_master.hsn_gst_rate[digits[:n]]
    return None


def price_tolerance(policy: Policy, po_price: Decimal) -> Decimal:
    """Allowed absolute difference per unit: the lower of pct-of-price and the per-line cap."""
    return min(po_price * policy.tolerances.price_pct / 100, policy.tolerances.price_abs_inr)
