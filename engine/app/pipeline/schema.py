"""What a reader must return. Narrow on purpose (doc 02 §5): fields + lines + taxes.

Every value carries `source_text`: the characters exactly as printed, so grounding can find
them on the page. Readers never compute; arithmetic is done in code.
"""

from typing import Literal

from pydantic import BaseModel, Field, field_validator

DocType = Literal["invoice", "credit_note", "reminder", "statement", "quote", "other"]


class Value(BaseModel):
    value: str | None = None
    source_text: str | None = None

    @field_validator("value", "source_text", mode="before")
    @classmethod
    def _numbers_as_text(cls, v: object) -> object:
        # A reader sometimes writes 18 instead of "18". That's the same value; rejecting the whole
        # read over it made a 24-line invoice fail safe on 2 Dec. Booleans aren't values, so no.
        if isinstance(v, int | float) and not isinstance(v, bool):
            return str(v)
        return v


class LineItem(BaseModel):
    description: Value = Field(default_factory=Value)
    hsn: Value = Field(default_factory=Value)
    quantity: Value = Field(default_factory=Value)
    unit_price: Value = Field(default_factory=Value)
    amount: Value = Field(default_factory=Value)


class TaxLine(BaseModel):
    type: Value = Field(default_factory=Value)  # CGST | SGST | IGST | VAT | Sales tax
    rate_percent: Value = Field(default_factory=Value)
    amount: Value = Field(default_factory=Value)


HEADER_FIELDS = (
    "invoice_number",
    "invoice_date",
    "due_date",
    "po_number",
    "vendor_name",
    "vendor_gstin",
    "buyer_name",
    "buyer_gstin",
    "currency",
    "subtotal",
    "total",
    "bank_account",
    "ifsc",
)


class Extraction(BaseModel):
    document_type: DocType = "other"
    invoice_number: Value = Field(default_factory=Value)
    invoice_date: Value = Field(default_factory=Value)
    due_date: Value = Field(default_factory=Value)
    po_number: Value = Field(default_factory=Value)
    vendor_name: Value = Field(default_factory=Value)
    vendor_gstin: Value = Field(default_factory=Value)
    buyer_name: Value = Field(default_factory=Value)
    buyer_gstin: Value = Field(default_factory=Value)
    currency: Value = Field(default_factory=Value)
    subtotal: Value = Field(default_factory=Value)
    total: Value = Field(default_factory=Value)
    bank_account: Value = Field(default_factory=Value)
    ifsc: Value = Field(default_factory=Value)
    lines: list[LineItem] = Field(default_factory=list)
    taxes: list[TaxLine] = Field(default_factory=list)
