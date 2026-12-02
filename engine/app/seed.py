"""Load the demo company's master data (engine/app/demo/master.json) into the database.

`seed_if_empty` runs at startup; `reset_demo` wipes runs and postings and reseeds, so a live
demo can start from a known state.
"""

import json
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any

from sqlalchemy import delete, func, select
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
    VendorSender,
)
from app.models import Event, Run
from app.pipeline.matching import fingerprint, norm_invoice_number

MASTER = Path(__file__).parent / "demo" / "master.json"


def _load() -> dict[str, Any]:
    data: dict[str, Any] = json.loads(MASTER.read_text())
    return data


def seed(session: Session) -> None:
    data = _load()
    for v in data["vendors"]:
        session.add(Vendor(id=v["key"], name=v["name"], gstin=v["gstin"], status=v["status"]))
        for d in v.get("email_domains", []):
            session.add(VendorSender(vendor_id=v["key"], kind="domain", value=d.lower()))
        for a in v.get("known_senders", []):
            session.add(VendorSender(vendor_id=v["key"], kind="address", value=a.lower()))
        for b in v["bank_accounts"]:
            session.add(
                VendorBankAccount(
                    vendor_id=v["key"], account=b["account"], ifsc=b["ifsc"], verified=b["verified"]
                )
            )
    session.flush()
    lines_by_key: dict[tuple[str, int], POLine] = {}
    for po in data["purchase_orders"]:
        session.add(
            PurchaseOrder(
                number=po["number"],
                vendor_id=po["vendor_key"],
                currency=po["currency"],
                status=po["status"],
            )
        )
        session.flush()
        for ln in po["lines"]:
            row = POLine(
                po_number=po["number"],
                line_no=ln["line_no"],
                description=ln["description"],
                hsn=ln["hsn"],
                qty=ln["qty"],
                unit_price=Decimal(ln["unit_price"]),
            )
            session.add(row)
            lines_by_key[(po["number"], ln["line_no"])] = row
        session.flush()
        for rc in po["received"]:
            session.add(
                ReceiptLine(
                    po_line_id=lines_by_key[(po["number"], rc["line_no"])].id, qty=rc["qty"]
                )
            )
    session.flush()
    for h in data["history"]:
        posted = PostedInvoice(
            vendor_id=h["vendor_key"],
            invoice_number=h["invoice_number"],
            invoice_number_norm=norm_invoice_number(h["invoice_number"]),
            invoice_date=date.fromisoformat(h["invoice_date"]),
            po_number=h["po_number"],
            subtotal=Decimal(h["subtotal"]),
            total=Decimal(h["total"]),
            line_fingerprint=fingerprint(
                [(ln["qty"], Decimal(ln["unit_price"])) for ln in h["lines"]]
            ),
            source="history",
            paid_on=date.fromisoformat(h["paid_on"]) if h.get("paid_on") else None,
        )
        session.add(posted)
        session.flush()
        for ln in h["lines"]:
            if h["po_number"] and ln.get("po_line_no"):
                session.add(
                    LedgerEntry(
                        po_line_id=lines_by_key[(h["po_number"], ln["po_line_no"])].id,
                        posted_invoice_id=posted.id,
                        qty=ln["qty"],
                        amount=Decimal(ln["amount"]),
                    )
                )
    session.flush()


def seed_if_empty(session: Session) -> bool:
    if session.scalar(select(func.count()).select_from(Vendor)):
        return False
    seed(session)
    return True


def reset_demo(session: Session, keep_runs: bool = False) -> None:
    """Wipe every posting and reseed master data. Runs and events are wiped too, unless
    keep_runs (the eval keeps run history so the scorecard can show every case)."""
    models: tuple[Any, ...] = (
        LedgerEntry,
        PostedInvoice,
        RejectedInvoice,
        ReceiptLine,
        POLine,
        PurchaseOrder,
        VendorBankAccount,
        VendorSender,
        Vendor,
    )
    if not keep_runs:
        models += (Event, Run)
    for model in models:
        session.execute(delete(model))
    session.flush()
    seed(session)
