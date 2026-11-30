"""Append-only, hash-chained run events. The live run view is this stream rendered."""

import hashlib
import json
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.models import Event

GENESIS = "0" * 64


def _digest(prev_hash: str, run_id: str, stage: str, status: str, payload: dict[str, Any]) -> str:
    body = json.dumps(
        {"prev": prev_hash, "run": run_id, "stage": stage, "status": status, "payload": payload},
        sort_keys=True,
        default=str,
        separators=(",", ":"),
    )
    return hashlib.sha256(body.encode()).hexdigest()


def append(
    session: Session, run_id: str, stage: str, status: str, payload: dict[str, Any]
) -> Event:
    if session.get_bind().dialect.name == "postgresql":
        # Single writer for the chain: concurrent runs must not fork it.
        session.execute(text("select pg_advisory_xact_lock(7311)"))
    last = session.scalar(select(Event).order_by(Event.seq.desc()).limit(1))
    prev = last.hash if last else GENESIS
    event = Event(
        run_id=run_id,
        stage=stage,
        status=status,
        payload=payload,
        prev_hash=prev,
        hash=_digest(prev, run_id, stage, status, payload),
    )
    session.add(event)
    session.flush()
    return event


def verify_chain(session: Session) -> tuple[bool, int]:
    """Recompute every hash. Returns (ok, number of events checked)."""
    prev = GENESIS
    count = 0
    for ev in session.scalars(select(Event).order_by(Event.seq)):
        if ev.prev_hash != prev or ev.hash != _digest(
            prev, ev.run_id, ev.stage, ev.status, ev.payload
        ):
            return False, count
        prev = ev.hash
        count += 1
    return True, count


def since(session: Session, run_id: str, after_seq: int) -> list[Event]:
    return list(
        session.scalars(
            select(Event).where(Event.run_id == run_id, Event.seq > after_seq).order_by(Event.seq)
        )
    )
