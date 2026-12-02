"""Upload every file in eval/data/outside/ to a running stack and print what happened.
Usage: python3 eval/outside_run.py [BASE_URL]  (same env vars as live_run.py)."""

from __future__ import annotations

import json
import sys
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_run  # noqa: E402

OUT = Path(__file__).resolve().parent / "data" / "outside"


def check(name: str, d: dict, expected: dict) -> list[str]:
    """Compare an approved outside invoice with what it really says."""
    exp = expected.get(name)
    if not exp:
        return []
    f = d["facts"].get("fields", {})
    misses = []
    for k in ("invoice_number", "invoice_date", "po_number", "vendor_gstin", "subtotal", "total"):
        got = (f.get(k) or {}).get("value")
        numeric = k in {"subtotal", "total"}
        if live_run.norm(got, numeric) != live_run.norm(exp[k], numeric):
            misses.append(f"{k}={got!r} (want {exp[k]!r})")
    got_lines = [ln["amount"]["value"] for ln in d["facts"].get("lines", [])]
    if [live_run.norm(x, True) for x in got_lines] != [live_run.norm(x, True) for x in exp["line_amounts"]]:
        misses.append(f"line amounts={got_lines} (want {exp['line_amounts']})")
    return misses


def main() -> None:
    expected = json.loads((OUT / "expected.json").read_text()) if (OUT / "expected.json").exists() else {}
    live_run._req("/api/admin/reset-demo?keep_runs=true", "POST")
    # Hidden files (e.g. macOS "._" copies) aren't test inputs.
    for f in sorted(p for p in OUT.iterdir() if p.name != "expected.json" and not p.name.startswith(".")):
        try:
            d = live_run.wait(live_run.upload(f))
        except urllib.error.HTTPError as e:
            print(f"{f.name:30} upload rejected {e.code}: {json.loads(e.read() or b'{}').get('detail')}")
            continue
        dec = d["facts"].get("decision", {})
        print(f"{f.name:30} {d['outcome']:8} {','.join(d['reasons'])[:64]:64} ${float(d['cost_usd']):.4f} {d['latency_ms'] / 1000:5.1f}s")
        print(f"{'':30} Q ({dec.get('owner')}): {dec.get('question')}")
        if d["outcome"] == "approve" and f.name in expected:
            misses = check(f.name, d, expected)
            print(f"{'':30} verified vs source: {'all fields match' if not misses else 'MISMATCH ' + '; '.join(misses)}")


if __name__ == "__main__":
    main()
