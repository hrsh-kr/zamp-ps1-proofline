"""Simulated mailbox: a CSV standing in for an enterprise mail connector.

We assume the company's mail client already captures each email's sender, display name, received
time, subject and body. Here a CSV plays that client: one row per email, attachments named in a
column and uploaded alongside. Each attachment becomes a run carrying its email's envelope, and
runs are processed in the background in received order. The envelope is a risk-only signal
(app/pipeline/sender.py) and never reaches a model: readers only see the attachment.
"""

import csv
import io
import re
import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from typing import Any

from fastapi import APIRouter, BackgroundTasks, HTTPException, UploadFile
from sqlalchemy import select

from app.db import session_scope
from app.models import Document, Run
from app.pipeline import ledger, runner

from .runs import MAX_UPLOAD_BYTES, _image_to_pdf

router = APIRouter(tags=["mailbox"])

MAX_CSV_BYTES = 256 * 1024
MAX_EMAILS = 50
MAX_ATTACHMENTS = 40
BODY_KEEP = 4000  # stored copy; the bank-change scan reads the full text
CHANNEL = "simulated mailbox (CSV)"
SENDER_COLUMNS = ("from_email", "email_id", "sender", "from")
SAFE_NAME = re.compile(r"^[^/\\\x00]+$")


@dataclass
class Email:
    message_id: str
    received_at: datetime
    from_email: str
    from_name: str
    subject: str
    body: str
    body_truncated: bool
    bank_notice: str | None
    attachments: list[str]

    def envelope(self) -> dict[str, Any]:
        out = {k: v for k, v in asdict(self).items() if k != "attachments"}
        out["received_at"] = self.received_at.isoformat(timespec="seconds")
        return out


def _sender(row: dict[str, str]) -> str:
    return next((row[c].strip() for c in SENDER_COLUMNS if row.get(c, "").strip()), "")


def _when(raw: str, line: int) -> datetime:
    if not raw.strip():
        return datetime.now(UTC)
    try:
        t = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        raise HTTPException(
            422, f"Row {line}: received_at “{raw}” isn't an ISO date-time."
        ) from None
    return t if t.tzinfo else t.replace(tzinfo=UTC)


def _as_pdf(data: bytes, name: str) -> tuple[bytes, str]:
    if data.startswith((b"\xff\xd8\xff", b"\x89PNG\r\n\x1a\n")):
        return _image_to_pdf(data), f"{name.rsplit('.', 1)[0]}.pdf"
    if not data.startswith(b"%PDF"):
        raise HTTPException(415, f"{name} isn't a PDF, JPG or PNG.")
    return data, name


def _imported_message_ids() -> set[str]:
    with session_scope() as s:
        return {
            r.facts["envelope"]["message_id"]
            for r in s.scalars(select(Run))
            if (r.facts or {}).get("envelope", {}).get("message_id")
        }


def _process(run_ids: list[str]) -> None:
    """One batch, in received order. A failed run is held by the runner and never stops the rest."""
    for run_id in run_ids:
        try:
            runner.execute(run_id)
        except Exception:  # execute already fails safe; this only guards the loop
            continue


@router.post("/mailbox/import", status_code=202)
async def import_mailbox(
    files: list[UploadFile], background: BackgroundTasks, reimport: bool = False
) -> dict[str, Any]:
    csvs = [f for f in files if (f.filename or "").lower().endswith(".csv")]
    if len(csvs) != 1:
        raise HTTPException(422, "Upload exactly one mailbox .csv, plus the files it names.")
    raw = await csvs[0].read(MAX_CSV_BYTES + 1)
    if len(raw) > MAX_CSV_BYTES:
        raise HTTPException(413, "The mailbox CSV is larger than 256 KB.")

    # Attachments resolve ONLY against files uploaded in this request, by exact file name.
    uploads: dict[str, bytes] = {}
    for f in files:
        if f is csvs[0]:
            continue
        name = f.filename or ""
        if not SAFE_NAME.match(name) or name in {".", ".."}:
            raise HTTPException(422, f"Bad file name: {name!r}.")
        if name in uploads:
            raise HTTPException(422, f"{name} was uploaded twice; file names must be unique.")
        data = await f.read(MAX_UPLOAD_BYTES + 1)
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, f"{name} is larger than 10 MB.")
        uploads[name] = data
    if len(uploads) > MAX_ATTACHMENTS:
        raise HTTPException(413, f"At most {MAX_ATTACHMENTS} attachments per import.")

    try:
        reader = csv.DictReader(io.StringIO(raw.decode("utf-8-sig")))
        rows = list(reader)
    except (UnicodeDecodeError, csv.Error) as exc:
        raise HTTPException(422, f"The mailbox CSV couldn't be read: {exc}") from None
    cols = {c.strip().lower() for c in (reader.fieldnames or [])}
    if not (cols & set(SENDER_COLUMNS)) or not {"subject", "body"} <= cols:
        raise HTTPException(
            422, "The CSV needs at least a sender email column (from_email), subject and body."
        )
    if len(rows) > MAX_EMAILS:
        raise HTTPException(413, f"At most {MAX_EMAILS} emails per import.")

    emails: list[Email] = []
    missing: set[str] = set()
    problems: list[str] = []
    for line, raw_row in enumerate(rows, start=2):
        row = {(k or "").strip().lower(): (v or "") for k, v in raw_row.items()}
        sender = _sender(row)
        if "@" not in sender:
            problems.append(f"Row {line}: no sender email address.")
            continue
        names = [n.strip() for n in row.get("attachments", "").split(";") if n.strip()]
        missing |= {n for n in names if n not in uploads}
        subject, body = row.get("subject", ""), row.get("body", "")
        notice = ledger.BANK_NOTICE.search(
            f"{subject}\n{body}"
        )  # the full text, not the stored copy
        emails.append(
            Email(
                message_id=row.get("message_id", "").strip()
                or f"row-{line}-{uuid.uuid4().hex[:8]}",
                received_at=_when(row.get("received_at", ""), line),
                from_email=sender.lower(),
                from_name=row.get("from_name", "").strip()[:120],
                subject=subject[:300],
                body=body[:BODY_KEEP],
                body_truncated=len(body) > BODY_KEEP,
                bank_notice=notice.group(0) if notice else None,
                attachments=names,
            )
        )
    if problems or missing:
        listed = [f"Missing attachments: {', '.join(sorted(missing))}."] if missing else []
        raise HTTPException(422, " ".join(problems + listed))
    # Every attachment must be a readable type before anything is created.
    pdfs = {n: _as_pdf(uploads[n], n) for e in emails for n in e.attachments}

    seen = set() if reimport else _imported_message_ids()
    batch_id = uuid.uuid4().hex
    created: list[dict[str, Any]] = []
    skipped: list[dict[str, str]] = []
    for e in sorted(emails, key=lambda e: e.received_at):
        if e.message_id in seen:
            skipped.append({"message_id": e.message_id, "why": "already imported"})
            continue
        if not e.attachments:
            skipped.append({"message_id": e.message_id, "why": "no attachment"})
            continue
        for i, name in enumerate(e.attachments, start=1):
            data, filename = pdfs[name]
            run_id = runner.create_run(data, filename)
            envelope = e.envelope() | {
                "batch_id": batch_id,
                "channel": CHANNEL,
                "attachment": name,
                "attachment_index": i,
                "attachment_count": len(e.attachments),
            }
            with session_scope() as s:
                run = s.get(Run, run_id)
                assert run is not None
                run.facts = {"envelope": envelope}
            created.append({"run_id": run_id, "message_id": e.message_id, "attachment": name})
    background.add_task(_process, [c["run_id"] for c in created])
    return {"batch_id": batch_id, "channel": CHANNEL, "runs": created, "skipped": skipped}


@router.get("/inbox")
def inbox() -> list[dict[str, Any]]:
    """Emails from the simulated mailbox, newest first, each with what became of its attachments."""
    with session_scope() as s:
        rows = s.execute(
            select(Run, Document)
            .join(Document, Run.document_id == Document.id)
            .order_by(Run.created_at)
        ).all()
        latest: dict[tuple[str, int], tuple[Run, Document]] = {}
        for r, d in rows:
            env = (r.facts or {}).get("envelope")
            if env and env.get("message_id"):
                latest[(env["message_id"], env.get("attachment_index", 1))] = (r, d)
        emails: dict[str, dict[str, Any]] = {}
        for (mid, _), (r, d) in sorted(latest.items(), key=lambda kv: kv[0][1]):
            env = r.facts["envelope"]
            e = emails.setdefault(
                mid,
                {
                    k: env.get(k)
                    for k in (
                        "message_id",
                        "received_at",
                        "from_email",
                        "from_name",
                        "subject",
                        "body",
                        "body_truncated",
                        "channel",
                    )
                }
                | {"attachments": []},
            )
            fields = r.facts.get("fields", {})
            e["attachments"].append(
                {
                    "run_id": r.id,
                    "filename": env.get("attachment") or d.filename,
                    "status": r.status,
                    "outcome": r.outcome,
                    "reasons": r.reasons or [],
                    "headline": (r.facts.get("decision") or {}).get("headline"),
                    "invoice_number": (fields.get("invoice_number") or {}).get("value"),
                    "vendor_name": (fields.get("vendor_name") or {}).get("value"),
                    "total": (fields.get("total") or {}).get("value"),
                    "sender": r.facts.get("sender"),
                }
            )
        return sorted(emails.values(), key=lambda e: e["received_at"] or "", reverse=True)
