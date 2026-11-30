"""Read-only master data and policy for the UI, plus a guarded demo reset."""

import hmac
from typing import Any

from fastapi import APIRouter, Header, HTTPException
from sqlalchemy import func, select

from app import policy as policy_mod
from app.config import get_settings
from app.db import session_scope
from app.master import LedgerEntry, POLine, PostedInvoice, PurchaseOrder, ReceiptLine, Vendor
from app.seed import reset_demo

router = APIRouter(tags=["admin"])


@router.get("/policy")
def get_policy() -> dict[str, Any]:
    with session_scope() as s:
        version, pol, text = policy_mod.active(s)
        return {"version": version, "yaml": text, "policy": pol.model_dump(mode="json")}


@router.get("/master/purchase-orders")
def purchase_orders() -> list[dict[str, Any]]:
    """Each PO with ordered, received and billed quantities per line: the live ledger view."""
    with session_scope() as s:
        out = []
        for po in s.scalars(select(PurchaseOrder).order_by(PurchaseOrder.number)):
            vendor = s.get(Vendor, po.vendor_id)
            lines = []
            for pl in s.scalars(
                select(POLine).where(POLine.po_number == po.number).order_by(POLine.line_no)
            ):
                billed = (
                    s.scalar(
                        select(func.coalesce(func.sum(LedgerEntry.qty), 0)).where(
                            LedgerEntry.po_line_id == pl.id
                        )
                    )
                    or 0
                )
                received = (
                    s.scalar(
                        select(func.coalesce(func.sum(ReceiptLine.qty), 0)).where(
                            ReceiptLine.po_line_id == pl.id
                        )
                    )
                    or 0
                )
                lines.append(
                    {
                        "line_no": pl.line_no,
                        "description": pl.description,
                        "qty": pl.qty,
                        "unit_price": str(pl.unit_price),
                        "received": int(received),
                        "billed": int(billed),
                    }
                )
            out.append(
                {
                    "number": po.number,
                    "vendor": vendor.name if vendor else po.vendor_id,
                    "status": po.status,
                    "lines": lines,
                }
            )
        return out


@router.get("/master/vendors")
def vendors() -> list[dict[str, Any]]:
    with session_scope() as s:
        return [
            {"id": v.id, "name": v.name, "gstin": v.gstin, "status": v.status}
            for v in s.scalars(select(Vendor).order_by(Vendor.name))
        ]


@router.get("/master/posted-invoices")
def posted() -> list[dict[str, Any]]:
    with session_scope() as s:
        return [
            {
                "invoice_number": p.invoice_number,
                "vendor_id": p.vendor_id,
                "invoice_date": p.invoice_date.isoformat(),
                "po_number": p.po_number,
                "total": str(p.total),
                "source": p.source,
                "run_id": p.run_id,
            }
            for p in s.scalars(select(PostedInvoice).order_by(PostedInvoice.invoice_date.desc()))
        ]


@router.post("/admin/reset-demo")
def reset(
    keep_runs: bool = False, x_admin_token: str | None = Header(default=None)
) -> dict[str, Any]:
    """Wipe runs and postings and reseed. Hidden (404) unless local, or the admin token matches."""
    s = get_settings()
    token_ok = bool(
        s.admin_token and x_admin_token and hmac.compare_digest(x_admin_token, s.admin_token)
    )
    allowed = s.env == "local" or token_ok
    if not allowed:
        raise HTTPException(404, "Not found")
    with session_scope() as db:
        reset_demo(db, keep_runs=keep_runs)
    return {"ok": True}
