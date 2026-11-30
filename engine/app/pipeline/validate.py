"""Validation: maths, dates, GST rules. All in code, all Decimal. The reader never does sums.

Each check returns pass | fail | skip with a plain-language detail and the fields it concerns.
"""

from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from typing import Any, Literal

from app.pipeline.normalize import parse_date, parse_int, parse_money
from app.taxpacks import india

Status = Literal["pass", "fail", "skip"]

LINE_TOL = Decimal("0.01")
TAX_TOL = Decimal("0.05")
TOTAL_TOL = Decimal("1.00")  # rupee round-off is common on Indian invoices


@dataclass
class Check:
    id: str
    label: str
    status: Status
    detail: str
    reason: str | None = None  # decision reason code when this check fails
    fields: list[str] = field(default_factory=list)


def inr(x: Decimal) -> str:
    sign = "-" if x < 0 else ""
    whole, frac = f"{abs(x):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts: list[str] = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        whole = ",".join([p for p in [head, *parts] if p] + [tail])
    return f"{sign}₹{whole}.{frac}"


def _v(facts: dict[str, Any], name: str) -> str | None:
    f = facts["fields"].get(name) or {}
    return f.get("value")


def run_checks(facts: dict[str, Any], company_gstin: str, today: date) -> list[dict[str, Any]]:
    checks: list[Check] = []
    add = checks.append

    # Required fields
    labels = {"invoice_number": "Invoice number", "invoice_date": "Invoice date", "total": "Total"}
    missing = [k for k in labels if not _v(facts, k)]
    add(
        Check(
            "required",
            "Required fields present",
            "fail" if missing else "pass",
            f"Missing: {', '.join(labels[k] for k in missing)}."
            if missing
            else "Invoice number, date and total are present.",
            "MISSING_FIELD" if missing else None,
            missing,
        )
    )

    # Date
    d = parse_date(_v(facts, "invoice_date"))
    if not _v(facts, "invoice_date"):
        add(
            Check(
                "date",
                "Invoice date is plausible",
                "skip",
                "No date to check.",
                fields=["invoice_date"],
            )
        )
    elif d is None:
        add(
            Check(
                "date",
                "Invoice date is plausible",
                "fail",
                f"Couldn't read '{_v(facts, 'invoice_date')}' as a date.",
                "DATE_INVALID",
                ["invoice_date"],
            )
        )
    elif d > today + timedelta(days=1):
        add(
            Check(
                "date",
                "Invoice date is plausible",
                "fail",
                f"{d:%d %b %Y} is in the future.",
                "DATE_IN_FUTURE",
                ["invoice_date"],
            )
        )
    elif d < today - timedelta(days=365):
        add(
            Check(
                "date",
                "Invoice date is plausible",
                "fail",
                f"{d:%d %b %Y} is more than a year old.",
                "DATE_STALE",
                ["invoice_date"],
            )
        )
    else:
        add(
            Check(
                "date",
                "Invoice date is plausible",
                "pass",
                f"Issued {d:%d %b %Y}.",
                fields=["invoice_date"],
            )
        )

    # GSTINs
    vg = _v(facts, "vendor_gstin")
    if not vg:
        add(
            Check(
                "vendor_gstin",
                "Vendor GSTIN is valid",
                "fail",
                "No vendor GSTIN on the invoice.",
                "TAX_ID_MISSING",
                ["vendor_gstin"],
            )
        )
    elif not india.is_valid_gstin(vg):
        add(
            Check(
                "vendor_gstin",
                "Vendor GSTIN is valid",
                "fail",
                f"{vg} fails the GSTIN format or checksum.",
                "TAX_ID_INVALID",
                ["vendor_gstin"],
            )
        )
    else:
        state = india.gstin_state(vg) or f"state {india.normalize_gstin(vg)[:2]}"
        add(
            Check(
                "vendor_gstin",
                "Vendor GSTIN is valid",
                "pass",
                f"{india.normalize_gstin(vg)} is valid (checksum OK, {state}).",
                fields=["vendor_gstin"],
            )
        )

    bg = _v(facts, "buyer_gstin")
    if bg and india.normalize_gstin(bg) != india.normalize_gstin(company_gstin):
        add(
            Check(
                "buyer",
                "Addressed to us",
                "fail",
                f"Billed to GSTIN {india.normalize_gstin(bg)}, not ours ({company_gstin}).",
                "NOT_ADDRESSED_TO_US",
                ["buyer_gstin"],
            )
        )
    else:
        add(
            Check(
                "buyer",
                "Addressed to us",
                "pass" if bg else "skip",
                f"Billed to our GSTIN {company_gstin}." if bg else "No buyer GSTIN printed.",
                fields=["buyer_gstin"],
            )
        )

    # Line arithmetic
    lines = facts.get("lines", [])
    bad_lines = []
    line_sum = Decimal("0")
    for i, ln in enumerate(lines, 1):
        qty, rate, amt = (
            parse_int(ln["quantity"]["value"]),
            parse_money(ln["unit_price"]["value"]),
            parse_money(ln["amount"]["value"]),
        )
        if amt is not None:
            line_sum += amt
        if (
            qty is not None
            and rate is not None
            and amt is not None
            and abs(qty * rate - amt) > LINE_TOL
        ):
            bad_lines.append(
                f"line {i}: {qty} × {inr(rate)} = {inr(qty * rate)}, printed {inr(amt)}"
            )
    if not lines:
        add(Check("lines", "Line items add up", "skip", "No line items read."))
    else:
        add(
            Check(
                "lines",
                "Line items add up",
                "fail" if bad_lines else "pass",
                "; ".join(bad_lines)
                if bad_lines
                else f"{len(lines)} lines: quantity × rate = amount on each.",
                "LINE_ARITHMETIC" if bad_lines else None,
                ["lines"],
            )
        )

    subtotal = parse_money(_v(facts, "subtotal"))
    if subtotal is not None and lines:
        diff = line_sum - subtotal
        ok = abs(diff) <= LINE_TOL * len(lines)
        add(
            Check(
                "subtotal",
                "Lines sum to the subtotal",
                "pass" if ok else "fail",
                f"Lines sum to {inr(line_sum)}; subtotal is {inr(subtotal)}."
                if ok
                else f"Lines sum to {inr(line_sum)} but the subtotal says {inr(subtotal)} ({inr(diff)} apart).",
                None if ok else "SUBTOTAL_MISMATCH",
                ["subtotal", "lines"],
            )
        )

    # Taxes: amounts and type
    taxes = facts.get("taxes", [])
    tax_sum = Decimal("0")
    bad_tax = []
    types = []
    for t in taxes:
        ttype = (t["type"]["value"] or "").upper()
        types.append(ttype)
        rate, amt = parse_money(t["rate_percent"]["value"]), parse_money(t["amount"]["value"])
        if amt is not None:
            tax_sum += amt
        if subtotal is not None and rate is not None and amt is not None:
            expected = (subtotal * rate / 100).quantize(Decimal("0.01"))
            if abs(expected - amt) > TAX_TOL:
                bad_tax.append(
                    f"{ttype} {rate}% of {inr(subtotal)} is {inr(expected)}, printed {inr(amt)}"
                )
    if taxes:
        add(
            Check(
                "tax_amounts",
                "Tax amounts are correct",
                "fail" if bad_tax else "pass",
                "; ".join(bad_tax) if bad_tax else "Each tax line equals its rate × subtotal.",
                "TAX_AMOUNT_MISMATCH" if bad_tax else None,
                ["taxes"],
            )
        )

    if vg and india.is_valid_gstin(vg) and taxes:
        intra = india.is_intra_state(vg, company_gstin)
        has_igst = any("IGST" in t for t in types)
        has_split = any("CGST" in t for t in types) and any(
            "SGST" in t or "UTGST" in t for t in types
        )
        vs = india.gstin_state(vg) or india.normalize_gstin(vg)[:2]
        us = india.gstin_state(company_gstin) or company_gstin[:2]
        if intra and has_split and not has_igst:
            add(
                Check(
                    "tax_type",
                    "Right GST type for the supply",
                    "pass",
                    f"Both parties in {us}: intra-state, so CGST + SGST is correct.",
                    fields=["taxes"],
                )
            )
        elif not intra and has_igst and not has_split:
            add(
                Check(
                    "tax_type",
                    "Right GST type for the supply",
                    "pass",
                    f"{vs} → {us} is inter-state, so IGST is correct.",
                    fields=["taxes"],
                )
            )
        else:
            need = "CGST + SGST" if intra else "IGST"
            got = " + ".join(types) or "no GST"
            add(
                Check(
                    "tax_type",
                    "Right GST type for the supply",
                    "fail",
                    f"Vendor in {vs}, we're in {us}: this supply needs {need}, but the invoice charges {got}.",
                    "TAX_TYPE_MISMATCH",
                    ["taxes", "vendor_gstin"],
                )
            )

    # Total
    total = parse_money(_v(facts, "total"))
    if total is not None and subtotal is not None:
        expected_total = subtotal + tax_sum
        diff = total - expected_total
        ok = abs(diff) <= TOTAL_TOL
        add(
            Check(
                "total",
                "Subtotal + tax = total",
                "pass" if ok else "fail",
                f"{inr(subtotal)} + {inr(tax_sum)} tax = {inr(expected_total)}, matching the total."
                if ok
                else f"{inr(subtotal)} + {inr(tax_sum)} tax = {inr(expected_total)}, but the invoice says {inr(total)} ({inr(abs(diff))} {'more' if diff > 0 else 'less'}).",
                None if ok else "TOTAL_MISMATCH",
                ["total", "subtotal", "taxes"],
            )
        )

    return [asdict(c) for c in checks]
