"""Corroboration: compare Reader A (Qwen3-VL) with Reader B (Textract), field by field, and
assign each critical value a trust level (doc 02 §6):

- TRUSTED: found on the page (grounded) AND both readers agree (or, for a GSTIN, a valid
  checksum — the vendor master match is checked later).
- SUPPORTED: grounded, but Reader B didn't report it. Allowed for digital PDFs (the text layer
  is an exact, independent source); NOT enough for scans.
- DISPUTED: the readers disagree, or the value isn't on the page.

Caveat (documented): on scans, grounding uses Textract's OCR words, so "grounded" and "agreed"
both lean on Textract and aren't fully independent there.
"""

from decimal import Decimal
from typing import Any

from app.pipeline import matching
from app.pipeline.normalize import parse_date, parse_money, squash
from app.taxpacks import india

MONEY = {"subtotal", "total"}
CRITICAL = ("invoice_number", "invoice_date", "vendor_gstin", "subtotal", "total")


def same(name: str, a: str | None, b: str | None) -> bool:
    if a is None or b is None:
        return False
    if name in MONEY or name in {"quantity", "unit_price", "amount"}:
        x, y = parse_money(a), parse_money(b)
        return x is not None and y is not None and x == y
    if name in {"invoice_date", "due_date"}:
        da, db = parse_date(a), parse_date(b)
        return da is not None and da == db
    if name in {"vendor_gstin", "buyer_gstin"}:
        return india.normalize_gstin(a) == india.normalize_gstin(b)
    if name in {"vendor_name", "buyer_name"}:
        return matching.name_similarity(a, b) >= 0.9
    return squash(a) == squash(b)


def _readable(name: str, value: str) -> bool:
    """Whether Reader B's text is even the right kind of value for this field."""
    if name in MONEY:
        return parse_money(value) is not None
    if name in {"invoice_date", "due_date"}:
        return parse_date(value) is not None
    if name in {"vendor_gstin", "buyer_gstin"}:
        return len(india.normalize_gstin(value)) == 15
    return True


def _trust(name: str, f: dict[str, Any], digital: bool) -> str:
    a, b = f.get("value"), f.get("b_value")
    if not a:
        return "MISSING"
    if not f.get("grounded"):
        return "DISPUTED"
    if name == "vendor_gstin" and india.is_valid_gstin(a):
        return "TRUSTED" if (b is None or same(name, a, b)) else "DISPUTED"
    if b is None:
        return "SUPPORTED" if digital else "DISPUTED"
    return "TRUSTED" if same(name, a, b) else "DISPUTED"


def corroborate(facts: dict[str, Any], b: dict[str, Any]) -> dict[str, Any]:
    """Annotate facts in place with Reader B values, agreement and trust; return a summary."""
    digital = bool(facts.get("doc", {}).get("text_layer"))
    disputes: list[dict[str, Any]] = []

    for name, f in facts["fields"].items():
        bv = (b["fields"].get(name) or {}).get("value")
        if bv is not None and not _readable(name, bv):
            # Reader B paired a label with the wrong text (e.g. "Total" with the amount in words, or
            # the date with the invoice number). That's no reading, not a contradiction: B is silent.
            # Silence is safe: a scan still needs B to agree, a digital PDF its own text layer.
            f["b_unreadable"] = bv
            bv = None
        f["b_value"] = bv
        f["agree"] = same(name, f.get("value"), bv) if bv is not None else None
        f["trust"] = _trust(name, f, digital)
        if name in CRITICAL and f["trust"] == "DISPUTED" and f.get("value"):
            disputes.append(
                {"field": name, "a": f.get("value"), "b": bv, "grounded": f.get("grounded")}
            )

    # Lines: pair by position when counts match, otherwise by amount.
    b_lines = b.get("lines", [])
    for i, ln in enumerate(facts.get("lines", [])):
        partner: dict[str, Any] | None = None
        if len(b_lines) == len(facts["lines"]):
            partner = b_lines[i]
        else:
            amt = parse_money(ln["amount"]["value"])
            partner = next((bl for bl in b_lines if parse_money(bl.get("amount")) == amt), None)
        for key in ("quantity", "unit_price", "amount"):
            cell = ln[key]
            cell["b_value"] = (partner or {}).get(key)
            cell["agree"] = (
                same(key, cell.get("value"), cell["b_value"])
                if cell["b_value"] is not None
                else None
            )
            cell["trust"] = _trust(key, cell, digital)
            if cell["trust"] == "DISPUTED" and cell.get("value"):
                disputes.append(
                    {
                        "field": f"line {i + 1} {key.replace('_', ' ')}",
                        "a": cell.get("value"),
                        "b": cell["b_value"],
                        "grounded": cell.get("grounded"),
                    }
                )

    # Taxes: pair by position.
    b_taxes = b.get("taxes", [])
    for i, t in enumerate(facts.get("taxes", [])):
        cell = t["amount"]
        cell["b_value"] = b_taxes[i]["amount"] if i < len(b_taxes) else None
        cell["agree"] = (
            same("amount", cell.get("value"), cell["b_value"])
            if cell["b_value"] is not None
            else None
        )
        cell["trust"] = _trust("amount", cell, digital)
        if cell["trust"] == "DISPUTED" and cell.get("value"):
            disputes.append(
                {
                    "field": f"{t['type']['value']} amount",
                    "a": cell.get("value"),
                    "b": cell["b_value"],
                    "grounded": cell.get("grounded"),
                }
            )

    compared = [
        f for f in facts["fields"].values() if f.get("value") and f.get("b_value") is not None
    ]
    agreed = sum(1 for f in compared if f["agree"])
    return {
        "disputes": disputes,
        "agreed": agreed,
        "compared": len(compared),
        "b_total": str(parse_money((b["fields"].get("total") or {}).get("value")) or Decimal("0")),
    }
