"""Versioned policy. The active version is the highest in the `policies` table; the packaged
default.yaml seeds version 1. Decisions store the version they were made under."""

from datetime import date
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


class Matching(BaseModel):
    three_way: bool = True
    allow_inferred_po: bool = True
    # Freight, packing and similar lines that aren't on the PO are accepted up to this percent of the
    # goods billed on the invoice. 0 holds every line that isn't on the PO.
    extra_charge_max_pct: Decimal = Field(default=Decimal("0"), ge=0)


class Duplicates(BaseModel):
    window_days: int = Field(ge=1)
    possible_threshold: float = Field(gt=0, le=1)


class Approvals(BaseModel):
    second_approver_over_inr: Decimal = Field(ge=0)


class RatePeriod(BaseModel):
    model_config = {"populate_by_name": True}
    from_: date = Field(alias="from")
    rate: Decimal = Field(ge=0)


class TaxMaster(BaseModel):
    # GST rate (percent) the buyer's tax master expects for each HSN it buys: one rate, or rate
    # periods ("from" a date) when the rate changed. Not listed: not checked.
    hsn_gst_rate: dict[str, Decimal | list[RatePeriod]] = Field(default_factory=dict)
    # An invoice at several GST rates whose HSNs aren't all listed: approve it when its own tax rows
    # are consistent (each rate's tax = rate x some set of its lines), instead of holding it as
    # TAX_NOT_VERIFIABLE. The rates are then unchecked, as for any unlisted HSN. False holds them.
    accept_consistent_unlisted: bool = False


class Policy(BaseModel):
    tolerances: Tolerances
    matching: Matching
    duplicates: Duplicates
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


def expected_gst_rate(
    policy: Policy, hsn: str | None, on: date | None = None
) -> tuple[str, Decimal] | None:
    """The tax master's rate for an HSN on a date (the invoice's), matching the longest listed
    prefix (8, 6 or 4 digits). Rates change: GST's 22 Sep 2025 rationalisation moved many items."""
    digits = "".join(ch for ch in (hsn or "") if ch.isdigit())
    for n in (8, 6, 4):
        if len(digits) >= n and digits[:n] in policy.tax_master.hsn_gst_rate:
            entry = policy.tax_master.hsn_gst_rate[digits[:n]]
            if isinstance(entry, Decimal):
                return digits[:n], entry
            periods = sorted(entry, key=lambda p: p.from_)
            current = [p for p in periods if on is None or p.from_ <= on]
            return (digits[:n], current[-1].rate) if current else None
    return None


def price_tolerance(policy: Policy, po_price: Decimal) -> Decimal:
    """Allowed absolute difference per unit: the lower of pct-of-price and the per-line cap."""
    return min(po_price * policy.tolerances.price_pct / 100, policy.tolerances.price_abs_inr)
