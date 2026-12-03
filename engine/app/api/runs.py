"""Runs API: upload an invoice, list runs, read one run, stream its stage events live."""

import asyncio
import io
import json
import time
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from PIL import Image, ImageOps
from pydantic import BaseModel, Field
from sqlalchemy import select

from app import events
from app.db import session_scope
from app.master import RejectedInvoice
from app.models import Document, Event, Run
from app.pipeline import matching, runner
from app.storage import page_png
from app.taxpacks import india

router = APIRouter(tags=["runs"])

MAX_UPLOAD_BYTES = 10 * 1024 * 1024


class RunCreated(BaseModel):
    run_id: str


class RunSummary(BaseModel):
    id: str
    status: str
    outcome: str | None
    reasons: list[str]
    filename: str
    invoice_number: str | None
    vendor_name: str | None
    total: str | None
    currency: str | None
    headline: str | None
    question: str | None = None
    owner: str | None = None
    replay: bool = False
    channel: str | None = None
    resolution: dict[str, Any] | None = None
    cost_usd: Decimal
    latency_ms: int
    created_at: datetime


class EventOut(BaseModel):
    seq: int
    stage: str
    status: str
    payload: dict[str, Any]
    ts: datetime


class RunDetail(RunSummary):
    document_id: str
    sha256: str
    pages: int
    stages: list[str]
    facts: dict[str, Any]
    events: list[EventOut]


def _field(run: Run, name: str) -> str | None:
    v = (run.facts.get("fields", {}).get(name) or {}).get("value")
    return str(v) if v is not None else None


def _summary(run: Run, doc: Document) -> dict[str, Any]:
    return {
        "id": run.id,
        "status": run.status,
        "outcome": run.outcome,
        "reasons": run.reasons or [],
        "filename": doc.filename,
        "invoice_number": _field(run, "invoice_number"),
        "vendor_name": _field(run, "vendor_name"),
        "total": _field(run, "total"),
        "currency": _field(run, "currency"),
        "headline": (run.facts.get("decision") or {}).get("headline"),
        "question": (run.facts.get("decision") or {}).get("question"),
        "owner": (run.facts.get("decision") or {}).get("owner"),
        "replay": bool((run.facts.get("reader") or {}).get("cached")),
        "channel": (run.facts.get("envelope") or {}).get("channel"),
        "resolution": run.facts.get("resolution"),
        "cost_usd": run.cost_usd,
        "latency_ms": run.latency_ms,
        "created_at": run.created_at,
    }


def _event_out(e: Event) -> EventOut:
    return EventOut(seq=e.seq, stage=e.stage, status=e.status, payload=e.payload, ts=e.ts)


def _image_to_pdf(data: bytes) -> bytes:
    """One image → a one-page, image-only PDF (treated like any scan)."""
    try:
        img: Image.Image = ImageOps.exif_transpose(Image.open(io.BytesIO(data))).convert("RGB")
        if max(img.size) > 4000:  # keep phone photos to a sane size
            img.thumbnail((4000, 4000))
        out = io.BytesIO()
        # Fixed dates: the same photo must give the same PDF bytes, so a re-sent photo is recognised
        # as the same file (duplicate check, read cache). Pillow stamps the current time otherwise.
        fixed = time.gmtime(946684800)  # 1 Jan 2000; Pillow writes a struct_time as a PDF date
        img.save(out, format="PDF", resolution=150, creationDate=fixed, modDate=fixed)
        return out.getvalue()
    except Exception as exc:
        raise HTTPException(
            422, "That image couldn't be opened. Try a PDF or a different photo."
        ) from exc


@router.post("/runs", response_model=RunCreated, status_code=201)
async def create_run(file: UploadFile, background: BackgroundTasks) -> RunCreated:
    data = await file.read(MAX_UPLOAD_BYTES + 1)
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(413, "File is larger than 10 MB. Upload a smaller PDF.")
    name = file.filename or "invoice.pdf"
    if not data:
        raise HTTPException(422, "That file is empty. Upload the invoice again.")
    if data.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")):
        data, name = (
            _image_to_pdf(data),
            f"{name.rsplit('.', 1)[0]}.pdf",
        )  # a photo or scan as an image
    elif not data.startswith(b"%PDF"):
        raise HTTPException(
            415, "That file isn't a PDF, JPG or PNG. Upload the invoice in one of those formats."
        )
    run_id = runner.create_run(data, name)
    background.add_task(runner.execute, run_id)  # sync → runs in the threadpool
    return RunCreated(run_id=run_id)


@router.post("/runs/{run_id}/rerun", response_model=RunCreated, status_code=201)
def rerun(run_id: str, background: BackgroundTasks) -> RunCreated:
    with session_scope() as s:
        old = s.get(Run, run_id)
        if old is None:
            raise HTTPException(404, "Run not found")
        new = Run(document_id=old.document_id, rerun_of=old.id)
        s.add(new)
        s.flush()
        new_id = new.id
    background.add_task(runner.execute, new_id)
    return RunCreated(run_id=new_id)


class ChoosePo(BaseModel):
    po: str = Field(min_length=1, max_length=40)
    reviewer: str = Field(min_length=1, max_length=80)
    reason: str = Field(min_length=1, max_length=500)


@router.post("/runs/{run_id}/choose-po", response_model=RunCreated, status_code=201)
def choose_po(run_id: str, body: ChoosePo, background: BackgroundTasks) -> RunCreated:
    """A reviewer answers "which PO is this invoice for?". Only for an AMBIGUOUS_PO hold, and only
    one of the candidates listed on that run. It re-runs every check with that PO; nothing posts
    unless the whole decision is approve. The answer is recorded in the audit chain."""
    reviewer, reason = body.reviewer.strip(), body.reason.strip()
    if not reviewer or not reason:
        raise HTTPException(422, "Give your name and a reason.")
    with session_scope() as s:
        # Locked for update: two clicks at once can't both pass the checks below.
        old = s.scalar(select(Run).where(Run.id == run_id).with_for_update())
        if old is None:
            raise HTTPException(404, "Run not found")
        match = (old.facts or {}).get("match") or {}
        if old.status != "done" or "AMBIGUOUS_PO" not in (old.reasons or []):
            raise HTTPException(
                409, "Only an invoice held because more than one PO fits can have its PO chosen."
            )
        candidates = [c["po"] for c in match.get("candidates", [])]
        if body.po not in candidates:
            raise HTTPException(422, f"Choose one of the listed POs: {', '.join(candidates)}.")
        override = {
            "po": body.po,
            "reviewer": reviewer,
            "reason": reason,
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "answers_run": old.id,
        }
        new = Run(document_id=old.document_id, rerun_of=old.id, facts={"po_override": override})
        s.add(new)
        s.flush()
        new_id = new.id
        events.append(s, new_id, "override", "recorded", {"kind": "po_chosen", **override})
    background.add_task(runner.execute, new_id)
    return RunCreated(run_id=new_id)


class Resolve(BaseModel):
    action: Literal["reject", "second_approval"]
    reviewer: str = Field(min_length=1, max_length=80)
    reason: str = Field(min_length=1, max_length=500)


@router.post("/runs/{run_id}/resolve", response_model=RunCreated, status_code=201)
def resolve(run_id: str, body: Resolve, background: BackgroundTasks) -> RunCreated:
    """A reviewer closes a hold. Two answers, both recorded in the audit chain:

    - reject: any hold can be closed as rejected (the vendor is told why). Nothing posts.
    - second_approval: only for a hold whose sole finding is NEEDS_SECOND_APPROVER. Every check runs
      again with the second approval on record; it posts only if the whole decision is approve.

    Nothing else can be overridden here: a bank change, a duplicate or a failed check is fixed at
    the source (the vendor, the master data) and the invoice is run again.
    """
    reviewer, reason = body.reviewer.strip(), body.reason.strip()
    if not reviewer or not reason:
        raise HTTPException(422, "Give your name and a reason.")
    with session_scope() as s:
        # Locked for update: two clicks at once can't both pass the "already resolved" check.
        old = s.scalar(select(Run).where(Run.id == run_id).with_for_update())
        if old is None:
            raise HTTPException(404, "Run not found")
        if old.status != "done" or old.outcome != "hold":
            raise HTTPException(409, "Only a held invoice can be resolved.")
        if (old.facts or {}).get("resolution"):
            raise HTTPException(409, "This hold has already been resolved.")
        record = {
            "action": body.action,
            "reviewer": reviewer,
            "reason": reason,
            "at": datetime.now(UTC).isoformat(timespec="seconds"),
            "answers_run": old.id,
        }
        if body.action == "second_approval" and (old.reasons or []) != ["NEEDS_SECOND_APPROVER"]:
            raise HTTPException(
                409, "A second approval only answers a hold for being over the approval limit."
            )
        old.facts = {**(old.facts or {}), "resolution": record}
        if body.action == "reject":
            fields = (old.facts or {}).get("fields") or {}
            number = str((fields.get("invoice_number") or {}).get("value") or "")
            s.add(
                RejectedInvoice(
                    document_id=old.document_id,
                    vendor_gstin=india.normalize_gstin(
                        str((fields.get("vendor_gstin") or {}).get("value") or "")
                    ),
                    invoice_number=number,
                    invoice_number_norm=matching.norm_invoice_number(number),
                    run_id=old.id,
                    reviewer=reviewer,
                    reason=reason,
                )
            )
            events.append(
                s, old.id, "override", "recorded", {"kind": "rejected_by_reviewer", **record}
            )
            return RunCreated(run_id=old.id)
        new = Run(document_id=old.document_id, rerun_of=old.id, facts={"second_approval": record})
        s.add(new)
        s.flush()
        new_id = new.id
        events.append(s, new_id, "override", "recorded", {"kind": "second_approval", **record})
    background.add_task(runner.execute, new_id)
    return RunCreated(run_id=new_id)


@router.get("/runs", response_model=list[RunSummary])
def list_runs(limit: int = Query(50, ge=1, le=200)) -> list[dict[str, Any]]:
    with session_scope() as s:
        rows = s.execute(
            select(Run, Document)
            .join(Document, Run.document_id == Document.id)
            .order_by(Run.created_at.desc())
            .limit(min(limit, 200))
        ).all()
        return [_summary(r, d) for r, d in rows]


@router.get("/review", response_model=list[RunSummary])
def review_queue() -> list[dict[str, Any]]:
    """The exception queue: each invoice's latest run, when that run is a hold.

    One entry per invoice: two files of the same invoice (a re-sent copy) are one exception,
    keyed on vendor GSTIN and invoice number, falling back to the file when those weren't read.
    """
    with session_scope() as s:
        latest: dict[tuple[str, ...], tuple[Run, Document]] = {}
        rows = s.execute(
            select(Run, Document)
            .join(Document, Run.document_id == Document.id)
            .where(Run.status == "done")
            .order_by(Run.created_at)
        ).all()
        for r, d in rows:
            number, gstin = _field(r, "invoice_number"), _field(r, "vendor_gstin")
            key = ("invoice", gstin.upper(), number.upper()) if number and gstin else ("file", d.id)
            latest[key] = (r, d)
        held = [
            (r, d)
            for r, d in latest.values()
            if r.outcome == "hold" and not (r.facts or {}).get("resolution")
        ]
        held.sort(key=lambda rd: rd[0].created_at)  # oldest first: it has waited longest
        return [_summary(r, d) for r, d in held]


@router.get("/runs/{run_id}", response_model=RunDetail)
def get_run(run_id: str) -> dict[str, Any]:
    with session_scope() as s:
        run = s.get(Run, run_id)
        if run is None:
            raise HTTPException(404, "Run not found")
        doc = s.get(Document, run.document_id)
        assert doc is not None
        return {
            **_summary(run, doc),
            "document_id": doc.id,
            "sha256": doc.sha256,
            "pages": doc.pages,
            "stages": runner.STAGES,
            "facts": run.facts,
            "events": [_event_out(e) for e in events.since(s, run_id, 0)],
        }


@router.get("/runs/{run_id}/events")
async def stream_events(run_id: str, after: int = 0) -> StreamingResponse:
    """Server-sent events: one `event` per stage transition, then `end` when the run is done."""

    async def gen() -> AsyncIterator[str]:
        last = after
        idle = 0
        while True:
            with session_scope() as s:
                run = s.get(Run, run_id)
                if run is None:
                    yield 'event: error\ndata: {"detail": "run not found"}\n\n'
                    return
                new = events.since(s, run_id, last)
                done = run.status == "done"
                for e in new:
                    last = e.seq
                    yield f"event: stage\ndata: {_event_out(e).model_dump_json()}\n\n"
            if done and not new:
                yield f"event: end\ndata: {json.dumps({'run_id': run_id})}\n\n"
                return
            idle = 0 if new else idle + 1
            if idle and idle % 30 == 0:
                yield ": keep-alive\n\n"
            await asyncio.sleep(0.3)

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/documents/{document_id}/pages/{page}.png")
def page_image(document_id: str, page: int) -> FileResponse:
    with session_scope() as s:
        doc = s.get(Document, document_id)
        if doc is None or not 1 <= page <= max(doc.pages, 1):
            raise HTTPException(404, "Page not found")
        digest = doc.sha256
    return FileResponse(page_png(digest, page), media_type="image/png")


@router.get("/audit/verify")
def verify_audit() -> dict[str, Any]:
    with session_scope() as s:
        ok, n = events.verify_chain(s)
    return {"ok": ok, "events_checked": n}
