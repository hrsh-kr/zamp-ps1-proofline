"""S2 checks against the systems of record: vendor, duplicate + bank screen, PO match, posting.

Each function returns plain dicts that go into `facts` (shown in the UI and replayable) and a
list of findings (reason codes) that the decision rules consume.
"""

import re
import threading
from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app.master import (
    LedgerEntry,
    POLine,
    PostedInvoice,
    PurchaseOrder,
    ReceiptLine,
    RejectedInvoice,
    Vendor,
    VendorBankAccount,
)
from app.pipeline import matching, normalize
from app.pipeline.normalize import parse_date, parse_int, parse_money
from app.policy import Policy, price_tolerance
from app.taxpacks import india

# Process-wide guard around the whole post transaction (callers hold it across commit).
# Postgres additionally takes per-PO advisory locks, so several engine processes stay safe.
POST_LOCK = threading.Lock()

BANK_NOTICE = re.compile(
    r"\b(new|updated|changed?|revised)\s+bank\s+(account|details|a/c)"
    r"|\b(new|updated|changed?|revised)\s+a/c\s+(no|number|details)"
    r"|\bplease\s+update\s+(our|the)\s+bank"
    r"|\bbank\s+(details|account)\s+(have|has)\s+(been\s+)?changed",
    re.I,
)


SAME_GOODS_OTHER_PO_DAYS = 7  # same lines and total on another PO within this: possible duplicate


def _value(facts: dict[str, Any], name: str) -> str | None:
    return (facts["fields"].get(name) or {}).get("value")


def _grounded(facts: dict[str, Any], name: str) -> bool:
    return bool((facts["fields"].get(name) or {}).get("grounded"))


def invoice_lines(facts: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for i, ln in enumerate(facts.get("lines", []), 1):
        out.append(
            {
                "index": i,
                "description": ln["description"]["value"] or "",
                "hsn": ln["hsn"]["value"],
                "qty": parse_int(ln["quantity"]["value"]),
                "unit_price": parse_money(ln["unit_price"]["value"]),
                "amount": parse_money(ln["amount"]["value"]),
            }
        )
    return out


# --- vendor --------------------------------------------------------------------------------


def resolve_vendor(session: Session, facts: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    gstin = _value(facts, "vendor_gstin")
    name = _value(facts, "vendor_name") or ""
    findings: list[str] = []
    vendor = None
    if gstin:
        vendor = session.scalar(select(Vendor).where(Vendor.gstin == india.normalize_gstin(gstin)))
    if vendor is None:
        best, best_sim = None, 0.0
        for v in session.scalars(select(Vendor)):
            sim = matching.name_similarity(name, v.name)
            if sim > best_sim:
                best, best_sim = v, sim
        if best is not None and best_sim >= 0.85:
            return (
                {
                    "status": "tax_id_mismatch",
                    "id": best.id,
                    "name": best.name,
                    "master_gstin": best.gstin,
                    "printed_gstin": gstin,
                    "detail": f"Name matches {best.name} ({best_sim:.0%}), but the GSTIN on the invoice "
                    f"({gstin or 'none'}) isn't the one on file ({best.gstin}).",
                },
                ["VENDOR_TAX_ID_MISMATCH"],
            )
        return (
            {
                "status": "unknown",
                "printed_gstin": gstin,
                "printed_name": name,
                "detail": "No vendor in the master has this GSTIN or a matching name.",
            },
            ["UNKNOWN_VENDOR"],
        )

    sim = matching.name_similarity(name, vendor.name) if name else 1.0
    info: dict[str, Any] = {
        "status": "resolved",
        "id": vendor.id,
        "name": vendor.name,
        "gstin": vendor.gstin,
        "vendor_status": vendor.status,
        "name_similarity": round(sim, 2),
        "detail": f"GSTIN matches {vendor.name} in the vendor master.",
    }
    if name and sim < 0.6:
        findings.append("VENDOR_NAME_MISMATCH")
        info["detail"] = (
            f"GSTIN belongs to {vendor.name}, but the invoice is printed as '{name}' "
            f"({sim:.0%} similar). Possible impersonation using a real GSTIN."
        )
    if vendor.status == "blocked":
        # Reject only on a trusted value; a misread GSTIN that collides with a blocked vendor holds.
        findings.append(
            "VENDOR_BLOCKED" if _grounded(facts, "vendor_gstin") else "VENDOR_NOT_ACTIVE"
        )
    elif vendor.status != "approved":
        findings.append("VENDOR_NOT_ACTIVE")
    return info, findings


# --- duplicate + bank screen -----------------------------------------------------------------


def screen(
    session: Session,
    facts: dict[str, Any],
    vendor_id: str | None,
    document_id: str,
    is_rerun: bool,
    policy: Policy,
    full_text: str,
) -> tuple[dict[str, Any], dict[str, Any], list[str]]:
    findings: list[str] = []
    dup: dict[str, Any] = {"verdict": "none", "candidates": []}

    # Same bytes already posted: the file itself is a resubmission.
    if not is_rerun:
        same_file = session.scalar(
            select(PostedInvoice).where(PostedInvoice.document_id == document_id)
        )
        if same_file is not None:
            dup = {
                "verdict": "same_file",
                "candidates": [_cand(same_file, 1.0, ["identical file"])],
            }
            findings.append("DUPLICATE_FILE")

    number = _value(facts, "invoice_number") or ""
    total = parse_money(_value(facts, "total"))
    inv_date = parse_date(_value(facts, "invoice_date")) or date.fromisoformat(facts["as_of"])
    po = _value(facts, "po_number")
    fp = matching.fingerprint([(ln["qty"], ln["unit_price"]) for ln in invoice_lines(facts)])
    trusted_keys = all(_grounded(facts, k) for k in ("invoice_number", "total", "vendor_gstin"))

    if vendor_id and not findings:
        q = select(PostedInvoice).where(PostedInvoice.vendor_id == vendor_id)
        if is_rerun:
            q = q.where(
                (PostedInvoice.document_id != document_id) | PostedInvoice.document_id.is_(None)
            )
        cands = []
        for p in session.scalars(q):
            gap = abs((inv_date - p.invoice_date).days)
            if gap > policy.duplicates.window_days:
                continue
            if matching.norm_invoice_number(p.invoice_number) == matching.norm_invoice_number(
                number
            ):
                same_amount = total is not None and p.total == total
                verdict = "exact" if same_amount else "number_reused"
                cands.append(
                    _cand(
                        p,
                        1.0,
                        [
                            "same invoice number",
                            "same amount" if same_amount else "different amount",
                        ],
                        gap,
                    )
                )
                dup = {"verdict": verdict, "candidates": cands, "trusted": trusted_keys}
                findings.append("DUPLICATE" if same_amount else "INVOICE_NUMBER_REUSED")
                break
            # A different explicit PO usually means a separate purchase (a repeat order bills the
            # same lines again). Not when the same lines and total come within a week: the same
            # goods quoted against another open PO is how a double payment gets through.
            other_po = bool(
                po
                and p.po_number
                and matching.norm_invoice_number(po) != matching.norm_invoice_number(p.po_number)
            )
            if other_po and not (
                total is not None
                and p.total == total
                and fp
                and p.line_fingerprint == fp
                and gap <= SAME_GOODS_OTHER_PO_DAYS
            ):
                continue
            signals, score = (["a different PO quoted"] if other_po else []), 0.0
            if total is not None and p.total == total:
                score += 0.4
                signals.append("same total")
            if fp and p.line_fingerprint == fp:
                score += 0.35
                signals.append("same lines (qty × price)")
            if matching.number_similarity(number, p.invoice_number) >= 0.6:
                score += 0.15
                signals.append("similar invoice number")
            date_part = 0.1 * max(0.0, 1 - gap / policy.duplicates.window_days)
            score += date_part
            signals.append(f"{gap} days apart")
            if score >= policy.duplicates.possible_threshold:
                cands.append(_cand(p, round(score, 2), signals, gap))
        if cands and dup["verdict"] == "none":
            cands.sort(key=lambda c: -c["score"])
            dup = {"verdict": "possible", "candidates": cands[:3]}
            findings.append("POSSIBLE_DUPLICATE")

    bank = _bank(session, facts, vendor_id, full_text)
    findings += bank.pop("findings")
    return dup, bank, findings


def _cand(
    p: PostedInvoice, score: float, signals: list[str], gap: int | None = None
) -> dict[str, Any]:
    return {
        "invoice_number": p.invoice_number,
        "invoice_date": p.invoice_date.isoformat(),
        "po_number": p.po_number,
        "total": str(p.total),
        "source": p.source,
        "paid_on": p.paid_on.isoformat() if p.paid_on else None,
        "run_id": p.run_id,
        "score": score,
        "signals": signals,
        "days_apart": gap,
    }


def _digits(s: str | None) -> str:
    return re.sub(r"[^0-9A-Za-z]", "", s or "").upper()


def _bank(
    session: Session, facts: dict[str, Any], vendor_id: str | None, full_text: str
) -> dict[str, Any]:
    account, ifsc = _value(facts, "bank_account"), _value(facts, "ifsc")
    notice = BANK_NOTICE.search(full_text or "")
    out: dict[str, Any] = {
        "status": "absent",
        "findings": [],
        "notice": notice.group(0) if notice else None,
    }
    if notice:
        out["findings"].append("BANK_CHANGE_NOTICE")
    if not (account or ifsc) or not vendor_id:
        out["detail"] = "No bank details printed; payment would go to the verified account on file."
        return out
    on_file = list(
        session.scalars(
            select(VendorBankAccount).where(
                VendorBankAccount.vendor_id == vendor_id, VendorBankAccount.verified.is_(True)
            )
        )
    )

    def matches(b: VendorBankAccount) -> bool:
        # Every printed field must match; one mismatch is enough to fail.
        return (not account or _digits(account) == _digits(b.account)) and (
            not ifsc or _digits(ifsc) == _digits(b.ifsc)
        )

    if any(matches(b) for b in on_file):
        out.update(status="match", detail="Account and IFSC match a verified account on file.")
        return out
    reliable = (not account or _grounded(facts, "bank_account")) and (
        not ifsc or _grounded(facts, "ifsc")
    )
    masked = f"•••• {_digits(account)[-4:]}" if account else "—"
    if reliable:
        out.update(
            status="changed",
            detail=f"Invoice asks for payment to account {masked} / IFSC {ifsc or '—'}, which is not a "
            "verified account for this vendor.",
        )
        out["findings"].append("BANK_DETAILS_CHANGED")
    else:
        out.update(
            status="unverified",
            detail="Bank details were read but couldn't be confirmed on the page, and they don't match "
            "the account on file.",
        )
        out["findings"].append("BANK_DETAILS_UNVERIFIED")
    return out


# --- PO match ------------------------------------------------------------------------------


def _billed(session: Session, po_line_id: int, exclude_document: str | None) -> int:
    q = (
        select(func.coalesce(func.sum(LedgerEntry.qty), 0))
        .join(PostedInvoice, PostedInvoice.id == LedgerEntry.posted_invoice_id)
        .where(LedgerEntry.po_line_id == po_line_id)
    )
    if exclude_document:
        q = q.where(
            (PostedInvoice.document_id != exclude_document) | PostedInvoice.document_id.is_(None)
        )
    return int(session.scalar(q) or 0)


def _received(session: Session, po_line_id: int) -> int:
    return int(
        session.scalar(
            select(func.coalesce(func.sum(ReceiptLine.qty), 0)).where(
                ReceiptLine.po_line_id == po_line_id
            )
        )
        or 0
    )


def _evaluate(
    session: Session,
    po: PurchaseOrder,
    lines: list[dict[str, Any]],
    policy: Policy,
    exclude: str | None,
) -> dict[str, Any]:
    po_lines = list(
        session.scalars(
            select(POLine).where(POLine.po_number == po.number).order_by(POLine.line_no)
        )
    )
    cost = [
        [
            matching.line_cost(
                ln["description"],
                ln["hsn"],
                ln["unit_price"],
                pl.description,
                pl.hsn,
                pl.unit_price,
            )
            for pl in po_lines
        ]
        for ln in lines
    ]
    assignment = matching.assign(cost)
    rows, issues = [], []
    charges: list[dict[str, Any]] = []  # freight-type lines that match no PO line (capped below)
    for ln, col in zip(lines, assignment, strict=True):
        if (
            col is None
            and matching.is_charge_description(ln["description"])
            and ln["amount"] is not None
            and ln["amount"] > 0
            and policy.matching.extra_charge_max_pct > 0
        ):
            charges.append(ln)
            continue
        if col is None:
            rows.append(
                {"invoice_line": ln["index"], "description": ln["description"], "matched": False}
            )
            issues.append(
                {
                    "reason": "UNMATCHED_LINE",
                    "detail": f"Line {ln['index']} ('{ln['description']}') matches no line on {po.number}.",
                }
            )
            continue
        pl = po_lines[col]
        if ln["qty"] is None or ln["unit_price"] is None:
            missing = "quantity" if ln["qty"] is None else "unit price"
            rows.append(
                {"invoice_line": ln["index"], "description": ln["description"], "matched": False}
            )
            issues.append(
                {
                    "reason": "LINE_VALUE_MISSING",
                    "detail": f"Line {ln['index']}'s {missing} couldn't be read, so it can't be checked against {po.number}.",
                }
            )
            continue
        if ln["qty"] <= 0:
            rows.append(
                {"invoice_line": ln["index"], "description": ln["description"], "matched": False}
            )
            issues.append(
                {
                    "reason": "NEGATIVE_AMOUNT",
                    "detail": f"Line {ln['index']} bills a quantity of {ln['qty']}; only positive quantities are billed against {po.number}.",
                }
            )
            continue
        billed = _billed(session, pl.id, exclude)
        received = _received(session, pl.id)
        qty = ln["qty"]
        tol = price_tolerance(policy, pl.unit_price)
        diff = ln["unit_price"] - pl.unit_price
        row = {
            "invoice_line": ln["index"],
            "description": ln["description"],
            "matched": True,
            "po_line_id": pl.id,
            "po_line_no": pl.line_no,
            "po_description": pl.description,
            "ordered": pl.qty,
            "received": received,
            "billed_by_others": billed,
            "this_qty": qty,
            "remaining_before": pl.qty - billed,
            "remaining_after": pl.qty - billed - qty,
            "po_price": str(pl.unit_price),
            "invoice_price": str(ln["unit_price"]) if ln["unit_price"] is not None else None,
            "price_diff": str(diff),
            "price_tolerance": str(tol.quantize(Decimal("0.01"))),
            "amount": str(ln["amount"]) if ln["amount"] is not None else None,
        }
        rows.append(row)
        if abs(diff) > tol:
            issues.append(
                {
                    "reason": "PRICE_VARIANCE",
                    "detail": f"Line {ln['index']}: ₹{ln['unit_price']} vs PO ₹{pl.unit_price}, beyond the ₹{tol:.2f} tolerance.",
                }
            )
        if qty > pl.qty - billed:
            issues.append(
                {
                    "reason": "PO_OVER_BILLED",
                    "detail": f"{po.number} line {pl.line_no} ordered {pl.qty}; {billed} already billed on other invoices; this invoice bills {qty} more ({billed + qty} of {pl.qty}).",
                }
            )
        elif policy.matching.three_way and qty > received - billed:
            issues.append(
                {
                    "reason": "QTY_OVER_RECEIVED",
                    "detail": f"{po.number} line {pl.line_no}: {received} received, {billed} already billed; this invoice bills {qty}.",
                }
            )
    if charges:
        goods = sum(
            (
                ln["amount"]
                for ln, col in zip(lines, assignment, strict=True)
                if col is not None and ln["amount"] is not None
            ),
            Decimal("0"),
        )
        extra = sum((ln["amount"] for ln in charges), Decimal("0"))
        limit = policy.matching.extra_charge_max_pct
        cap = goods * limit / 100
        if extra > cap:
            names = ", ".join(f"line {ln['index']} ('{ln['description']}')" for ln in charges)
            share = f"{extra / goods * 100:.1f}% of the goods" if goods else "with no goods matched"
            for ln in charges:
                rows.append(
                    {
                        "invoice_line": ln["index"],
                        "description": ln["description"],
                        "matched": False,
                    }
                )
            issues.append(
                {
                    "reason": "UNMATCHED_LINE",
                    "detail": f"{names} charge ₹{extra:.2f} that isn't on {po.number}: {share}, over the {limit}% policy limit (₹{cap:.2f}).",
                }
            )
    return {
        "rows": rows,
        "issues": issues,
        "fits": not issues,
        "charges": [
            {
                "invoice_line": ln["index"],
                "description": ln["description"],
                "amount": str(ln["amount"]),
            }
            for ln in charges
        ],
    }


def rejected_before(
    session: Session, facts: dict[str, Any], document_id: str
) -> dict[str, Any] | None:
    """A reviewer's earlier rejection of this file, or of this invoice (vendor GSTIN + number)."""
    gstin = india.normalize_gstin(_value(facts, "vendor_gstin") or "")
    norm = matching.norm_invoice_number(_value(facts, "invoice_number") or "")
    cond = RejectedInvoice.document_id == document_id
    if gstin and norm:
        cond = cond | (
            (RejectedInvoice.vendor_gstin == gstin) & (RejectedInvoice.invoice_number_norm == norm)
        )
    row = session.scalar(select(RejectedInvoice).where(cond).order_by(RejectedInvoice.id.desc()))
    if row is None:
        return None
    return {
        "reviewer": row.reviewer,
        "reason": row.reason,
        "at": row.at.isoformat(),
        "invoice_number": row.invoice_number,
        "run_id": row.run_id,
    }


def check_currency(
    session: Session, facts: dict[str, Any], po_number: str, page_text: str = ""
) -> tuple[dict[str, Any], list[str]]:
    """The invoice's currency against the PO's. Read from the currency field, else from a
    foreign mark printed in the total or subtotal ("$1,250.00"), else from the page text."""
    po = session.scalar(select(PurchaseOrder).where(PurchaseOrder.number == po_number))
    expected = (po.currency if po else "INR").upper()
    field = facts["fields"].get("currency") or {}
    seen: list[tuple[str, str]] = []  # (currency, where it was read)
    if normalize.norm_currency(field.get("value")):
        seen.append(
            (
                str(normalize.norm_currency(field.get("value"))),
                "the currency printed on the invoice",
            )
        )
    for key in ("total", "subtotal"):
        f = facts["fields"].get(key) or {}
        mark = normalize.currency_in_amount(f.get("source_text")) or normalize.currency_in_amount(
            f.get("value")
        )
        if mark:
            seen.append((mark, f"the {key} as printed"))
    if not seen and normalize.currency_in_amount(page_text):
        seen.append((str(normalize.currency_in_amount(page_text)), "a currency mark on the page"))
    # Any reading that differs from the PO holds: a reader defaulting to INR mustn't hide a "$".
    found, basis = next(((c, w) for c, w in seen if c != expected), seen[0] if seen else (None, ""))
    if found is None:
        return {
            "status": "assumed",
            "expected": expected,
            "detail": f"No currency printed; amounts are taken in the PO's currency ({expected}).",
        }, []
    if found != expected:
        return {
            "status": "mismatch",
            "expected": expected,
            "found": found,
            "detail": f"the invoice is in {found} ({basis}) but {po_number} is in {expected}.",
        }, ["CURRENCY_MISMATCH"]
    return {
        "status": "match",
        "expected": expected,
        "found": found,
        "detail": f"{found}, as on {po_number}.",
    }, []


def match_po(
    session: Session,
    facts: dict[str, Any],
    vendor_id: str | None,
    policy: Policy,
    exclude: str | None,
    chosen: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], list[str]]:
    """`chosen` is a reviewer's answer to "which PO?" for an invoice with no PO printed. It is
    used only if that PO is still one of the open POs the invoice fits completely; it never
    overrides a printed PO and never skips a line check."""
    lines = invoice_lines(facts)
    printed = _value(facts, "po_number")
    if not vendor_id:
        return {"status": "skipped", "detail": "Vendor unknown, so no PO can be matched."}, []

    if printed:
        po = session.scalar(
            select(PurchaseOrder).where(func.upper(PurchaseOrder.number) == printed.strip().upper())
        )
        if po is None:
            return {
                "status": "not_found",
                "printed": printed,
                "detail": f"{printed} is not a PO in the system.",
            }, ["PO_NOT_FOUND"]
        if po.vendor_id != vendor_id:
            return {
                "status": "vendor_mismatch",
                "printed": printed,
                "detail": f"{printed} belongs to a different vendor.",
            }, ["PO_VENDOR_MISMATCH"]
        if po.status != "open":
            return {"status": "closed", "printed": printed, "detail": f"{printed} is closed."}, [
                "PO_CLOSED"
            ]
        ev = _evaluate(session, po, lines, policy, exclude)
        findings = sorted({i["reason"] for i in ev["issues"]})
        matched = sum(1 for r in ev["rows"] if r["matched"])
        goods_lines = len(lines) - len(ev["charges"])
        if goods_lines and matched * 2 < goods_lines:
            findings.append("PO_LINES_MISMATCH")
        return {
            "status": "matched" if not findings else "issues",
            "po": po.number,
            "basis": "printed on the invoice",
            **ev,
        }, findings

    # No PO printed: find open POs for this vendor that the invoice fits completely.
    fits = []
    for po in session.scalars(
        select(PurchaseOrder).where(
            PurchaseOrder.vendor_id == vendor_id, PurchaseOrder.status == "open"
        )
    ):
        ev = _evaluate(session, po, lines, policy, exclude)
        if ev["fits"]:
            remaining = sum(
                (
                    Decimal(r["po_price"]) * r["remaining_before"]
                    for r in ev["rows"]
                    if r["matched"]
                ),
                Decimal("0"),
            )
            fits.append((po, ev, remaining))
    if chosen:
        pick = [f for f in fits if f[0].number == chosen.get("po")]
        if pick:
            po, ev, _ = pick[0]
            return {
                "status": "matched",
                "po": po.number,
                "basis": "chosen by a reviewer",
                "chosen_by_reviewer": True,
                **ev,
            }, []
    if not fits:
        return {
            "status": "not_found",
            "detail": "No PO was printed and no open PO for this vendor fits every line.",
        }, ["PO_NOT_FOUND"]
    if len(fits) > 1:
        out: dict[str, Any] = {
            "status": "ambiguous",
            "candidates": [{"po": po.number, "remaining_value": str(rem)} for po, _, rem in fits],
            "detail": "No PO was printed and more than one open PO fits.",
        }
        if chosen:
            out["override_not_applied"] = f"{chosen.get('po')} no longer fits every line."
        return out, ["AMBIGUOUS_PO"]
    po, ev, _ = fits[0]
    findings = [] if policy.matching.allow_inferred_po else ["INFERRED_PO_NOT_ALLOWED"]
    return {
        "status": "matched",
        "po": po.number,
        "basis": "inferred: the only open PO that fits",
        **ev,
    }, findings


# --- posting -------------------------------------------------------------------------------


def post(
    session: Session,
    facts: dict[str, Any],
    vendor_id: str,
    document_id: str,
    run_id: str,
    exclude: str | None,
) -> dict[str, Any]:
    """Commit an approved invoice to the ledger, exactly once.

    The caller holds POST_LOCK across the transaction; on Postgres, per-PO advisory locks (sorted)
    are taken too. Under those locks the PO balance is re-read. If another invoice consumed it since matching, nothing is posted and
    the caller holds the invoice instead.
    """
    rows = [r for r in facts.get("match", {}).get("rows", []) if r.get("matched")]
    po_numbers = sorted({facts["match"]["po"]} if facts.get("match", {}).get("po") else set())
    number = _value(facts, "invoice_number") or ""
    norm = matching.norm_invoice_number(number)
    dialect = session.get_bind().dialect.name

    if dialect == "postgresql":
        for po in po_numbers:  # sorted, so two invoices spanning the same POs can't deadlock
            session.execute(text("select pg_advisory_xact_lock(hashtext(:k))"), {"k": f"po:{po}"})
    existing = session.scalar(
        select(PostedInvoice).where(
            PostedInvoice.vendor_id == vendor_id, PostedInvoice.invoice_number_norm == norm
        )
    )
    if existing is not None:
        if existing.document_id == document_id:
            return {"posted": True, "idempotent": True, "posted_invoice_id": existing.id}
        return {
            "posted": False,
            "reason": "DUPLICATE",
            "detail": f"{number} is already posted for this vendor.",
        }

    total = parse_money(_value(facts, "total"))
    if any(r["this_qty"] <= 0 for r in rows) or total is None or total <= 0:
        return {
            "posted": False,
            "reason": "NEGATIVE_AMOUNT",
            "detail": "A quantity or the total isn't positive, so nothing is posted.",
        }
    for r in rows:
        billed_now = _billed(session, r["po_line_id"], exclude)
        if r["this_qty"] > r["ordered"] - billed_now:
            return {
                "posted": False,
                "reason": "PO_OVER_BILLED",
                "detail": f"While this invoice was being checked, another invoice consumed {facts['match']['po']} "
                f"line {r['po_line_no']}: {billed_now} of {r['ordered']} are now billed.",
            }

    lines = invoice_lines(facts)
    posted = PostedInvoice(
        vendor_id=vendor_id,
        invoice_number=number,
        invoice_number_norm=norm,
        invoice_date=parse_date(_value(facts, "invoice_date"))
        or date.fromisoformat(facts["as_of"]),
        po_number=facts["match"].get("po"),
        subtotal=parse_money(_value(facts, "subtotal")) or Decimal("0"),
        total=parse_money(_value(facts, "total")) or Decimal("0"),
        line_fingerprint=matching.fingerprint([(ln["qty"], ln["unit_price"]) for ln in lines]),
        source="proofline",
        document_id=document_id,
        run_id=run_id,
    )
    session.add(posted)
    session.flush()
    for r in rows:
        session.add(
            LedgerEntry(
                po_line_id=r["po_line_id"],
                posted_invoice_id=posted.id,
                qty=r["this_qty"],
                amount=Decimal(r["amount"] or "0"),
            )
        )
    session.flush()
    return {"posted": True, "idempotent": False, "posted_invoice_id": posted.id}
