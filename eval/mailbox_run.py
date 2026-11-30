"""Import the simulated mailbox into a running stack and check every attachment's decision.

Usage (repo root):  python3 eval/mailbox_run.py [BASE_URL] [--reset] [--reimport]
                    (default http://localhost:8090)
Optional env: PROOFLINE_BASIC_AUTH=user:pass, PROOFLINE_ADMIN_TOKEN=... (for --reset on a server).

--reset clears the ledger and run history first (reset-demo, keep_runs=false), so earlier
approvals don't turn mailbox invoices into duplicates. The mailbox is its own demo segment.
"""

from __future__ import annotations

import base64
import json
import os
import sys
import time
import urllib.request
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BOX = ROOT / "eval" / "data" / "mailbox"
args = [a for a in sys.argv[1:] if not a.startswith("--")]
BASE = (args[0] if args else "http://localhost:8090").rstrip("/")


def _headers(extra: dict[str, str] | None = None) -> dict[str, str]:
    h = {"Accept": "application/json", **(extra or {})}
    if auth := os.environ.get("PROOFLINE_BASIC_AUTH"):
        h["Authorization"] = "Basic " + base64.b64encode(auth.encode()).decode()
    if tok := os.environ.get("PROOFLINE_ADMIN_TOKEN"):
        h["X-Admin-Token"] = tok
    return h


def _req(path: str, method: str = "GET", body: bytes | None = None, ctype: str | None = None):
    h = _headers({"Content-Type": ctype} if ctype else None)
    with urllib.request.urlopen(urllib.request.Request(BASE + path, data=body, method=method, headers=h), timeout=120) as r:
        return json.loads(r.read() or b"null")


def _multipart(files: list[tuple[str, bytes, str]]) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    out = b""
    for name, data, ctype in files:
        out += (
            f"--{boundary}\r\nContent-Disposition: form-data; name=\"files\"; filename=\"{name}\"\r\n"
            f"Content-Type: {ctype}\r\n\r\n"
        ).encode() + data + b"\r\n"
    return out + f"--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


def main() -> int:
    if "--reset" in sys.argv:
        _req("/api/admin/reset-demo?keep_runs=false", "POST")
    files = [("inbox.csv", (BOX / "inbox.csv").read_bytes(), "text/csv")]
    files += [(p.name, p.read_bytes(), "application/pdf") for p in sorted((BOX / "attachments").iterdir())]
    body, ctype = _multipart(files)
    q = "?reimport=true" if "--reimport" in sys.argv else ""
    res = _req("/api/mailbox/import" + q, "POST", body, ctype)
    print(f"batch {res['batch_id'][:8]}: {len(res['runs'])} attachments queued, {len(res['skipped'])} emails skipped")
    for s in res["skipped"]:
        print(f"  skipped {s['message_id']}: {s['why']}")
    wanted = {r["run_id"] for r in res["runs"]}
    deadline = time.time() + 600
    while time.time() < deadline:
        box = _req("/api/inbox")
        atts = [a for e in box for a in e["attachments"] if a["run_id"] in wanted]
        if len(atts) == len(wanted) and all(a["status"] == "done" for a in atts):
            break
        time.sleep(2)
    expected = json.loads((BOX / "expected.json").read_text())
    ok = total = 0
    for e in sorted(box, key=lambda e: e["received_at"]):
        if e["message_id"] not in expected:
            continue
        print(f"\n{e['message_id']}  {e['from_email']:38}  {e['subject'][:60]}")
        for a, want in zip(e["attachments"], expected[e["message_id"]]):  # noqa: B905 (py3.9)
            total += 1
            got, reasons = a["outcome"], a["reasons"]
            # A two-invoice bundle must never approve; any hold is acceptable there.
            good = got == want["outcome"] and set(want["reasons"]) <= set(reasons)
            ok += good
            sender = (a.get("sender") or {}).get("status", "—")
            print(f"  {'✓' if good else '✗'} {a['filename']:30} want {want['outcome']:7} got {str(got):7} "
                  f"sender {sender:16} {','.join(reasons)}")
    print(f"\n== {ok}/{total} attachments as expected · simulated mailbox (CSV), sender checks are risk-only")
    return 0 if ok == total else 1


if __name__ == "__main__":
    sys.exit(main())
