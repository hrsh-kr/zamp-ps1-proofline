"""Run every rendered invoice through a running Proofline stack (real reader calls) and compare
with ground truth: decision, reasons, field accuracy, cost and latency.

Usage (repo root):  python3 eval/live_run.py [BASE_URL]      (default http://localhost:8090)
Optional env: PROOFLINE_BASIC_AUTH=user:pass, PROOFLINE_ADMIN_TOKEN=... (for a non-local reset).
Groups run in `seq` order on freshly reset demo data, one invoice at a time, so order-dependent
cases (split billing) are deterministic. Results go to eval/out/live_run.json.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import time
import urllib.request
import uuid
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "eval" / "data"
BASE = (sys.argv[1] if len(sys.argv) > 1 else "http://localhost:8090").rstrip("/")
HEADER_FIELDS = ["invoice_number", "invoice_date", "po_number", "vendor_gstin", "buyer_gstin",
                 "subtotal", "total", "bank_account", "ifsc"]


def _req(path: str, method: str = "GET", body: bytes | None = None, headers: dict | None = None) -> dict:
    h = dict(headers or {})
    if auth := os.environ.get("PROOFLINE_BASIC_AUTH"):
        h["Authorization"] = "Basic " + base64.b64encode(auth.encode()).decode()
    if tok := os.environ.get("PROOFLINE_ADMIN_TOKEN"):
        h["X-Admin-Token"] = tok
    req = urllib.request.Request(BASE + path, data=body, method=method, headers=h)
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.loads(r.read() or b"null")


def upload(file: Path) -> str:
    boundary = uuid.uuid4().hex
    body = (
        f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{file.name}\"\r\n"
        f"Content-Type: {'image/jpeg' if file.suffix == '.jpg' else 'image/png' if file.suffix == '.png' else 'application/pdf'}\r\n\r\n"
    ).encode() + file.read_bytes() + f"\r\n--{boundary}--\r\n".encode()
    return _req("/api/runs", "POST", body, {"Content-Type": f"multipart/form-data; boundary={boundary}"})["run_id"]


def wait(run_id: str) -> dict:
    for _ in range(240):
        d = _req(f"/api/runs/{run_id}")
        if d["status"] == "done":
            return d
        time.sleep(0.5)
    raise TimeoutError(run_id)


def norm(v: object, numeric: bool) -> object:
    if v in (None, ""):
        return None
    s = str(v).strip()
    if numeric:
        try:
            return Decimal(s.replace(",", "").replace("₹", "").replace("INR", "").strip())
        except InvalidOperation:
            return s
    return s.upper().replace(" ", "")


def field_score(d: dict, truth: dict) -> tuple[int, int, list[str]]:
    f, t = d["facts"].get("fields", {}), truth["fields"]
    ok = tot = 0
    miss = []
    for k in HEADER_FIELDS:
        numeric = k in {"subtotal", "total"}
        tot += 1
        got = (f.get(k) or {}).get("value")
        if norm(got, numeric) == norm(t[k], numeric):
            ok += 1
        else:
            miss.append(f"{k}={got!r} (want {t[k]!r})")
    # Python 3.9 on the server: no zip(strict=...).
    for i, (gl, tl) in enumerate(zip(d["facts"].get("lines", []), t["lines"])):  # noqa: B905
        for gk, tk in (("quantity", "qty"), ("unit_price", "rate"), ("amount", "amount")):
            tot += 1
            if norm(gl[gk]["value"], True) == norm(tl[tk], True):
                ok += 1
            else:
                miss.append(f"line{i + 1}.{gk}={gl[gk]['value']!r}")
    return ok, tot, miss


def main() -> None:
    truth = json.loads((DATA / "ground_truth.json").read_text())
    groups: dict[str, list[dict]] = defaultdict(list)
    for t in truth:
        groups[t["group"]].append(t)
    rows = []
    for g in sorted(groups):
        _req("/api/admin/reset-demo?keep_runs=true", "POST")  # keep run history for the scorecard
        for case in sorted(groups[g], key=lambda c: c["seq"]):
            d = wait(upload(DATA / "invoices" / case["file"]))
            want = case["expected_decision"]
            expected_reasons = list(case["expected_reasons"])
            ok, tot, miss = field_score(d, case)
            # A hold for the wrong reason is a miss: system failures never count as a pass.
            system_error = bool(set(d["reasons"]) & {"SYSTEM_FAILSAFE", "SPEND_CAP_REACHED", "READER_UNAVAILABLE"})
            reasons_ok = all(r in d["reasons"] for r in expected_reasons) and not system_error
            rows.append({
                "file": case["file"], "expected": want, "got": d["outcome"], "reasons": d["reasons"],
                "expected_reasons": expected_reasons, "match": d["outcome"] == want and reasons_ok,
                "system_error": system_error,
                "fields_ok": ok, "fields_total": tot, "misses": miss,
                "cost_usd": float(d["cost_usd"]), "latency_s": d["latency_ms"] / 1000,
                "cached": d["facts"].get("reader", {}).get("cached"),
            })
            r = rows[-1]
            flag = "✓" if r["match"] else "✗"
            print(f"{flag} {case['file']:28} want {want:7} got {d['outcome']:7} {','.join(d['reasons'])[:48]:48} "
                  f"fields {ok}/{tot}  ${r['cost_usd']:.4f}  {r['latency_s']:.1f}s{'  (cached)' if r['cached'] else ''}")
            for m in miss:
                print("      field miss:", m)
    n = len(rows)
    decided = sum(r["match"] for r in rows)
    fo, ft = sum(r["fields_ok"] for r in rows), sum(r["fields_total"] for r in rows)
    fresh = [r for r in rows if not r["cached"]]
    lat = sorted(r["latency_s"] for r in fresh) or [0]
    errors = sum(r["system_error"] for r in rows)
    print(f"\n== decisions {decided}/{n} as expected · reader/system errors {errors} · fields {fo}/{ft} · cost ${sum(r['cost_usd'] for r in rows):.4f} "
          f"· fresh reads {len(fresh)}, median {lat[len(lat) // 2]:.1f}s, max {lat[-1]:.1f}s")
    print("   Smoke test on self-rendered invoices; not an accuracy claim.")
    out = ROOT / "eval" / "out"
    out.mkdir(exist_ok=True)
    (out / "live_run.json").write_text(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
