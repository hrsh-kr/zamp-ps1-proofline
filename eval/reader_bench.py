"""Benchmark the paid reader on the rendered invoices: accuracy, grounding, tokens, latency.

Usage (repo root, real AWS calls, ~$0.004 per read):
  PROOFLINE_AWS_PROFILE=default engine/.venv/bin/python eval/reader_bench.py compare
  PROOFLINE_AWS_PROFILE=default engine/.venv/bin/python eval/reader_bench.py stability FILE N VERSION

`compare` reads every invoice with prompt v1 and v2. `stability` re-reads one invoice N times
uncached and reports how often each field's value changes (KPI T8b).
These are smoke-test numbers on self-rendered invoices, not an accuracy claim.
"""

import json
import os
import statistics
import sys
import tempfile
from collections import Counter
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "engine"))
os.environ.setdefault("PROOFLINE_DATA_DIR", tempfile.mkdtemp(prefix="bench-"))

from app.pipeline.ground import ground_value  # noqa: E402
from app.pipeline.textlayer import read_text_layer  # noqa: E402
from app.readers import qwen  # noqa: E402
from app.storage import save_document  # noqa: E402

DATA = ROOT / "eval" / "data"
TRUTH = {t["file"]: t for t in json.loads((DATA / "ground_truth.json").read_text())}
HEADER = ["invoice_number", "invoice_date", "po_number", "vendor_gstin", "buyer_gstin",
          "subtotal", "total", "bank_account", "ifsc"]
NUMERIC = {"subtotal", "total"}


def norm(v: object, numeric: bool) -> object:
    if v is None:
        return None
    s = str(v).strip()
    if numeric:
        try:
            return Decimal(s.replace(",", "").replace("₹", "").replace("INR", "").strip())
        except InvalidOperation:
            return s
    return s.upper().replace(" ", "")


def score(file: str, ex: qwen.Extraction) -> tuple[int, int, int, int, list[str]]:
    t = TRUTH[file]["fields"]
    layer = read_text_layer(DATA / "invoices" / file)
    ok = tot = grounded = present = 0
    misses = []
    for k in HEADER:
        v = getattr(ex, k)
        tot += 1
        if norm(v.value, k in NUMERIC) == norm(t[k], k in NUMERIC):
            ok += 1
        else:
            misses.append(f"{k}={v.value!r} (want {t[k]!r})")
        if v.value and layer.has_text:
            present += 1
            grounded += ground_value(layer, v.value, v.source_text, k in NUMERIC)["grounded"]
    for i, (gl, tl) in enumerate(zip(ex.lines, t["lines"], strict=False)):
        for gk, tk in (("quantity", "qty"), ("unit_price", "rate"), ("amount", "amount")):
            tot += 1
            if norm(getattr(gl, gk).value, True) == norm(tl[tk], True):
                ok += 1
            else:
                misses.append(f"line{i + 1}.{gk}={getattr(gl, gk).value!r}")
    if len(ex.lines) != len(t["lines"]):
        misses.append(f"lines: got {len(ex.lines)}, want {len(t['lines'])}")
    return ok, tot, grounded, present, misses


def compare() -> None:
    for version in ("v1", "v2"):
        rows = []
        for file in TRUTH:
            sha, path = save_document((DATA / "invoices" / file).read_bytes())
            r = qwen.read_invoice(sha, 1, version)
            ok, tot, g, p, misses = score(file, r.extraction)
            rows.append((file, r, ok, tot, g, p, misses))
            print(f"{version} {file:28} acc {ok}/{tot}  grounded {g}/{p}  "
                  f"tok {r.input_tokens}/{r.output_tokens}  {r.latency_ms / 1000:.1f}s  ${r.usd}")
            for m in misses:
                print("      miss:", m)
        lat = [r.latency_ms for _, r, *_ in rows]
        out = [r.output_tokens for _, r, *_ in rows]
        acc = sum(x[2] for x in rows), sum(x[3] for x in rows)
        gr = sum(x[4] for x in rows), sum(x[5] for x in rows)
        cost = sum(r.usd for _, r, *_ in rows)
        print(f"== {version}: accuracy {acc[0]}/{acc[1]}, grounded {gr[0]}/{gr[1]}, "
              f"median latency {statistics.median(lat) / 1000:.1f}s (max {max(lat) / 1000:.1f}s), "
              f"median output tokens {statistics.median(out):.0f}, total ${cost:.4f}\n")


def stability(file: str, n: int, version: str) -> None:
    sha, _ = save_document((DATA / "invoices" / file).read_bytes())
    reads = [qwen.read_invoice(sha, 1, version) for _ in range(n)]
    fields = HEADER + ["vendor_name", "currency"]
    changed = 0
    for k in fields:
        values = Counter(str(getattr(r.extraction, k).value) for r in reads)
        if len(values) > 1:
            changed += 1
            print(f"  varies: {k}: {dict(values)}")
    line_sigs = Counter(
        json.dumps([[getattr(ln, a).value for a in ("quantity", "unit_price", "amount")]
                    for ln in r.extraction.lines]) for r in reads
    )
    if len(line_sigs) > 1:
        changed += 1
        print(f"  varies: lines: {len(line_sigs)} distinct versions")
    total = len(fields) + 1
    print(f"== T8b {file} x{n} ({version}): {changed}/{total} fields changed across reads "
          f"({changed / total:.0%}); latency {[round(r.latency_ms / 1000, 1) for r in reads]} s; "
          f"cost ${sum(r.usd for r in reads):.4f}")


if __name__ == "__main__":
    if sys.argv[1] == "compare":
        compare()
    else:
        stability(sys.argv[2], int(sys.argv[3]), sys.argv[4])
