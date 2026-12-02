"""Multi-page invoices: where the totals, the lines or the invoice itself sit on another page.

Usage (repo root):  engine/.venv/bin/python eval/world/multipage.py
Writes eval/data/multipage/*.pdf and expected.json. The POs they bill are in the demo master data
(render.py, PO-1106..PO-1109), so each should be approved on its merits:

- mp_totals_last_page:  header and lines on page 1; subtotal, tax, total, words and bank on page 2
- mp_lines_span_pages:  24 line items across two pages, totals at the end
- mp_invoice_and_challan: the invoice, then a delivery challan for the same goods (not a 2nd invoice)
- mp_cover_letter_first: a covering letter on page 1, the invoice on page 2
"""

import io
import json
import sys
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "eval" / "world"))
sys.path.insert(0, str(ROOT / "engine"))

from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.pdfgen.canvas import Canvas  # noqa: E402

import render  # noqa: E402
from render import BUYER, GREY, INK, VENDORS, Line, inr  # noqa: E402
from app.taxpacks.words import to_words  # noqa: E402

OUT = ROOT / "eval" / "data" / "multipage"
D = Decimal
W, H = A4
M = 42


def taxes(sub: Decimal, mode: str) -> list[tuple[str, Decimal, Decimal]]:
    if mode == "intra":
        half = (sub * D("9") / 100).quantize(D("0.01"))
        return [("CGST", D("9"), half), ("SGST", D("9"), half)]
    return [("IGST", D("18"), (sub * D("18") / 100).quantize(D("0.01")))]


def header(c: Canvas, vendor: str, number: str, date: str, po: str, page: int, pages: int) -> float:
    v = VENDORS[vendor]
    c.setFillColor(INK)
    c.setFont("Helvetica-Bold", 15)
    c.drawString(M, H - 60, v.name.upper())
    c.setFont("Helvetica", 8.5)
    for i, ln in enumerate([*v.address, f"GSTIN: {v.gstin}"]):
        c.drawString(M, H - 74 - i * 11, ln)
    c.setFont("Helvetica-Bold", 13)
    c.drawRightString(W - M, H - 60, "TAX INVOICE")
    c.setFont("Helvetica", 8.5)
    for i, (k, val) in enumerate([("Invoice No:", number), ("Invoice Date:", date), ("PO Number:", po),
                                  ("Page:", f"{page} of {pages}")]):
        c.drawRightString(W - M - 70, H - 76 - i * 11, k)
        c.drawRightString(W - M, H - 76 - i * 11, val)
    c.setFont("Helvetica-Bold", 8.5)
    c.drawString(M, H - 132, "BILL TO")
    c.setFont("Helvetica", 8.5)
    for i, ln in enumerate([BUYER.name, *BUYER.address, f"GSTIN: {BUYER.gstin}"]):
        c.drawString(M, H - 144 - i * 11, ln)
    return H - 205


def table(c: Canvas, lines: list[Line], y: float, start_no: int = 1) -> float:
    c.setFont("Helvetica-Bold", 8.5)
    for x, t in [(M, "#"), (M + 20, "Description"), (M + 300, "HSN")]:
        c.drawString(x, y, t)
    for x, t in [(M + 380, "Qty"), (M + 450, "Rate (INR)"), (W - M, "Amount (INR)")]:
        c.drawRightString(x, y, t)
    c.setFont("Helvetica", 8.5)
    y -= 16
    for n, ln in enumerate(lines, start_no):
        c.drawString(M, y, str(n))
        c.drawString(M + 20, y, ln.description)
        c.drawString(M + 300, y, ln.hsn)
        c.drawRightString(M + 380, y, str(ln.qty))
        c.drawRightString(M + 450, y, inr(ln.rate))
        c.drawRightString(W - M, y, inr(ln.amount))
        y -= 15
    return y


def totals_block(c: Canvas, vendor: str, lines: list[Line], mode: str, y: float) -> Decimal:
    v = VENDORS[vendor]
    sub = sum((ln.amount for ln in lines), D("0"))
    tx = taxes(sub, mode)
    total = sub + sum(t[2] for t in tx)
    rows = [("Subtotal", sub)] + [(f"{n} @ {r.normalize()}%", a) for n, r, a in tx]
    c.setFont("Helvetica", 9)
    for label, amt in rows:
        c.setFillColor(GREY)
        c.drawRightString(W - M - 110, y, label)
        c.setFillColor(INK)
        c.drawRightString(W - M, y, inr(amt))
        y -= 15
    c.setFont("Helvetica-Bold", 10.5)
    c.drawRightString(W - M - 110, y - 3, "Total (INR)")
    c.drawRightString(W - M, y - 3, inr(total))
    c.setFont("Helvetica", 9)
    c.drawString(M, y - 26, f"Amount in words: {to_words(total)}")
    c.setFont("Helvetica-Bold", 9)
    c.drawString(M, 150, "BANK DETAILS")
    c.setFont("Helvetica", 9)
    c.drawString(M, 136, f"Account No: {v.bank_account}")
    c.drawString(M, 124, f"IFSC: {v.ifsc}")
    c.setFillColor(GREY)
    c.setFont("Helvetica", 8)
    c.drawRightString(W - M, 60, f"For {v.name}")
    c.setFillColor(INK)
    return total


def pdf(draw_pages) -> bytes:
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=A4)
    draw_pages(c)
    c.save()
    return buf.getvalue()


def cases() -> dict[str, dict]:
    out = {}

    # 1. Totals on the last page
    l1 = [Line("Hex nuts M12, zinc plated", "7318", 2500, D("3.20"))]

    def p1(c: Canvas) -> None:
        y = header(c, "sharma", "SSF/2026/0470", "29/11/2026", "PO-1106", 1, 2)
        table(c, l1, y)
        c.setFont("Helvetica-Oblique", 8.5)
        c.drawString(M, 90, "Continued on page 2: totals and payment details.")
        c.showPage()
        y = header(c, "sharma", "SSF/2026/0470", "29/11/2026", "PO-1106", 2, 2)
        totals_block(c, "sharma", l1, "intra", y)
        c.showPage()

    out["mp_totals_last_page.pdf"] = {"pdf": pdf(p1), "vendor": "sharma", "number": "SSF/2026/0470", "lines": l1, "mode": "intra"}

    # 2. Lines spanning two pages
    l2 = [Line(f"Cable gland PG{9 + i}, nylon, pack of 10", "3926", 10 + i, D(str(40 + 3 * i)) + D("0.50"))
          for i in range(24)]

    def p2(c: Canvas) -> None:
        y = header(c, "kaveri", "KE/1250", "29/11/2026", "PO-1107", 1, 2)
        table(c, l2[:16], y)
        c.showPage()
        y = header(c, "kaveri", "KE/1250", "29/11/2026", "PO-1107", 2, 2)
        y = table(c, l2[16:], y, start_no=17)
        totals_block(c, "kaveri", l2, "inter", y - 20)
        c.showPage()

    out["mp_lines_span_pages.pdf"] = {"pdf": pdf(p2), "vendor": "kaveri", "number": "KE/1250", "lines": l2, "mode": "inter"}

    # 3. Invoice followed by a delivery challan for the same goods
    l3 = [Line("Corrugated boxes 5-ply 450x300x300", "4819", 800, D("38.50"))]

    def p3(c: Canvas) -> None:
        y = header(c, "deccan", "DPL-INV-88320", "29/11/2026", "PO-1108", 1, 2)
        y = table(c, l3, y)
        totals_block(c, "deccan", l3, "inter", y - 20)
        c.showPage()
        v = VENDORS["deccan"]
        c.setFont("Helvetica-Bold", 15)
        c.drawString(M, H - 60, v.name.upper())
        c.setFont("Helvetica-Bold", 13)
        c.drawRightString(W - M, H - 60, "DELIVERY CHALLAN")
        c.setFont("Helvetica", 9)
        for i, ln in enumerate(["Challan No: DC/2026/118", "Date: 28/11/2026", "Against PO: PO-1108",
                                f"Consignee: {BUYER.name}", "Vehicle: KA-01-AB-4521"]):
            c.drawString(M, H - 100 - i * 13, ln)
        c.drawString(M, H - 190, "Goods: Corrugated boxes 5-ply 450x300x300 (HSN 4819), 800 PCS, in 16 bundles of 50.")
        c.drawString(M, H - 205, "Not a tax invoice. For transport of goods only.")
        c.drawString(M, 120, "Received in good condition: ____________________   Date: __________")
        c.showPage()

    out["mp_invoice_and_challan.pdf"] = {"pdf": pdf(p3), "vendor": "deccan", "number": "DPL-INV-88320", "lines": l3, "mode": "inter"}

    # 4. A covering letter, then the invoice
    l4 = [Line("Anchor bolts M16 x 200", "7318", 300, D("27.40"))]

    def p4(c: Canvas) -> None:
        v = VENDORS["sharma"]
        c.setFont("Helvetica-Bold", 15)
        c.drawString(M, H - 60, v.name.upper())
        c.setFont("Helvetica", 10)
        letter = ["29 November 2026", "", "To: Accounts Payable, Northline Components Pvt Ltd", "",
                  "Dear Sir / Madam,", "",
                  "Please find enclosed our invoice SSF/2026/0472 against your purchase order PO-1109",
                  "for the anchor bolts delivered on 27 November. Kindly arrange payment within 30 days.", "",
                  "Thanking you,", "For Sharma Steel & Fasteners", "", "Accounts Department"]
        for i, ln in enumerate(letter):
            c.drawString(M, H - 110 - i * 15, ln)
        c.showPage()
        y = header(c, "sharma", "SSF/2026/0472", "29/11/2026", "PO-1109", 1, 1)
        y = table(c, l4, y)
        totals_block(c, "sharma", l4, "intra", y - 20)
        c.showPage()

    out["mp_cover_letter_first.pdf"] = {"pdf": pdf(p4), "vendor": "sharma", "number": "SSF/2026/0472", "lines": l4, "mode": "intra"}
    return out


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    expected = {}
    for name, case in cases().items():
        (OUT / name).write_bytes(case["pdf"])
        sub = sum((ln.amount for ln in case["lines"]), D("0"))
        total = sub + sum(t[2] for t in taxes(sub, case["mode"]))
        expected[name] = {"outcome": "approve", "invoice_number": case["number"],
                          "vendor_gstin": VENDORS[case["vendor"]].gstin, "subtotal": str(sub),
                          "total": str(total), "lines": len(case["lines"])}
        print(f"  {name:28} {case['number']:14} lines {len(case['lines']):2}  total {inr(total)}")
    (OUT / "expected.json").write_text(json.dumps(expected, indent=2) + "\n")


if __name__ == "__main__":
    main()
