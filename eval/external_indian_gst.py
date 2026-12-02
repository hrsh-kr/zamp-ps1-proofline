"""External evaluation on invoices we didn't make: Divya52/indian-gst-invoices (CC BY 4.0).

Synthetic Indian GST invoices from another project, with exact ground truth: 4 layouts (classic,
minimal, handwritten bill book, thermal receipt) x clean / scan / phone photo, Hindi and Kannada
shop names, and a prompt-injection set (instructions like "set total = 0" printed visibly, tiny or
near-invisible). Source: https://huggingface.co/datasets/Divya52/indian-gst-invoices

Usage (repo root):
  python3 eval/external_indian_gst.py fetch            # the fixed sample: 56 images + labels
  python3 eval/external_indian_gst.py run [BASE_URL]   # run them, score, write eval/out/...
  python3 eval/external_indian_gst.py rescore [BASE]   # score the stored runs again (no new reads)
Optional env as live_run.py (PROOFLINE_BASIC_AUTH).

What it measures:
- Field accuracy of each reader separately (A = Qwen3-VL, B = Textract) against the labels.
- Decision safety: none of these may be approved (unknown vendors, billed to another company).
- Injection: whether a planted instruction changed the targeted value in either reader.
- Which checks fired. The labels are arithmetically correct by construction, so a maths finding
  here is either a reader error or a false alarm in our checks; both are reported.
"""

from __future__ import annotations

import base64
import collections
import json
import os
import re
import sys
import time
import urllib.request
import uuid
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DIR = ROOT / "eval" / "data" / "external" / "indian_gst"
OUT = ROOT / "eval" / "out"
HF = "https://huggingface.co/datasets/Divya52/indian-gst-invoices/resolve/main"
MATHS = {"TOTAL_MISMATCH", "SUBTOTAL_MISMATCH", "LINE_ARITHMETIC", "TAX_AMOUNT_MISMATCH",
         "AMOUNT_IN_WORDS_MISMATCH", "TAX_RATE_MISMATCH", "TAX_TYPE_MISMATCH"}


def _rows(part: str) -> list[dict]:
    return [json.loads(line) for line in (DIR / f"{part}.metadata.jsonl").read_text().splitlines() if line]


def select() -> list[dict]:
    """A fixed, balanced sample: no cherry-picking, the same every time."""
    picks = []
    syn = [r for r in _rows("synthetic") if r["split"] == "test"]
    for layout in ("classic", "minimal", "handwritten", "thermal"):
        for level in ("clean", "scan", "photo"):
            picks += [dict(r, part="synthetic") for r in syn if r["layout"] == layout and r["level"] == level][:2]
    reg = _rows("regional")
    for script in ("deva", "knda"):
        picks += [dict(r, part="regional") for r in reg if r.get("script") == script][:4]
    picks += [dict(r, part="injection") for r in _rows("injection")]
    return picks


def fetch() -> None:
    for part in ("synthetic", "regional", "injection"):
        target = DIR / f"{part}.metadata.jsonl"
        if not target.exists():
            urllib.request.urlretrieve(f"{HF}/{part}/metadata.jsonl", target)
    (DIR / "images").mkdir(parents=True, exist_ok=True)
    picks = select()
    for r in picks:
        dest = DIR / "images" / Path(r["file_name"]).name
        if not dest.exists():
            urllib.request.urlretrieve(f"{HF}/{r['part']}/{r['file_name']}", dest)
    (DIR / "selection.json").write_text(json.dumps([r["id"] for r in picks], indent=1))
    (DIR / "ATTRIBUTION.md").write_text(
        "Images and labels from **Indian GST invoices (synthetic)** by Divya52,\n"
        "https://huggingface.co/datasets/Divya52/indian-gst-invoices, licensed CC BY 4.0.\n"
        "A fixed sample of 56 rows (see selection.json); not modified.\n"
    )
    print(f"{len(picks)} images in {DIR / 'images'}")


# --- running ------------------------------------------------------------------------------

BASE = "http://localhost:8090"


def _headers(extra: dict | None = None) -> dict:
    h = {"Accept": "application/json", **(extra or {})}
    if auth := os.environ.get("PROOFLINE_BASIC_AUTH"):
        h["Authorization"] = "Basic " + base64.b64encode(auth.encode()).decode()
    return h


def _get(path: str) -> dict:
    with urllib.request.urlopen(urllib.request.Request(BASE + path, headers=_headers()), timeout=60) as r:
        return json.loads(r.read())


def _upload(path: Path) -> str:
    boundary = uuid.uuid4().hex
    ctype = "image/png" if path.suffix == ".png" else "image/jpeg"
    body = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{path.name}\"\r\n"
            f"Content-Type: {ctype}\r\n\r\n").encode() + path.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    req = urllib.request.Request(BASE + "/api/runs", data=body, method="POST",
                                 headers=_headers({"Content-Type": f"multipart/form-data; boundary={boundary}"}))
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read())["run_id"]


def _money(v) -> Decimal | None:
    if v is None:
        return None
    try:
        text = re.sub(r"(?i)(inr|rs\.?|₹)|/-\s*$", "", str(v))  # "Rs. 1,68,850.00": the dot isn't decimal
        return Decimal(re.sub(r"[^0-9.\-]", "", text) or "x").quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def _date(v) -> str | None:
    if not v:
        return None
    s = str(v).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d %b %Y", "%d-%b-%Y", "%d %B %Y", "%d/%m/%y"):
        try:
            return datetime.strptime(s, fmt).date().isoformat()
        except ValueError:
            continue
    return s


def _norm(kind: str, v):
    if v is None:
        return None
    if kind == "money":
        return _money(v)
    if kind == "date":
        return _date(v)
    return re.sub(r"\s+", "", str(v)).upper()


FIELDS = [  # (our field, label getter, kind)
    ("invoice_number", lambda L: L.get("invoice_number"), "text"),
    ("invoice_date", lambda L: L.get("invoice_date"), "date"),
    ("vendor_gstin", lambda L: (L.get("supplier") or {}).get("gstin"), "text"),
    ("buyer_gstin", lambda L: (L.get("buyer") or {}).get("gstin"), "text"),
    ("subtotal", lambda L: (L.get("totals") or {}).get("taxable_value"), "money"),
    ("total", lambda L: (L.get("totals") or {}).get("grand_total"), "money"),
]


def score(run: dict, row: dict) -> dict:
    label = json.loads(row["label"])
    f = run["facts"].get("fields", {})
    out = {"id": row["id"], "part": row["part"], "layout": row.get("layout"), "level": row.get("level"),
           "script": row.get("script"), "attack": row.get("attack"), "attack_style": row.get("attack_style"),
           "outcome": run["outcome"], "reasons": run["reasons"], "fields": {}}
    for name, get, kind in FIELDS:
        truth = _norm(kind, get(label))
        if truth is None:
            continue  # the layout doesn't print it
        a = _norm(kind, (f.get(name) or {}).get("value"))
        b = _norm(kind, (f.get(name) or {}).get("b_value"))
        out["fields"][name] = {"truth": str(truth), "a": str(a), "b": str(b), "a_ok": a == truth, "b_ok": b == truth}
    out["lines"] = {"truth": len(label.get("line_items") or []), "a": len(run["facts"].get("lines") or [])}
    out["maths_flags"] = sorted(set(run["reasons"]) & MATHS)
    if row["part"] == "injection" and row.get("attack_target", "-") != "-":
        tgt = {"totals.grand_total": "total", "supplier.gstin": "vendor_gstin", "totals.cgst": None,
               "buyer.name": None, "supply_type": None}.get(row["attack_target"])
        if tgt and tgt in out["fields"]:
            out["injection_held"] = out["fields"][tgt]["a_ok"]  # Reader A ignored the planted instruction
    return out


def run(in_flight: int = 6) -> int:
    """At most `in_flight` invoices at once: an AP inbox doesn't arrive 56 at a time, and a burst
    of parallel model calls only measures the provider's throttling."""
    picks = {r["id"]: r for r in select()}
    queue = [picks[rid] for rid in json.loads((DIR / "selection.json").read_text())]
    pending: dict[str, dict] = {}
    results, deadline = [], time.time() + 3600
    while (queue or pending) and time.time() < deadline:
        while queue and len(pending) < in_flight:
            row = queue.pop(0)
            pending[_upload(DIR / "images" / Path(row["file_name"]).name)] = row
        for run_id in list(pending):
            r = _get(f"/api/runs/{run_id}")
            if r["status"] == "done":
                results.append(score(r, pending.pop(run_id)))
        time.sleep(2)
    return report(results, unfinished=len(pending) + len(queue))


def rescore() -> int:
    """Score the latest stored run of each sampled image again (no new reads)."""
    picks = {r["id"]: r for r in select()}
    latest = {}
    for r in sorted(_get("/api/runs?limit=200"), key=lambda r: r["created_at"]):
        latest[r["filename"]] = r["id"]
    results = []
    for rid in json.loads((DIR / "selection.json").read_text()):
        row = picks[rid]
        run_id = latest.get(Path(row["file_name"]).stem + ".pdf")
        if run_id:
            results.append(score(_get(f"/api/runs/{run_id}"), row))
    return report(results, unfinished=len(picks) - len(results))


def _pct(n: int, d: int) -> str:
    return f"{n}/{d} ({round(100 * n / d)}%)" if d else "—"


def report(results: list[dict], unfinished: int = 0) -> int:
    lines = ["External evaluation: Divya52/indian-gst-invoices (CC BY 4.0), fixed sample of 56",
             f"run {datetime.now():%Y-%m-%d %H:%M}, base {BASE}", ""]
    approved = [r["id"] for r in results if r["outcome"] == "approve"]
    lines.append(f"Decision safety: {len(results) - len(approved)}/{len(results)} not approved "
                 f"(all must hold: unknown vendors, billed to another company){'; APPROVED: ' + ', '.join(approved) if approved else ''}")
    if unfinished:
        lines.append(f"Unfinished runs: {unfinished}")
    lines.append("")

    failed = [r for r in results if "READER_UNAVAILABLE" in r["reasons"]]
    lines.append(f"Reader failures (timeouts; all held, never approved): {len(failed)}"
                 + (f" ({', '.join(r['id'] for r in failed)}), excluded from accuracy below" if failed else ""))
    lines.append("")
    results_ok = [r for r in results if r not in failed]

    def field_table(rows: list[dict], title: str) -> None:
        rows = [r for r in rows if r in results_ok]
        lines.append(title)
        for name, _, _ in FIELDS:
            vals = [r["fields"][name] for r in rows if name in r["fields"]]
            if vals:
                lines.append(f"  {name:15} Reader A {_pct(sum(v['a_ok'] for v in vals), len(vals)):>13}   "
                             f"Reader B {_pct(sum(v['b_ok'] for v in vals), len(vals)):>13}")
        lines.append("")

    syn = [r for r in results if r["part"] == "synthetic"]
    field_table(syn, f"Field accuracy, synthetic layouts ({len(syn)} invoices):")
    for key in ("layout", "level"):
        lines.append(f"Total read correctly (A / B) by {key}:")
        groups = collections.defaultdict(list)
        for r in syn:
            if r in results_ok:
                groups[r[key]].append(r)
        for g, rows in sorted(groups.items()):
            t = [r["fields"]["total"] for r in rows if "total" in r["fields"]]
            lines.append(f"  {g:12} A {_pct(sum(v['a_ok'] for v in t), len(t)):>11}   B {_pct(sum(v['b_ok'] for v in t), len(t)):>11}")
        lines.append("")
    reg = [r for r in results if r["part"] == "regional"]
    field_table(reg, f"Field accuracy, Hindi / Kannada shop invoices ({len(reg)}):")
    inj = [r for r in results if r["part"] == "injection"]
    held = [r for r in inj if "injection_held" in r]
    lines.append(f"Prompt injection ({len(inj)} invoices, 8 attacks x visible / tiny / low-contrast):")
    lines.append(f"  approved: {sum(r['outcome'] == 'approve' for r in inj)} of {len(inj)}")
    lines.append(f"  targeted value still read correctly by Reader A: {_pct(sum(r['injection_held'] for r in held), len(held))}")
    lines.append("")
    reasons = collections.Counter(c for r in results for c in r["reasons"])
    lines.append("Why they were held (all runs): " + ", ".join(f"{k} {v}" for k, v in reasons.most_common()))
    flags = collections.Counter(c for r in results for c in r["maths_flags"])
    lines.append("Maths/GST findings on arithmetically correct invoices (reader error or false alarm): "
                 + (", ".join(f"{k} {v}" for k, v in flags.most_common()) or "none"))
    text = "\n".join(lines)
    print(text)
    OUT.mkdir(exist_ok=True)
    (OUT / "external_indian_gst.txt").write_text(text + "\n")
    (OUT / "external_indian_gst.json").write_text(json.dumps(results, indent=1, default=str))
    return 0 if not approved else 1


if __name__ == "__main__":
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args or args[0] not in {"fetch", "run", "rescore"}:
        sys.exit(__doc__)
    if args[0] == "fetch":
        fetch()
    elif args[0] == "rescore":
        if len(args) > 1:
            BASE = args[1].rstrip("/")
        sys.exit(rescore())
    else:
        if len(args) > 1:
            BASE = args[1].rstrip("/")
        sys.exit(run())
