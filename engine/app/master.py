"""Systems of record the decisions are checked against: vendor master, POs, goods receipts,
posted invoices and the PO ledger. A real deployment swaps these tables for an ERP adapter.
"""

from datetime import UTC, date, datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    Date,
    DateTime,
    ForeignKey,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _now() -> datetime:
    return datetime.now(UTC)


class Vendor(Base):
    __tablename__ = "vendors"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    gstin: Mapped[str] = mapped_column(String(15), unique=True, index=True)
    status: Mapped[str] = mapped_column(
        String(16), default="approved"
    )  # approved|on_hold|blocked|inactive


class VendorBankAccount(Base):
    __tablename__ = "vendor_bank_accounts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), index=True)
    account: Mapped[str] = mapped_column(String(34))
    ifsc: Mapped[str] = mapped_column(String(11))
    verified: Mapped[bool] = mapped_column(Boolean, default=True)


class VendorSender(Base):
    """Where a vendor's invoices come from by email: its domains and known sender addresses."""

    __tablename__ = "vendor_senders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), index=True)
    kind: Mapped[str] = mapped_column(String(8))  # domain | address
    value: Mapped[str] = mapped_column(String(255), index=True)


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"

    number: Mapped[str] = mapped_column(String(32), primary_key=True)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), index=True)
    currency: Mapped[str] = mapped_column(String(3), default="INR")
    status: Mapped[str] = mapped_column(String(16), default="open")  # open | closed


class POLine(Base):
    __tablename__ = "po_lines"
    __table_args__ = (UniqueConstraint("po_number", "line_no"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    po_number: Mapped[str] = mapped_column(ForeignKey("purchase_orders.number"), index=True)
    line_no: Mapped[int] = mapped_column(Integer)
    description: Mapped[str] = mapped_column(String(255))
    hsn: Mapped[str] = mapped_column(String(16), default="")
    qty: Mapped[int] = mapped_column(Integer)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(14, 4))


class ReceiptLine(Base):
    """Goods received against a PO line (the third leg of a 3-way match)."""

    __tablename__ = "receipt_lines"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    po_line_id: Mapped[int] = mapped_column(ForeignKey("po_lines.id"), index=True)
    qty: Mapped[int] = mapped_column(Integer)
    received_on: Mapped[date | None] = mapped_column(Date, nullable=True)


class PostedInvoice(Base):
    """An invoice accepted for payment: seeded history, or an approval by Proofline.

    Backstop: one posting per (vendor, normalised invoice number). If the duplicate screen ever
    misses, the post itself fails closed. Credit notes are never posted here.
    """

    __tablename__ = "posted_invoices"
    __table_args__ = (UniqueConstraint("vendor_id", "invoice_number_norm"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    vendor_id: Mapped[str] = mapped_column(ForeignKey("vendors.id"), index=True)
    invoice_number: Mapped[str] = mapped_column(String(64))
    invoice_number_norm: Mapped[str] = mapped_column(String(64), index=True)
    invoice_date: Mapped[date] = mapped_column(Date)
    po_number: Mapped[str | None] = mapped_column(String(32), nullable=True)
    subtotal: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    total: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    line_fingerprint: Mapped[str] = mapped_column(Text, default="")
    source: Mapped[str] = mapped_column(String(16))  # history | proofline
    document_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    run_id: Mapped[str | None] = mapped_column(String(32), nullable=True)
    paid_on: Mapped[date | None] = mapped_column(Date, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class LedgerEntry(Base):
    """Append-only consumption of PO lines by posted invoices."""

    __tablename__ = "ledger_entries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    po_line_id: Mapped[int] = mapped_column(ForeignKey("po_lines.id"), index=True)
    posted_invoice_id: Mapped[int] = mapped_column(ForeignKey("posted_invoices.id"), index=True)
    qty: Mapped[int] = mapped_column(Integer)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class PolicyVersion(Base):
    __tablename__ = "policies"

    version: Mapped[int] = mapped_column(Integer, primary_key=True)
    yaml: Mapped[str] = mapped_column(Text)
    author: Mapped[str] = mapped_column(String(64), default="system")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class RejectedInvoice(Base):
    """A reviewer closed a hold as rejected. Sticky: a re-run of the same file, or another copy of
    the same invoice (vendor GSTIN + invoice number), is rejected again with who and why."""

    __tablename__ = "rejected_invoices"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    document_id: Mapped[str] = mapped_column(String(32), index=True)
    vendor_gstin: Mapped[str] = mapped_column(String(15), default="", index=True)
    invoice_number_norm: Mapped[str] = mapped_column(String(64), default="", index=True)
    invoice_number: Mapped[str] = mapped_column(String(64), default="")
    run_id: Mapped[str] = mapped_column(String(32))
    reviewer: Mapped[str] = mapped_column(String(80))
    reason: Mapped[str] = mapped_column(Text)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
