"""Outside-style test files: invoices NOT made by our main template, plus hostile/odd files.

Usage (repo root):  engine/.venv/bin/python eval/world/outside.py
Writes eval/data/outside/*. There's no ground truth on purpose: the point is to see what the
system does with a file it wasn't built around. Each must end in a decision with a reason and
a question, never an error page.
"""

import io
import random
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "eval" / "world"))
sys.path.insert(0, str(ROOT / "engine"))

import pypdfium2 as pdfium  # noqa: E402
from PIL import Image, ImageEnhance, ImageFilter  # noqa: E402
from reportlab.lib.pagesizes import LETTER  # noqa: E402
from reportlab.pdfgen.canvas import Canvas  # noqa: E402

import render  # noqa: E402

OUT = ROOT / "eval" / "data" / "outside"


def us_invoice() -> bytes:
    """A US-style invoice: unknown vendor, EIN not GSTIN, USD, sales tax, no PO number."""
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=LETTER)
    w, h = LETTER
    c.setFont("Times-Bold", 22)
    c.drawString(54, h - 70, "Acme Office Supplies, Inc.")
    c.setFont("Times-Roman", 10)
    for i, ln in enumerate(["1200 Market Street, Suite 400", "San Francisco, CA 94103", "EIN 94-3256781"]):
        c.drawString(54, h - 88 - i * 13, ln)
    c.setFont("Times-Bold", 14)
    c.drawRightString(w - 54, h - 70, "INVOICE #A-20417")
    c.setFont("Times-Roman", 10)
    c.drawRightString(w - 54, h - 88, "Date: 11/24/2026")
    c.drawRightString(w - 54, h - 101, "Terms: Net 15")
    c.drawString(54, h - 150, "Bill To: Northline Components Pvt Ltd, Gurugram, India")
    y = h - 190
    for desc, qty, price in [("Copy paper, letter, 10-ream case", 12, 48.99), ("Toner cartridge HP 58A", 4, 112.50)]:
        c.drawString(54, y, desc)
        c.drawRightString(380, y, str(qty))
        c.drawRightString(460, y, f"${price:,.2f}")
        c.drawRightString(w - 54, y, f"${qty * price:,.2f}")
        y -= 16
    sub = 12 * 48.99 + 4 * 112.50
    tax = round(sub * 0.08625, 2)
    for label, val in [("Subtotal", sub), ("Sales tax (8.625%)", tax), ("Total due (USD)", sub + tax)]:
        y -= 16
        c.drawRightString(460, y, label)
        c.drawRightString(w - 54, y, f"${val:,.2f}")
    c.showPage()
    c.save()
    return buf.getvalue()


def plain_text_invoice() -> bytes:
    """A known vendor, produced by a completely different PDF generator (macOS cupsfilter)."""
    text = """SHARMA STEEL & FASTENERS
14/2 Mathura Road, Sector 27, Faridabad, Haryana 121003
GSTIN: 06ABSFS7310K1ZQ

TAX INVOICE
Invoice No: SSF/2026/0447
Invoice Date: 29/11/2026
PO Number: PO-1071

Bill to: Northline Components Pvt Ltd, GSTIN 06AAKCN4821M1Z5

Description                       HSN    Qty    Rate      Amount
Hex bolts M10 x 50, zinc plated   7318   300    9.80     2940.00
Plain washers M10                 7318   300    0.95      285.00

Subtotal                                                 3225.00
CGST 9%                                                   290.25
SGST 9%                                                   290.25
Total                                                    3805.50

Account No: 50200048213371   IFSC: HDFC0001234
"""
    with tempfile.TemporaryDirectory() as d:
        src = Path(d) / "inv.txt"
        src.write_text(text)
        return subprocess.run(["cupsfilter", str(src)], capture_output=True, check=True).stdout


def multipage_invoice() -> bytes:
    """Two pages: header and lines on page 1, totals and bank details on page 2."""
    inv = render.Invoice(
        "x", "kaveri", "KE/1230", "29/11/2026", "PO-1063",
        [render.Line("Copper cable 2.5 sq mm FRLS, 90 m coil", "8544", 30, render.Decimal("2450.00")),
         render.Line("MCB 32A double pole", "8536", 60, render.Decimal("418.00"))],
        "inter",
    )
    one = render.draw(inv)
    doc = pdfium.PdfDocument(one)
    # Page 2: a plain continuation sheet carrying the totals and bank lines again.
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=render.A4)
    c.setFont("Helvetica", 10)
    c.drawString(42, 780, "KE/1230 - continued (page 2 of 2)")
    c.drawString(42, 750, f"Subtotal: {render.inr(inv.subtotal)}   IGST 18%: {render.inr(inv.taxes()[0][2])}   Total: {render.inr(inv.total)}")
    c.drawString(42, 730, "Goods once sold will not be taken back. Subject to Chennai jurisdiction.")
    c.showPage()
    c.save()
    doc.import_pages(pdfium.PdfDocument(buf.getvalue()))
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def photo(pdf: bytes, fmt: str) -> bytes:
    """A phone-photo-like image of a printed invoice: tilt, uneven light, slight blur."""
    img = pdfium.PdfDocument(pdf)[0].render(scale=2.2, fill_color=(255, 255, 255, 255)).to_pil().convert("RGB")
    img = img.rotate(random.Random(7).uniform(2.0, 3.0), expand=True, fillcolor=(238, 236, 230))
    img = ImageEnhance.Brightness(img).enhance(0.93)
    img = ImageEnhance.Contrast(img).enhance(0.9).filter(ImageFilter.GaussianBlur(0.8))
    out = io.BytesIO()
    img.save(out, format=fmt, quality=82) if fmt == "JPEG" else img.save(out, format=fmt)
    return out.getvalue()


def encrypted(pdf_text: str) -> bytes:
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=render.A4, encrypt="vendor-secret")
    c.drawString(72, 760, pdf_text)
    c.showPage()
    c.save()
    return buf.getvalue()


def long_pdf(pages: int) -> bytes:
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=render.A4)
    for p in range(1, pages + 1):
        c.drawString(72, 760, f"Statement of delivery notes - page {p} of {pages}")
        c.showPage()
    c.save()
    return buf.getvalue()


def _expected(inv: "render.Invoice") -> dict:
    v = render.VENDORS[inv.vendor]
    return {
        "invoice_number": inv.number,
        "invoice_date": inv.date,
        "po_number": inv.po,
        "vendor_gstin": v.gstin,
        "subtotal": str(inv.subtotal),
        "total": str(inv.total),
        "line_amounts": [str(ln.amount) for ln in inv.lines],
    }


def expected() -> dict:
    """What each approvable outside file really says, so an approval can be verified."""
    by_file = {i.file: i for i in render.invoices()}
    plain = render.Invoice(
        "x", "sharma", "SSF/2026/0447", "29/11/2026", "PO-1071",
        [render.Line("Hex bolts M10 x 50, zinc plated", "7318", 300, render.Decimal("9.80")),
         render.Line("Plain washers M10", "7318", 300, render.Decimal("0.95"))], "intra",
    )
    two = render.Invoice(
        "x", "kaveri", "KE/1230", "29/11/2026", "PO-1063",
        [render.Line("Copper cable 2.5 sq mm FRLS, 90 m coil", "8544", 30, render.Decimal("2450.00")),
         render.Line("MCB 32A double pole", "8536", 60, render.Decimal("418.00"))], "inter",
    )
    return {
        "phone_photo.jpg": _expected(by_file["inv_clean_igst.pdf"]),
        "page_scan.png": _expected(render.invoices()[0]),
        "plain_text_known_vendor.pdf": _expected(plain),
        "two_page_invoice.pdf": _expected(two),
    }


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    clean = (ROOT / "eval" / "data" / "invoices" / "inv_clean_igst.pdf").read_bytes()
    files = {
        "us_invoice_no_gstin.pdf": us_invoice(),
        "plain_text_known_vendor.pdf": plain_text_invoice(),
        "two_page_invoice.pdf": multipage_invoice(),
        "phone_photo.jpg": photo(clean, "JPEG"),
        "page_scan.png": photo(render.draw(render.invoices()[0]), "PNG"),
        "password_protected.pdf": encrypted("Tax Invoice SSF/2026/0499"),
        "truncated.pdf": clean[: len(clean) // 2],
        "forty_pages.pdf": long_pdf(40),
    }
    for name, data in files.items():
        (OUT / name).write_bytes(data)
        print(f"  {name:30} {len(data) / 1024:7.1f} KB")
    import json

    (OUT / "expected.json").write_text(json.dumps(expected(), indent=2))


if __name__ == "__main__":
    main()
