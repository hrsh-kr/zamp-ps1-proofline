"""In-process orchestrator: runs the stage list for one run, emitting an event per stage.

Every failure path ends in HOLD (fail-safe). n8n (slice S6) will call the same stages.
"""

import logging
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from botocore.exceptions import BotoCoreError, ClientError, ReadTimeoutError
from PIL import Image
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app import events
from app import policy as policy_mod
from app.config import get_settings
from app.db import session_scope
from app.models import Document, ReaderResult, Run
from app.pipeline import agree, classify, decide, ground, ledger, sender, validate
from app.pipeline.normalize import parse_date, parse_money, squash
from app.pipeline.schema import HEADER_FIELDS, Extraction
from app.pipeline.textlayer import TextLayer, read_text_layer
from app.readers import qwen, textract
from app.spend import SpendCapReached, SpendGuard
from app.storage import document_path, page_count, page_png, save_document
from app.taxpacks import einvoice

log = logging.getLogger("proofline.runner")

NUMERIC_FIELDS = {"subtotal", "total"}

# Order shown in the live run view. Keep in step with glass (it reads this from the API).
STAGES = [
    "intake",
    "read",
    "classify",
    "ground",
    "agree",
    "validate",
    "vendor",
    "screen",
    "match",
    "decide",
    "post",
]


class Ctx:
    """Per-run working state. `facts` is what gets persisted and shown."""

    def __init__(
        self,
        run_id: str,
        sha256: str,
        pages: int,
        as_of: date,
        document_id: str = "",
        rerun_of: str | None = None,
    ) -> None:
        self.run_id = run_id
        self.sha256 = sha256
        self.pages = pages
        self.document_id = document_id
        self.rerun_of = rerun_of
        self.po_override: dict[str, Any] | None = None
        self.ground_text = ""  # the text values were located in (PDF text layer or OCR)
        self.envelope: dict[str, Any] | None = None
        self.vendor_id: str | None = None
        self.reader_b: textract.ReaderBResult | None = None
        self.policy: policy_mod.Policy | None = None
        self.layer: TextLayer | None = None
        self.extraction: Extraction | None = None
        self.cost = Decimal("0")
        self.facts: dict[str, Any] = {
            "as_of": as_of.isoformat(),
            "doc": {},
            "fields": {},
            "lines": [],
            "taxes": [],
            "checks": [],
            "ledger_findings": [],
        }

    @property
    def exclude_document(self) -> str | None:
        """A rerun re-evaluates its own document, so its earlier posting doesn't count against it."""
        return self.document_id if self.rerun_of else None


class UnreadableFile(Exception):
    """Corrupt, truncated or password-protected: the run holds with a question for the vendor."""


class TooManyPages(Exception):
    """More pages than we read in full: hold before spending anything on reading."""


def _n(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _unreadable_cause(path: Any) -> str:
    """Say WHY a PDF can't be opened, so the vendor gets the right request."""
    try:
        page_count(path)
        return "the PDF couldn't be read"
    except Exception as exc:
        if "password" in str(exc).lower():
            return "the PDF is password-protected"
        return "the PDF is damaged or cut off"


def _safe_page_count(path: Any) -> int:
    try:
        return page_count(path)
    except Exception:
        return 0  # unreadable: intake turns this into an UNREADABLE_FILE hold


def create_run(data: bytes, filename: str) -> str:
    digest, path = save_document(data)
    try:
        return _create_run(digest, path, filename)
    except IntegrityError:  # the same file was uploaded twice at once; the document exists now
        return _create_run(digest, path, filename)


def _create_run(digest: str, path: Any, filename: str) -> str:
    with session_scope() as s:
        doc = s.scalar(select(Document).where(Document.sha256 == digest))
        if doc is None:
            doc = Document(sha256=digest, filename=filename[:255], pages=_safe_page_count(path))
            s.add(doc)
            s.flush()
        run = Run(document_id=doc.id)
        s.add(run)
        s.flush()
        return run.id


# --- stages -----------------------------------------------------------------------------


def st_intake(ctx: Ctx) -> dict[str, Any]:
    max_pages = get_settings().reader_a_max_pages
    if ctx.pages == 0:
        raise UnreadableFile(_unreadable_cause(document_path(ctx.sha256)))
    ctx.facts["doc"].update({"pages": ctx.pages, "pages_read": min(ctx.pages, max_pages)})
    if ctx.pages > max_pages:
        raise TooManyPages(f"{ctx.pages} pages; only {max_pages} can be read in full")
    try:
        ctx.layer = read_text_layer(document_path(ctx.sha256))
    except Exception as exc:
        raise UnreadableFile(f"the PDF's contents couldn't be read ({type(exc).__name__})") from exc
    ctx.facts["doc"].update(
        {
            "pages": ctx.pages,
            "pages_read": min(ctx.pages, get_settings().reader_a_max_pages),
            "text_layer": ctx.layer.has_text,
            "words": len(ctx.layer.words),
            "hidden_text": ctx.layer.hidden,
        }
    )
    kind = "digital PDF with a text layer" if ctx.layer.has_text else "scan (no text layer)"
    note = f"; {len(ctx.layer.hidden)} hidden text run(s) found" if ctx.layer.hidden else ""
    return {"summary": f"{ctx.pages} page{'s' if ctx.pages != 1 else ''}, {kind}{note}"}


def _cached(db: Session, sha: str, reader: str, version: str, model: str) -> ReaderResult | None:
    return db.scalar(
        select(ReaderResult).where(
            ReaderResult.sha256 == sha,
            ReaderResult.reader == reader,
            ReaderResult.prompt_version == version,
            ReaderResult.model == model,
        )
    )


def _store_read(row: ReaderResult) -> None:
    """Cache a read. Two runs of the same file at the same moment both read it; whichever stores
    second finds the row there already, and that's fine: same bytes, same reader, same version."""
    try:
        with session_scope() as db:
            if _cached(db, row.sha256, row.reader, row.prompt_version, row.model) is None:
                db.add(row)
    except IntegrityError:
        log.info("read already cached by a concurrent run", extra={"sha256": row.sha256})


def st_read(ctx: Ctx) -> dict[str, Any]:
    """Both readers run at the same time. Database work (cache, budget, spend) happens before and
    after the parallel part, on this thread; only the network calls run in parallel."""
    s = get_settings()
    a_key = ("qwen", qwen.prompt_version(), s.reader_a_model)
    b_key = ("textract", textract.PARSER_VERSION, "textract")
    summaries: list[str] = []

    with session_scope() as db:
        a_hit = _cached(db, ctx.sha256, *a_key)
        b_hit = _cached(db, ctx.sha256, *b_key)
        if a_hit is not None:
            ctx.extraction = Extraction.model_validate(a_hit.result)
            ctx.facts["reader"] = {**dict(a_hit.usage), "cached": True, "usd": "0"}
            summaries.append("Qwen3-VL: reused the earlier read of this exact file")
        if b_hit is not None:
            ctx.reader_b = textract.ReaderBResult.from_json(b_hit.result)
            ctx.facts["reader_b"] = {**dict(b_hit.usage), "cached": True, "usd": "0"}
            summaries.append("Textract: reused the earlier read")
        need = Decimal("0")
        if a_hit is None:
            need += qwen.estimate_usd(ctx.pages)
        if b_hit is None:
            need += textract.estimate_usd(ctx.pages)
        if need:
            SpendGuard(db, s.daily_spend_cap_usd).ensure_budget(need)

    # Render the pages both readers need up front (PDFium isn't thread-safe; see app/pdflock).
    for p in range(1, min(ctx.pages, s.reader_a_max_pages) + 1):
        page_png(ctx.sha256, p, 150)
        page_png(ctx.sha256, p, 200)

    with ThreadPoolExecutor(max_workers=2) as pool:
        fa = pool.submit(qwen.read_invoice, ctx.sha256, ctx.pages) if a_hit is None else None
        fb = pool.submit(textract.analyze, ctx.sha256, ctx.pages) if b_hit is None else None
        a_err: BaseException | None = fa.exception() if fa else None
        b_err: BaseException | None = fb.exception() if fb else None

    to_store: list[ReaderResult] = []
    with session_scope() as db:
        guard = SpendGuard(db, s.daily_spend_cap_usd)
        if fb is not None and b_err is None:
            res = fb.result()
            ctx.reader_b = res
            ctx.cost += res.usd
            usage_b = {
                "model": "textract-analyze-expense",
                "pages": res.pages,
                "usd": str(res.usd),
                "latency_ms": res.latency_ms,
            }
            guard.record("textract", res.usd, ctx.run_id)
            to_store.append(
                ReaderResult(
                    sha256=ctx.sha256,
                    reader=b_key[0],
                    prompt_version=b_key[1],
                    model=b_key[2],
                    result=res.to_json(),
                    usage=usage_b,
                )
            )
            ctx.facts["reader_b"] = {**usage_b, "cached": False}
            summaries.append(
                f"Textract: {len(res.fields)} fields, {_n(len(res.lines), 'line')} in {res.latency_ms / 1000:.1f} s (${res.usd:.4f})"
            )
        if fa is not None and a_err is None:
            r = fa.result()
            ctx.extraction = r.extraction
            ctx.cost += r.usd
            usage = {
                "model": r.model,
                "input_tokens": r.input_tokens,
                "output_tokens": r.output_tokens,
                "usd": str(r.usd),
                "latency_ms": r.latency_ms,
            }
            guard.record("bedrock:qwen3-vl", r.usd, ctx.run_id)
            to_store.append(
                ReaderResult(
                    sha256=ctx.sha256,
                    reader=a_key[0],
                    prompt_version=a_key[1],
                    model=a_key[2],
                    result=r.extraction.model_dump(),
                    usage=usage,
                )
            )
            ctx.facts["reader"] = {**usage, "cached": False}
            summaries.insert(
                0,
                f"Qwen3-VL: {_n(len(r.extraction.lines), 'line')} in {r.latency_ms / 1000:.1f} s (${r.usd:.4f})",
            )
        if isinstance(a_err, (ReadTimeoutError, qwen.ReaderDeadline)):
            # Bedrock may have billed tokens we never received: record one estimate, then hold.
            guard.record(
                "bedrock:qwen3-vl (timed out, estimated)",
                qwen.estimate_usd(ctx.pages) / 2,
                ctx.run_id,
            )

    for row in to_store:
        _store_read(row)
    if a_err is not None:
        raise a_err
    if b_err is not None:
        if not (ctx.layer and ctx.layer.has_text):
            raise b_err  # scans need Reader B: fail closed
        # Digital PDF: degrade to the text-layer trust basis, visibly, instead of holding.
        ctx.facts["reader_b"] = {
            "unavailable": True,
            "error": type(b_err).__name__,
            "detail": str(b_err)[:200],
        }
        summaries.append(
            f"Textract unavailable ({type(b_err).__name__}); using the PDF text layer alone"
        )
    return {"summary": " · ".join(summaries)}


def st_classify(ctx: Ctx) -> dict[str, Any]:
    assert ctx.extraction and ctx.layer
    rule_type = classify.by_title(ctx.layer.words) if ctx.layer.has_text else None
    doc_type, basis = classify.combine(rule_type, ctx.extraction.document_type)
    ctx.facts["doc"].update({"doc_type": doc_type, "doc_type_basis": basis})
    return {"summary": f"{doc_type.replace('_', ' ').capitalize()}: {basis}"}


def st_ground(ctx: Ctx) -> dict[str, Any]:
    assert ctx.extraction and ctx.layer
    ex, layer = ctx.extraction, ctx.layer
    if not layer.has_text and ctx.reader_b and ctx.reader_b.words:
        # A scan has no text layer: ground against Reader B's OCR words instead.
        layer = TextLayer(words=ctx.reader_b.words, pages=ctx.pages)
        ctx.facts["doc"]["ground_source"] = "Textract OCR (scan)"
    else:
        ctx.facts["doc"]["ground_source"] = "PDF text layer" if layer.has_text else "none"
    fields = {}
    for name in HEADER_FIELDS:
        v = getattr(ex, name)
        fields[name] = ground.ground_value(layer, v.value, v.source_text, name in NUMERIC_FIELDS)
    lines = [
        {
            "description": ground.ground_value(
                layer, ln.description.value, ln.description.source_text
            ),
            "hsn": ground.ground_value(layer, ln.hsn.value, ln.hsn.source_text),
            "quantity": ground.ground_value(
                layer, ln.quantity.value, ln.quantity.source_text, True
            ),
            "unit_price": ground.ground_value(
                layer, ln.unit_price.value, ln.unit_price.source_text, True
            ),
            "amount": ground.ground_value(layer, ln.amount.value, ln.amount.source_text, True),
        }
        for ln in ex.lines
    ]
    taxes = [
        {
            "type": ground.ground_value(layer, t.type.value, t.type.source_text),
            "rate_percent": {
                "value": t.rate_percent.value,
                "source_text": t.rate_percent.source_text,
            },
            "amount": ground.ground_value(layer, t.amount.value, t.amount.source_text, True),
        }
        for t in ex.taxes
    ]
    ctx.facts.update({"fields": fields, "lines": lines, "taxes": taxes})
    ctx.ground_text = layer.full_text()
    ctx.facts["doc"]["invoice_numbers_by_page"] = {
        str(pg): n for pg, n in ground.invoice_numbers_by_page(layer).items()
    }
    if ctx.reader_b and ctx.reader_b.page_invoice_ids:
        ctx.facts["doc"]["invoice_numbers_by_page_reader_b"] = {
            pg: squash(n).upper() for pg, n in ctx.reader_b.page_invoice_ids.items()
        }
    present = [f for f in fields.values() if f["value"]]
    found = sum(1 for f in present if f["grounded"])
    if not layer.has_text:
        return {"summary": f"No text layer or OCR: {len(present)} values read, none can be located"}
    return {
        "summary": f"{found} of {len(present)} header values found on the page ({ctx.facts['doc']['ground_source']})"
    }


def st_agree(ctx: Ctx) -> dict[str, Any]:
    b = ctx.reader_b.to_json() if ctx.reader_b else {"fields": {}, "lines": [], "taxes": []}
    summary = agree.corroborate(ctx.facts, b)
    summary["reader_b_unavailable"] = ctx.reader_b is None
    if ctx.reader_b is None:
        ctx.facts["agreement"] = summary
        return {"summary": "Reader B unavailable: values trusted on the PDF text layer alone"}
    ctx.facts["agreement"] = summary
    n = len(summary["disputes"])
    return {
        "summary": f"Readers agree on {summary['agreed']} of {summary['compared']} fields"
        + (f"; {n} disputed value{'s' if n != 1 else ''}" if n else "")
    }


def _read_einvoice(ctx: Ctx) -> dict[str, Any]:
    """Look for a signed e-invoice QR on the pages read. Never raises: no QR means no check."""
    pages = ctx.facts["doc"].get("pages_read", ctx.pages) or 0
    try:
        for page in range(1, pages + 1):
            with Image.open(page_png(ctx.sha256, page, dpi=200)) as img:
                tokens = einvoice.read_qr_tokens(img.convert("L"))
            for token in tokens:
                parsed = einvoice.parse(token)
                if parsed:
                    return {"found": True, "page": page, "trust": einvoice.TRUST_LABEL, **parsed}
    except Exception as exc:  # a QR library hiccup must not fail the run; it just isn't checked
        return {"found": False, "error": f"{type(exc).__name__}: {exc}"}
    return {"found": False}


def st_validate(ctx: Ctx) -> dict[str, Any]:
    s = get_settings()
    # Judge dates against the run's own date, so a rerun on another day decides the same way.
    as_of = date.fromisoformat(ctx.facts["as_of"])
    with session_scope() as db:
        _, pol, _ = policy_mod.active(db)
    ctx.facts["einvoice"] = _read_einvoice(ctx)
    # Rates in force on the invoice's own date (else the run's date).
    invoice_day = parse_date((ctx.facts["fields"].get("invoice_date") or {}).get("value")) or as_of
    checks = validate.run_checks(
        ctx.facts,
        s.company_gstin,
        as_of,
        hsn_rate=lambda hsn: policy_mod.expected_gst_rate(pol, hsn, invoice_day),
        page_text=ctx.ground_text,
        accept_consistent_unlisted=pol.tax_master.accept_consistent_unlisted,
    )
    ctx.facts["checks"] = checks
    failed = [c for c in checks if c["status"] == "fail"]
    passed = sum(1 for c in checks if c["status"] == "pass")
    return {"summary": f"{passed} checks passed, {len(failed)} failed"}


def st_vendor(ctx: Ctx) -> dict[str, Any]:
    with session_scope() as s:
        version, pol, _ = policy_mod.active(s)
        ctx.policy = pol
        ctx.facts["policy_version"] = version
        info, findings = ledger.resolve_vendor(s, ctx.facts)
    ctx.vendor_id = info.get("id") if info["status"] == "resolved" else None
    ctx.facts["vendor"] = info
    ctx.facts["ledger_findings"] += findings
    if info["status"] == "resolved":
        return {
            "summary": f"{info['name']} · {info['vendor_status']}"
            + (f" · {', '.join(findings)}" if findings else "")
        }
    return {"summary": info["detail"]}


def st_screen(ctx: Ctx) -> dict[str, Any]:
    assert ctx.policy and ctx.layer
    with session_scope() as s:
        dup, bank, findings = ledger.screen(
            s,
            ctx.facts,
            ctx.vendor_id,
            ctx.document_id,
            bool(ctx.rerun_of),
            ctx.policy,
            ctx.layer.full_text(),
        )
    ctx.facts["duplicates"] = dup
    ctx.facts["bank"] = bank
    ctx.facts["ledger_findings"] += findings
    with session_scope() as s:
        rejected = ledger.rejected_before(s, ctx.facts, ctx.document_id)
    if rejected:  # a reviewer's rejection sticks: re-runs and re-sent copies are rejected again
        ctx.facts["rejected_before"] = rejected
        ctx.facts["ledger_findings"].append("PREVIOUSLY_REJECTED")
    sender_txt = ""
    if ctx.envelope:  # risk-only: the email can add findings, never remove one
        with session_scope() as s:
            snd, snd_findings = sender.check(s, ctx.envelope, ctx.vendor_id)
        ctx.facts["sender"] = snd
        ctx.facts["ledger_findings"] += snd_findings
        # The full subject and body were scanned at import (the stored copy is capped).
        notice = ctx.envelope.get("bank_notice")
        if notice and "BANK_CHANGE_NOTICE" not in ctx.facts["ledger_findings"]:
            ctx.facts["bank"]["notice"] = notice
            ctx.facts["bank"]["notice_source"] = "email"
            ctx.facts["ledger_findings"].append("BANK_CHANGE_NOTICE")
        sender_txt = f"; sender: {snd['status'].replace('_', ' ')}"
    dup_txt = {
        "none": "no duplicate",
        "possible": f"possible duplicate of {dup['candidates'][0]['invoice_number'] if dup['candidates'] else '?'}",
        "exact": "duplicate (same number and amount)",
        "number_reused": "invoice number already used",
        "same_file": "this exact file was already posted",
    }[dup["verdict"]]
    return {"summary": f"{dup_txt.capitalize()}; bank details: {bank['status']}{sender_txt}"}


def st_match(ctx: Ctx) -> dict[str, Any]:
    assert ctx.policy
    with session_scope() as s:
        m, findings = ledger.match_po(
            s, ctx.facts, ctx.vendor_id, ctx.policy, ctx.exclude_document, ctx.po_override
        )
        if m.get("po"):
            cur, cur_findings = ledger.check_currency(s, ctx.facts, m["po"], ctx.ground_text)
            m["currency"] = cur
            if cur_findings:
                m.setdefault("issues", []).append(
                    {"reason": "CURRENCY_MISMATCH", "detail": cur["detail"]}
                )
                m["status"] = "issues"
                findings = [*findings, *cur_findings]
    ctx.facts["match"] = m
    ctx.facts["ledger_findings"] += findings
    total = parse_money((ctx.facts["fields"].get("total") or {}).get("value"))
    limit = ctx.policy.approvals.second_approver_over_inr
    ctx.facts["approval_limit"] = str(limit)
    ctx.facts["over_approval_limit"] = bool(total is not None and total > limit)
    if m.get("po"):
        return {
            "summary": f"{m['po']} ({m['basis']})"
            + (f": {', '.join(findings)}" if findings else ": every line fits")
        }
    return {"summary": m.get("detail", m["status"])}


def st_decide(ctx: Ctx) -> dict[str, Any]:
    d = decide.decide(ctx.facts)
    ctx.facts["decision"] = d
    return {"summary": d["headline"], "outcome": d["outcome"]}


def st_post(ctx: Ctx) -> dict[str, Any]:
    d = ctx.facts.get("decision", {})
    if d.get("outcome") != "approve":
        ctx.facts["posting"] = {
            "posted": False,
            "detail": "Not posted: the invoice wasn't approved.",
        }
        return {"summary": "Nothing posted"}
    assert ctx.vendor_id
    with ledger.POST_LOCK, session_scope() as s:
        res = ledger.post(
            s, ctx.facts, ctx.vendor_id, ctx.document_id, ctx.run_id, ctx.exclude_document
        )
    ctx.facts["posting"] = res
    if not res["posted"]:
        # The ledger moved under us (or the backstop fired): hold instead of paying.
        ctx.facts["ledger_findings"].append(res["reason"])
        ctx.facts.setdefault("match", {}).setdefault("issues", []).append(
            {"reason": res["reason"], "detail": res["detail"]}
        )
        ctx.facts["decision"] = decide.decide(ctx.facts)
        outcome = ctx.facts["decision"]["outcome"]
        return {
            "summary": f"Not posted, decision changed to {outcome}: {res['detail']}",
            "outcome": outcome,
            "_status": "failed",  # recorded as an explicit failed event in the audit trail
        }
    if res.get("idempotent"):
        return {"summary": "Already posted earlier for this document (no double posting)"}
    return {"summary": f"Posted to the ledger against {ctx.facts['match']['po']}"}


STAGE_FUNCS: dict[str, Callable[[Ctx], dict[str, Any]]] = {
    "intake": st_intake,
    "read": st_read,
    "classify": st_classify,
    "ground": st_ground,
    "agree": st_agree,
    "validate": st_validate,
    "vendor": st_vendor,
    "screen": st_screen,
    "match": st_match,
    "decide": st_decide,
    "post": st_post,
}


# --- orchestration ------------------------------------------------------------------------


def _save(ctx: Ctx, **extra: Any) -> None:
    with session_scope() as s:
        run = s.get(Run, ctx.run_id)
        assert run is not None
        run.facts = dict(ctx.facts)
        run.cost_usd = ctx.cost
        for k, v in extra.items():
            setattr(run, k, v)


def execute(run_id: str) -> None:
    started = time.monotonic()
    with session_scope() as s:
        run = s.get(Run, run_id)
        assert run is not None
        doc = s.get(Document, run.document_id)
        assert doc is not None
        ctx = Ctx(run_id, doc.sha256, doc.pages, run.created_at.date(), doc.id, run.rerun_of)
        if envelope := (run.facts or {}).get("envelope"):
            ctx.envelope = dict(envelope)
            ctx.facts["envelope"] = dict(envelope)  # how this copy arrived (mailbox)
        if approval := (run.facts or {}).get("second_approval"):
            ctx.facts["second_approval"] = dict(approval)  # a named second approver signed off
        if override := (run.facts or {}).get("po_override"):
            ctx.po_override = dict(override)
            ctx.facts["po_override"] = dict(override)  # stays on the run's record

    for name in STAGES:
        t0 = time.monotonic()
        with session_scope() as s:
            events.append(s, run_id, name, "started", {})
        try:
            payload = STAGE_FUNCS[name](ctx)
            payload["duration_ms"] = int((time.monotonic() - t0) * 1000)
            status = payload.pop("_status", "done")  # a stage may report an explicit failure
            with session_scope() as s:
                events.append(s, run_id, name, status, payload)
            _save(ctx)
        except Exception as exc:  # fail-safe: any error becomes a HOLD, never an approval
            if isinstance(exc, (UnreadableFile, TooManyPages)):
                log.info("held at intake", extra={"run_id": run_id, "reason": str(exc)})
            else:
                log.exception("stage failed", extra={"run_id": run_id, "stage": name})
            reason = _failure_reason(exc)
            msg = (
                f"an internal error ({type(exc).__name__}; details are in the server log)"
                if reason == "SYSTEM_FAILSAFE"
                else str(exc)[:300]
            )
            if reason == "UNREADABLE_FILE":
                question = (
                    "Ask the vendor to resend the invoice without a password."
                    if "password" in msg
                    else "The file is damaged or cut off; ask the vendor for a fresh copy."
                )
                headline, owner = FAILURE_TEXT[reason][0], FAILURE_TEXT[reason][2]
            else:
                headline, question, owner = FAILURE_TEXT.get(
                    reason,
                    (
                        f"Held: the {name} step failed",
                        "Retry this invoice once the issue is fixed.",
                        "AP clerk",
                    ),
                )
            expected = reason in {"UNREADABLE_FILE", "PAGES_EXCEEDED"}
            ctx.facts["decision"] = {
                "outcome": "hold",
                "reasons": [reason],
                "headline": headline,
                "explanation": f"Held, not approved, because {msg}."
                if expected
                else f"Held, not approved, because the {name} step could not finish ({msg}). "
                "Nothing is approved when a step fails.",
                "question": question,
                "owner": owner,
                "findings": [],
                "not_yet_checked": [],
            }
            with session_scope() as s:
                events.append(
                    s,
                    run_id,
                    name,
                    "failed",
                    {
                        "summary": msg,
                        "error": type(exc).__name__,
                        "reason": reason,
                        "duration_ms": int((time.monotonic() - t0) * 1000),
                    },
                )
            break

    d = ctx.facts.get("decision", {})
    _save(
        ctx,
        status="done",
        outcome=d.get("outcome"),
        reasons=d.get("reasons", []),
        latency_ms=int((time.monotonic() - started) * 1000),
        finished_at=datetime.now(UTC),
    )


FAILURE_TEXT: dict[str, tuple[str, str, str]] = {
    # reason: (headline, question, owner)
    "SPEND_CAP_REACHED": (
        "Held: the daily AI spend cap was reached",
        "Retry tomorrow, or raise the cap.",
        "AP clerk",
    ),
    "READER_UNAVAILABLE": (
        "Held: the invoice reader is unavailable right now",
        "Retry in a minute.",
        "AP clerk",
    ),
    "UNREADABLE_FILE": (
        "Held: the file can't be opened",
        "Ask the vendor to resend the invoice as a normal PDF (not password-protected).",
        "Vendor",
    ),
    "PAGES_EXCEEDED": (
        "Held: too many pages to read in full",
        "Split the PDF into separate invoices, or review it by hand.",
        "AP clerk",
    ),
}


def _failure_reason(exc: Exception) -> str:
    """Name the failure so the hold says something useful. Nothing is ever approved on failure."""
    if isinstance(exc, UnreadableFile):
        return "UNREADABLE_FILE"
    if isinstance(exc, TooManyPages):
        return "PAGES_EXCEEDED"
    if isinstance(exc, SpendCapReached):
        return "SPEND_CAP_REACHED"
    if isinstance(exc, (BotoCoreError, qwen.ReaderDeadline)):  # timeouts, connection errors
        return "READER_UNAVAILABLE"
    if isinstance(exc, ClientError) and exc.response.get("Error", {}).get("Code") in {
        "ThrottlingException",
        "ServiceUnavailableException",
        "ModelTimeoutException",
        "ModelNotReadyException",
        "InternalServerException",
    }:
        return "READER_UNAVAILABLE"
    return "SYSTEM_FAILSAFE"


def recover_interrupted_runs() -> int:
    """At startup, any run still 'running' was interrupted (crash, deploy, restart).
    Hold it, so nothing is left in limbo and nothing is approved by accident."""
    with session_scope() as s:
        stuck = list(s.scalars(select(Run).where(Run.status == "running")))
        for run in stuck:
            facts = dict(run.facts or {})
            facts["decision"] = {
                "outcome": "hold",
                "reasons": ["SYSTEM_FAILSAFE"],
                "headline": "Held: processing was interrupted",
                "explanation": "Held, not approved, because the engine restarted before this run "
                "finished. Nothing is approved when a run doesn't complete.",
                "question": "Run this invoice again.",
                "owner": "AP clerk",
                "findings": [],
                "not_yet_checked": [],
            }
            run.facts = facts
            run.status = "done"
            run.outcome = "hold"
            run.reasons = ["SYSTEM_FAILSAFE"]
            run.finished_at = datetime.now(UTC)
            events.append(s, run.id, "recover", "failed", {"summary": "Interrupted by a restart"})
        return len(stuck)
