"""Scorecard (measured against ground truth) and dashboard (ROI) for the UI.

The scorecard compares the latest finished run of each demo invoice with the labelled ground
truth shipped in app/demo/ground_truth.json. It is a smoke test on self-rendered invoices, not
an accuracy claim, and says so in its payload.
"""

import contextlib
import json
import statistics
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any

from fastapi import APIRouter
from sqlalchemy import select

from app.config import get_settings
from app.db import session_scope
from app.models import Document, ReaderResult, Run
from app.pipeline import decide
from app.readers import textract

router = APIRouter(tags=["insights"])

TRUTH_PATH = Path(__file__).resolve().parents[1] / "demo" / "ground_truth.json"
HEADER = [
    "invoice_number",
    "invoice_date",
    "po_number",
    "vendor_gstin",
    "buyer_gstin",
    "subtotal",
    "total",
    "bank_account",
    "ifsc",
]
SYSTEM_ERRORS = {"SYSTEM_FAILSAFE", "SPEND_CAP_REACHED", "READER_UNAVAILABLE"}
RISK_REASONS = {
    "EINVOICE_QR_MISMATCH",
    "AMOUNT_IN_WORDS_MISMATCH",
    "TAX_RATE_MISMATCH",
    "SENDER_LOOKALIKE",
    "SENDER_NOT_ON_FILE",
    "DUPLICATE",
    "DUPLICATE_FILE",
    "POSSIBLE_DUPLICATE",
    "INVOICE_NUMBER_REUSED",
    "PO_OVER_BILLED",
    "QTY_OVER_RECEIVED",
    "PRICE_VARIANCE",
    "BANK_DETAILS_CHANGED",
    "BANK_CHANGE_NOTICE",
    "HIDDEN_TEXT",
    "VENDOR_BLOCKED",
    "VENDOR_NAME_MISMATCH",
    "TOTAL_MISMATCH",
    "TAX_AMOUNT_MISMATCH",
    "NEGATIVE_AMOUNT",
    "CURRENCY_MISMATCH",
    "PREVIOUSLY_REJECTED",
}

_PLAIN = {
    "NOT_A_PAYABLE_INVOICE": "Not a payable invoice",
    "READER_UNAVAILABLE": "Reader unavailable, try again",
    "SYSTEM_FAILSAFE": "Something failed, so it was held",
    "SPEND_CAP_REACHED": "Daily AI spend cap reached",
    "UNREADABLE_FILE": "File couldn't be opened",
}


def reason_label(code: str) -> str:
    """A reason code in plain words: the rule's headline without its "Held:" prefix."""
    rule = decide.RULES.get(code)
    if rule is None:
        return _PLAIN.get(code, code.replace("_", " ").capitalize())
    text = rule.headline.split(": ", 1)[-1]
    return text[:1].upper() + text[1:]


def _norm(v: object, numeric: bool) -> object:
    if v in (None, ""):
        return None
    s = str(v).strip()
    if numeric:
        try:
            return Decimal(s.replace(",", "").replace("₹", "").replace("INR", "").strip())
        except InvalidOperation:
            return s
    return s.upper().replace(" ", "")


def _fields(facts: dict[str, Any], truth: dict[str, Any]) -> tuple[int, int]:
    f, t = facts.get("fields", {}), truth["fields"]
    ok = tot = 0
    for k in HEADER:
        tot += 1
        ok += _norm((f.get(k) or {}).get("value"), k in {"subtotal", "total"}) == _norm(
            t[k], k in {"subtotal", "total"}
        )
    for gl, tl in zip(facts.get("lines", []), t["lines"], strict=False):
        for gk, tk in (("quantity", "qty"), ("unit_price", "rate"), ("amount", "amount")):
            tot += 1
            ok += _norm(gl[gk]["value"], True) == _norm(tl[tk], True)
    return ok, tot


def upper_bound_zero(n: int) -> float:
    """95% upper bound on a rate when 0 events were seen in n trials (exact Clopper-Pearson)."""
    return 1 - 0.05 ** (1 / n) if n else 1.0


def _read_cost(s: Any, sha: str) -> tuple[Decimal, int]:
    """What reading this file costs once with the CURRENT readers (Qwen at the configured model
    and prompt version, plus Textract), and the slower reader's latency. Older prompt versions'
    cached reads are ignored so the cost isn't double-counted."""
    st = get_settings()
    usd, lat = Decimal("0"), 0
    for r in s.scalars(select(ReaderResult).where(ReaderResult.sha256 == sha)):
        current = (
            r.reader == "qwen"
            and r.prompt_version == st.reader_a_prompt
            and r.model == st.reader_a_model
        ) or (r.reader == "textract" and r.prompt_version == textract.PARSER_VERSION)
        if not current:
            continue
        usd += Decimal(str(r.usage.get("usd", "0")))
        lat = max(lat, int(r.usage.get("latency_ms", 0)))
    return usd, lat


@router.get("/scorecard")
def scorecard() -> dict[str, Any]:
    truth = json.loads(TRUTH_PATH.read_text()) if TRUTH_PATH.exists() else []
    with session_scope() as s:
        rows = []
        for case in truth:
            # The system's own latest decision on a plain upload: a run decided with a reviewer's
            # answer (a chosen PO) is a human resolution, and mailbox runs have their own expected
            # results (eval/data/mailbox/expected.json), so neither is scored here.
            run = next(
                (
                    r
                    for r in s.scalars(
                        select(Run)
                        .join(Document, Run.document_id == Document.id)
                        .where(Document.filename == case["file"], Run.status == "done")
                        .order_by(Run.created_at.desc())
                    )
                    if not (r.facts or {}).get("po_override")
                    and not (r.facts or {}).get("second_approval")
                    and not (r.facts or {}).get("envelope")
                ),
                None,
            )
            if run is None:
                rows.append(
                    {
                        "file": case["file"],
                        "note": case["note"],
                        "expected": case["expected_decision"],
                        "run": None,
                    }
                )
                continue
            doc = s.get(Document, run.document_id)
            assert doc is not None
            ok, tot = _fields(run.facts, case)
            cost, lat = _read_cost(s, doc.sha256)
            system_error = bool(set(run.reasons or []) & SYSTEM_ERRORS)
            reasons_ok = all(r in (run.reasons or []) for r in case["expected_reasons"])
            rows.append(
                {
                    "file": case["file"],
                    "note": case["note"],
                    "expected": case["expected_decision"],
                    "expected_reasons": case["expected_reasons"],
                    "run": run.id,
                    "got": run.outcome,
                    "reasons": run.reasons,
                    "match": run.outcome == case["expected_decision"]
                    and reasons_ok
                    and not system_error,
                    "system_error": system_error,
                    "fields_ok": ok,
                    "fields_total": tot,
                    "read_cost_usd": str(cost),
                    "read_latency_ms": lat,
                }
            )

    done = [r for r in rows if r.get("run")]
    n = len(done)
    wrong_approvals = [r for r in done if r["got"] == "approve" and r["expected"] != "approve"]
    approvable = [r for r in done if r["expected"] == "approve"]
    touchless = [r for r in approvable if r["got"] == "approve"]
    unnecessary_holds = [r for r in approvable if r["got"] != "approve"]
    lats = sorted(r["read_latency_ms"] for r in done if r["read_latency_ms"])
    costs = [Decimal(r["read_cost_usd"]) for r in done]
    return {
        "label": "Smoke test on self-rendered, self-labelled invoices. Not an accuracy claim.",
        "evaluated": n,
        "total_cases": len(rows),
        "decisions_matched": sum(r["match"] for r in done),
        "system_errors": sum(r["system_error"] for r in done),
        "wrong_approvals": len(wrong_approvals),
        "wrong_approval_upper_bound_95": round(upper_bound_zero(n), 3)
        if not wrong_approvals
        else None,
        "touchless_on_approvable": f"{len(touchless)}/{len(approvable)}",
        "unnecessary_holds": len(unnecessary_holds),
        "fields": f"{sum(r['fields_ok'] for r in done)}/{sum(r['fields_total'] for r in done)}",
        "cost_per_invoice_usd": str((sum(costs, Decimal("0")) / n).quantize(Decimal("0.0001")))
        if n
        else None,
        "cost_basis": "Qwen3-VL at third-party list prices ($0.53/$2.66 per M tokens) + Textract list price $0.01/page; not verified against AWS billing",
        "read_latency_p50_ms": lats[len(lats) // 2] if lats else None,
        "failed_reads": sum(r["system_error"] for r in done),
        "latency_note": "Latency covers successful reads only; failed reads are counted separately.",
        "read_latency_p95_ms": lats[min(len(lats) - 1, round(0.95 * (len(lats) - 1)))]
        if lats
        else None,
        "rows": rows,
    }


@router.get("/dashboard")
def dashboard() -> dict[str, Any]:
    """Operational view over the latest run per document."""
    with session_scope() as s:
        latest: dict[str, Run] = {}
        for run in s.scalars(select(Run).where(Run.status == "done").order_by(Run.created_at)):
            latest[run.document_id] = run
        runs = list(latest.values())
        by_reason: dict[str, int] = {}
        protected = Decimal("0")
        for r in runs:
            for code in r.reasons or []:
                by_reason[code] = by_reason.get(code, 0) + 1
            if r.outcome in {"hold", "reject"} and set(r.reasons or []) & RISK_REASONS:
                total = (r.facts.get("fields", {}).get("total") or {}).get("value")
                with contextlib.suppress(InvalidOperation):
                    protected += Decimal(str(total).replace(",", "")) if total else Decimal("0")
        costs = []
        latencies = []  # a cached replay counts with the time its original fresh read took
        for r in runs:
            doc = s.get(Document, r.document_id)
            if doc:
                usd, read_ms = _read_cost(s, doc.sha256)
                costs.append(usd)
                if r.outcome:
                    ms = r.latency_ms if r.latency_ms > 1000 else read_ms
                    if ms:
                        latencies.append(ms)
        decided = [r for r in runs if r.outcome]
        approved = [r for r in decided if r.outcome == "approve"]
        held = [r for r in decided if r.outcome == "hold"]
        rejected = [r for r in decided if r.outcome == "reject"]
        return {
            "invoices": len(decided),
            "approved": len(approved),
            "held": len(held),
            "rejected": len(rejected),
            "routed": len([r for r in decided if r.outcome == "route"]),
            "money_held_for_risk_inr": str(protected),
            "money_note": "Total value of seeded risky demo invoices that were held or rejected; not real savings.",
            "holds_by_reason": dict(sorted(by_reason.items(), key=lambda kv: -kv[1])),
            "reason_labels": {code: reason_label(code) for code in by_reason},
            "recent": [
                {
                    "id": r.id,
                    "created_at": r.created_at.isoformat(),
                    "outcome": r.outcome,
                    "invoice_number": (r.facts.get("fields", {}).get("invoice_number") or {}).get(
                        "value"
                    ),
                    "vendor_name": (r.facts.get("fields", {}).get("vendor_name") or {}).get(
                        "value"
                    ),
                    "total": (r.facts.get("fields", {}).get("total") or {}).get("value"),
                    "headline": (r.facts.get("decision") or {}).get("headline"),
                    "rerun": bool(r.rerun_of),
                }
                for r in s.scalars(
                    select(Run)
                    .where(Run.status == "done")
                    .order_by(Run.created_at.desc())
                    .limit(12)
                )
            ],
            "avg_cost_per_invoice_usd": str(
                (sum(costs, Decimal("0")) / len(costs)).quantize(Decimal("0.0001"))
            )
            if costs
            else "0",
            "median_decision_seconds": round(statistics.median(latencies) / 1000, 1)
            if latencies
            else None,
        }
