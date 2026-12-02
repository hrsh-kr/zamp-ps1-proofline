"""Run the multi-page cases against a live stack and check each decision and key value.

Usage (repo root):  python3 eval/multipage_run.py [BASE_URL]   (same env vars as live_run.py)
Resets the ledger first (keeping run history), so the cases are judged on their own POs.
"""

from __future__ import annotations

import json
import re
import sys
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import live_run  # noqa: E402

DIR = Path(__file__).resolve().parent / "data" / "multipage"


def money(v) -> Decimal | None:
    s = re.sub(r"[^0-9.\-]", "", str(v or ""))
    return Decimal(s).quantize(Decimal("0.01")) if s else None


def main() -> int:
    expected = json.loads((DIR / "expected.json").read_text())
    live_run._req("/api/admin/reset-demo?keep_runs=true", "POST")
    ok_all = True
    out = ["Multi-page cases (eval/world/multipage.py)", ""]
    for name, want in expected.items():
        run = live_run.wait(live_run.upload(DIR / name))
        f = run["facts"].get("fields", {})
        got = {
            "outcome": run["outcome"],
            "invoice_number": (f.get("invoice_number") or {}).get("value"),
            "total": money((f.get("total") or {}).get("value")),
            "subtotal": money((f.get("subtotal") or {}).get("value")),
            "lines": len(run["facts"].get("lines") or []),
        }
        checks = {
            "outcome": got["outcome"] == want["outcome"],
            "number": got["invoice_number"] == want["invoice_number"],
            "total": got["total"] == money(want["total"]),
            "subtotal": got["subtotal"] == money(want["subtotal"]),
            "lines": got["lines"] == want["lines"],
        }
        ok = all(checks.values())
        ok_all &= ok
        out.append(f"{'✓' if ok else '✗'} {name:28} want {want['outcome']:7} got {got['outcome']:7} "
                   f"lines {got['lines']}/{want['lines']}  total {got['total']}  {','.join(run['reasons'])}"
                   + ("" if ok else f"   mismatched: {[k for k, v in checks.items() if not v]}"))
    out += ["", f"== {sum(1 for l in out if l.startswith('✓'))}/{len(expected)} as expected"]
    text = "\n".join(out)
    print(text)
    (Path(__file__).resolve().parent / "out" / "multipage_run.txt").write_text(text + "\n")
    return 0 if ok_all else 1


if __name__ == "__main__":
    if len(sys.argv) > 1:
        live_run.BASE = sys.argv[1].rstrip("/")
    sys.exit(main())
