"""Reader B: Amazon Textract AnalyzeExpense, an independent reader of a different kind.

Why it's here (doc 02 §5): its errors are uncorrelated with a VLM's, it can't be prompt-injected,
and its WORD blocks (with positions) give scans a grounding layer. Each page is sent as a PNG
rendered on white (transparent PNGs returned nothing in the 30 Nov smoke test).
"""

import re
import time
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.config import get_settings
from app.pipeline.textlayer import Word
from app.readers.aws import client
from app.storage import page_png

# Textract's normalised types → our field names.
SUMMARY_MAP = {
    "INVOICE_RECEIPT_ID": "invoice_number",
    "INVOICE_RECEIPT_DATE": "invoice_date",
    "DUE_DATE": "due_date",
    "PO_NUMBER": "po_number",
    "VENDOR_NAME": "vendor_name",
    "VENDOR_GST_NUMBER": "vendor_gstin",
    "RECEIVER_NAME": "buyer_name",
    "RECEIVER_GST_NUMBER": "buyer_gstin",
    "SUBTOTAL": "subtotal",
    "TOTAL": "total",
}
# Fields Textract only reports as OTHER, recognised by the printed label.
# Bump when parsing changes: cached reads are stored parsed, so a new version re-reads (1 Dec: v2
# added the total and taxable-value labels, which Indian layouts print and Textract leaves untyped).
PARSER_VERSION = "expense-v2"

LABEL_MAP = [
    (
        re.compile(
            r"\b(grand\s+total|invoice\s+total|total\s+amount|amount\s+payable|net\s+payable)\b",
            re.I,
        ),
        "total",
    ),
    (re.compile(r"\b(taxable\s+(value|amount)|sub\s*-?\s*total)\b", re.I), "subtotal"),
    (re.compile(r"\b(a/?c|account)\s*(no|number|#)?\b", re.I), "bank_account"),
    (re.compile(r"\bifsc\b", re.I), "ifsc"),
    (re.compile(r"\bgstin\b", re.I), "gstin_labelled"),
]
LINE_MAP = {
    "ITEM": "description",
    "QUANTITY": "quantity",
    "UNIT_PRICE": "unit_price",
    "PRICE": "amount",
}


@dataclass
class ReaderBResult:
    fields: dict[str, dict[str, Any]] = field(default_factory=dict)  # name → {value, confidence}
    lines: list[dict[str, str | None]] = field(default_factory=list)
    taxes: list[dict[str, str | None]] = field(default_factory=list)
    words: list[Word] = field(default_factory=list)
    pages: int = 0
    # The invoice number Textract found on each page: a second, layout-independent bundle signal.
    page_invoice_ids: dict[str, str] = field(default_factory=dict)
    usd: Decimal = Decimal("0")
    latency_ms: int = 0

    def to_json(self) -> dict[str, Any]:
        return {
            "fields": self.fields,
            "lines": self.lines,
            "taxes": self.taxes,
            "words": [w.__dict__ for w in self.words],
            "pages": self.pages,
            "page_invoice_ids": self.page_invoice_ids,
        }

    @classmethod
    def from_json(cls, d: dict[str, Any]) -> "ReaderBResult":
        return cls(
            fields=d["fields"],
            lines=d["lines"],
            taxes=d["taxes"],
            words=[Word(**w) for w in d["words"]],
            pages=d["pages"],
            page_invoice_ids=d.get("page_invoice_ids", {}),  # absent in reads cached before 1 Dec
        )


def estimate_usd(pages: int) -> Decimal:
    return get_settings().textract_usd_per_page * pages


def _text(node: dict[str, Any] | None) -> str | None:
    t = (node or {}).get("Text")
    return t.strip() if isinstance(t, str) and t.strip() else None


def _parse_page(resp: dict[str, Any], page_no: int, out: ReaderBResult) -> None:
    gstins: list[str] = []
    for doc in resp.get("ExpenseDocuments", []):
        for f in doc.get("SummaryFields", []):
            ftype = (f.get("Type") or {}).get("Text", "")
            value = _text(f.get("ValueDetection"))
            conf = (f.get("ValueDetection") or {}).get("Confidence", 0.0)
            label = _text(f.get("LabelDetection")) or ""
            if not value:
                continue
            if ftype == "INVOICE_RECEIPT_ID":
                out.page_invoice_ids.setdefault(str(page_no), value)
            name = SUMMARY_MAP.get(ftype)
            if ftype == "TAX":
                out.taxes.append({"label": label, "amount": value})
                continue
            if ftype == "TAX_PAYER_ID" or (name is None and ftype == "OTHER"):
                for pattern, mapped in LABEL_MAP:
                    if pattern.search(label):
                        name = mapped
                        break
            if name == "gstin_labelled" or ftype == "TAX_PAYER_ID":
                gstins.append(value)
                continue
            if name and name not in out.fields:
                out.fields[name] = {"value": value, "confidence": round(float(conf), 1)}
        for group in doc.get("LineItemGroups", []):
            for item in group.get("LineItems", []):
                row: dict[str, str | None] = {}
                for e in item.get("LineItemExpenseFields", []):
                    key = LINE_MAP.get((e.get("Type") or {}).get("Text", ""))
                    if key:
                        row[key] = _text(e.get("ValueDetection"))
                if row:
                    out.lines.append(row)
        for b in doc.get("Blocks", []):
            if b.get("BlockType") == "WORD" and b.get("Text"):
                bb = b["Geometry"]["BoundingBox"]
                out.words.append(
                    Word(
                        text=b["Text"],
                        page=page_no,
                        x0=bb["Left"],
                        top=bb["Top"],
                        x1=bb["Left"] + bb["Width"],
                        bottom=bb["Top"] + bb["Height"],
                    )
                )
    # GSTINs printed with a plain "GSTIN:" label: the first is the vendor's (letterhead), the
    # second the buyer's, unless Textract already typed them.
    if gstins and "vendor_gstin" not in out.fields:
        out.fields["vendor_gstin"] = {"value": gstins[0], "confidence": 0.0}
    if len(gstins) > 1 and "buyer_gstin" not in out.fields:
        out.fields["buyer_gstin"] = {"value": gstins[1], "confidence": 0.0}


def analyze(sha256: str, pages: int) -> ReaderBResult:
    s = get_settings()
    n = min(pages, s.reader_a_max_pages)
    tx = client("textract", attempts=2)
    out = ReaderBResult(pages=n)
    started = time.monotonic()
    for p in range(1, n + 1):
        resp = tx.analyze_expense(Document={"Bytes": page_png(sha256, p, dpi=200).read_bytes()})
        _parse_page(resp, p, out)
    out.usd = s.textract_usd_per_page * n
    out.latency_ms = int((time.monotonic() - started) * 1000)
    return out
