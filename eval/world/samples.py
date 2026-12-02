"""Copy the demo files into the web app, so a reviewer with only the URL can try them.

Usage (repo root):  python3 eval/world/samples.py
Writes glass/public/samples/: invoices/*.pdf, mailbox/ (inbox.csv + attachments), two zips and
index.json (what each file shows). Served with the site, behind the same login.
"""

import json
import shutil
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "eval" / "data"
OUT = ROOT / "glass" / "public" / "samples"

# Shown first, in this order: the four signature cases, then a clean one.
FEATURED = [
    "inv_clean_intra.pdf",
    "sig3_bank_change.pdf",
    "sig1_split_a.pdf",
    "sig1_split_b.pdf",
    "sig1_split_c.pdf",
    "sig2_two_pos.pdf",
    "sig4_rescan_duplicate.pdf",
    "gst_rate_wrong.pdf",
    "gst_words_mismatch.pdf",
    "gst_einvoice_ok.pdf",
    "gst_einvoice_tampered.pdf",
]


def main() -> None:
    if OUT.exists():
        shutil.rmtree(OUT)
    (OUT / "invoices").mkdir(parents=True)
    (OUT / "mailbox" / "attachments").mkdir(parents=True)

    truth = {c["file"]: c for c in json.loads((DATA / "ground_truth.json").read_text())}
    order = FEATURED + sorted(f for f in truth if f not in FEATURED)
    invoices = []
    for f in order:
        shutil.copyfile(DATA / "invoices" / f, OUT / "invoices" / f)
        c = truth[f]
        invoices.append({"file": f, "note": c.get("note", ""), "expected": c["expected_decision"], "featured": f in FEATURED})

    shutil.copyfile(DATA / "mailbox" / "inbox.csv", OUT / "mailbox" / "inbox.csv")
    attachments = sorted(p.name for p in (DATA / "mailbox" / "attachments").iterdir())
    for name in attachments:
        shutil.copyfile(DATA / "mailbox" / "attachments" / name, OUT / "mailbox" / "attachments" / name)

    with zipfile.ZipFile(OUT / "invoices.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for f in order:
            z.write(OUT / "invoices" / f, f"invoices/{f}")
    with zipfile.ZipFile(OUT / "mailbox.zip", "w", zipfile.ZIP_DEFLATED) as z:
        z.write(OUT / "mailbox" / "inbox.csv", "mailbox/inbox.csv")
        for name in attachments:
            z.write(OUT / "mailbox" / "attachments" / name, f"mailbox/attachments/{name}")

    index = {
        "invoices": invoices,
        "mailbox": {"csv": "inbox.csv", "attachments": attachments},
        "note": "Synthetic demo files for a fictional company (Northline Components). Not real invoices.",
    }
    (OUT / "index.json").write_text(json.dumps(index, indent=2) + "\n")
    print(f"{len(invoices)} invoices, mailbox with {len(attachments)} attachments → {OUT}")


if __name__ == "__main__":
    main()
