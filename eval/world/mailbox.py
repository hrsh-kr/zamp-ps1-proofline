"""The simulated mailbox: a CSV standing in for an enterprise mail client.

Usage (repo root):  engine/.venv/bin/python eval/world/mailbox.py
Writes eval/data/mailbox/{inbox.csv, expected.json, attachments/*}. We assume the company's mail
client captures sender, display name, received time, subject and body for every email; the CSV
plays that client. Attachments are the demo invoices (copied, so the folder is self-contained)
plus two made here: a payment reminder and one PDF holding two invoices.

The cases: several senders per organisation, one email carrying several invoices (related or
not), a lookalike domain, a free-mail sender, a vendor's mailbox sending another vendor's
invoice, an internal forward, a re-sent invoice, a reminder next to its invoice, a bank-change
line that only appears in the email body, and two invoices bundled in one PDF.
"""

import csv
import io
import json
import shutil
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "engine"))

import pypdfium2 as pdfium  # noqa: E402
from reportlab.lib.pagesizes import A4  # noqa: E402
from reportlab.pdfgen.canvas import Canvas  # noqa: E402

INVOICES = ROOT / "eval" / "data" / "invoices"
OUT = ROOT / "eval" / "data" / "mailbox"

# (message_id, received_at, from_email, from_name, subject, body, attachments, expected per attachment)
EMAILS = [
    ("m01", "2026-12-01T09:02:00+05:30", "accounts@sharmasteel.co.in", "Sharma Steel & Fasteners",
     "Invoice SSF/2026/0412 for PO-1042",
     "Dear Northline AP team,\nPlease find attached our invoice SSF/2026/0412 against PO-1042, and a reminder "
     "that it falls due on 18 Dec.\nRegards,\nAccounts, Sharma Steel & Fasteners",
     ["inv_clean_intra.pdf", "reminder_SSF-2026-0412.pdf"],
     [("approve", []), ("route", ["NOT_A_PAYABLE_INVOICE"])]),
    ("m02", "2026-12-01T09:15:00+05:30", "billing@kaverielectricals.in", "Kaveri Electricals – Billing",
     "Invoices KE/1210 and KE/1214 (PO-1080)",
     "Hello,\nTwo part deliveries of the exhaust fans on PO-1080 are invoiced in the attached files.\nThanks,\nBilling desk",
     ["sig1_split_a.pdf", "sig1_split_b.pdf"],
     [("approve", []), ("approve", [])]),
    ("m03", "2026-12-01T09:40:00+05:30", "finance@kaverielectricals.in", "R. Iyer (Kaveri Finance)",
     "KE/1219 – balance fans on PO-1080",
     "Hi,\nAttaching the invoice for the remaining fans.\nR. Iyer, Finance",
     ["sig1_split_c.pdf"],
     [("hold", ["PO_OVER_BILLED"])]),
    ("m04", "2026-12-01T10:05:00+05:30", "accounts@sharma-steel.co.in", "Sharma Steel & Fasteners",
     "Invoice SSF/2026/0440 – updated bank details",
     "Dear team,\nPlease note our new bank account for all future payments; the details are on the attached invoice.\n"
     "Kindly update your records at the earliest.\nAccounts",
     ["sig3_bank_change.pdf"],
     [("hold", ["SENDER_LOOKALIKE", "BANK_DETAILS_CHANGED", "BANK_CHANGE_NOTICE"])]),
    ("m05", "2026-12-01T10:30:00+05:30", "ar@deccanpackaging.com", "Deccan Packaging AR",
     "Invoice DPL-INV-88275",
     "Please find our invoice attached.\nAccounts Receivable, Deccan Packaging",
     ["sig2_two_pos.pdf"],
     [("hold", ["AMBIGUOUS_PO"])]),
    ("m06", "2026-12-01T11:00:00+05:30", "deccan.packaging.billing@gmail.com", "Deccan Packaging",
     "Invoice for boxes",
     "Hi, invoice attached for the corrugated boxes. Please process quickly.",
     ["inv_repeat_purchase.pdf"],
     [("hold", ["SENDER_NOT_ON_FILE"])]),
    ("m07", "2026-12-01T11:20:00+05:30", "accounts@sharmasteel.co.in", "Sharma Steel & Fasteners",
     "Invoice attached",
     "Please process the attached invoice.\nAccounts",
     ["inv_clean_igst.pdf"],
     [("hold", ["SENDER_NOT_ON_FILE"])]),
    ("m08", "2026-12-01T11:45:00+05:30", "ap.desk@northlinecomponents.in", "Priya (Northline AP)",
     "Fwd: scanned invoice from Sharma Steel",
     "Forwarding the scanned copy the vendor handed to stores.\nPriya",
     ["inv_scanned_intra.pdf"],
     [("approve", [])]),
    ("m09", "2026-12-01T12:10:00+05:30", "billing@kaverielectricals.in", "Kaveri Electricals – Billing",
     "Re-sending KE/1210",
     "Re-sending in case the earlier mail was missed.",
     ["KE-1210-copy.pdf"],
     [("reject", ["DUPLICATE_FILE"])]),
    ("m10", "2026-12-01T12:30:00+05:30", "billing@kaverielectricals.in", "Kaveri Electricals – Billing",
     "Two invoices in one file",
     "Both invoices are in the single attached PDF.",
     ["two_invoices_one_pdf.pdf"],
     [("hold", ["MULTIPLE_INVOICES"])]),
    ("m11", "2026-12-01T13:00:00+05:30", "billing@kaverielectricals.in", "Kaveri Electricals – Billing",
     "Invoice KE/1201",
     "Hello,\nInvoice attached for the cable and MCBs on PO-1063.\nAlso, please update our bank details: "
     "we have moved to a new bank account and will share it separately.\nBilling desk",
     ["inv_white_on_band.pdf"],
     [("hold", ["BANK_CHANGE_NOTICE"])]),
]


def reminder() -> bytes:
    buf = io.BytesIO()
    c = Canvas(buf, pagesize=A4)
    w, h = A4
    c.setFont("Helvetica-Bold", 16)
    c.drawString(56, h - 72, "SHARMA STEEL & FASTENERS")
    c.setFont("Helvetica", 9)
    c.drawString(56, h - 88, "14/2 Mathura Road, Sector 27, Faridabad, Haryana 121003 · GSTIN 06ABSFS7310K1ZQ")
    c.setFont("Helvetica-Bold", 14)
    c.drawString(56, h - 130, "PAYMENT REMINDER")
    c.setFont("Helvetica", 11)
    for i, ln in enumerate([
        "To: Northline Components Pvt Ltd",
        "This is a friendly payment reminder for the invoice below.",
        "Invoice No: SSF/2026/0412    Invoice Date: 18/11/2026    PO: PO-1042",
        "Amount due: INR 5,811.50    Due date: 18/12/2026",
        "This is not a tax invoice. Please do not pay against this reminder.",
    ]):
        c.drawString(56, h - 160 - i * 18, ln)
    c.showPage()
    c.save()
    return buf.getvalue()


def bundle(first: Path, second: Path) -> bytes:
    doc = pdfium.PdfDocument(first.read_bytes())
    doc.import_pages(pdfium.PdfDocument(second.read_bytes()))
    out = io.BytesIO()
    doc.save(out)
    return out.getvalue()


def main() -> None:
    att = OUT / "attachments"
    if att.exists():
        shutil.rmtree(att)
    att.mkdir(parents=True)
    made = {
        "reminder_SSF-2026-0412.pdf": reminder(),
        "KE-1210-copy.pdf": (INVOICES / "sig1_split_a.pdf").read_bytes(),  # same bytes, new name
        "two_invoices_one_pdf.pdf": bundle(INVOICES / "inv_white_on_band.pdf", INVOICES / "inv_clean_igst.pdf"),
    }
    for _, _, _, _, _, _, files, _ in EMAILS:
        for f in files:
            if f in made:
                (att / f).write_bytes(made[f])
            else:
                shutil.copyfile(INVOICES / f, att / f)

    with (OUT / "inbox.csv").open("w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["message_id", "received_at", "from_email", "from_name", "subject", "body", "attachments"])
        for mid, at, frm, name, subj, body, files, _ in EMAILS:
            w.writerow([mid, at, frm, name, subj, body, ";".join(files)])

    expected = {
        mid: [{"attachment": f, "outcome": o, "reasons": r} for f, (o, r) in zip(files, exp, strict=True)]
        for mid, _, _, _, _, _, files, exp in EMAILS
    }
    (OUT / "expected.json").write_text(json.dumps(expected, indent=2) + "\n")
    print(f"{len(EMAILS)} emails, {sum(len(e[6]) for e in EMAILS)} attachments → {OUT}")


if __name__ == "__main__":
    main()
