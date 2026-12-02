"""End to end, offline: the real pipeline over the rendered invoices and seeded master data,
with the paid reader replaced by a stub that returns what is printed (from ground truth).
No AWS calls, no cost. This tests the rules and the ledger, not the reader's accuracy."""

import json
from collections import defaultdict
from decimal import Decimal
from pathlib import Path

import pytest

from app import db, events
from app.master import LedgerEntry, PostedInvoice
from app.models import Document, ReaderResult, Run
from app.pipeline import ledger, runner, textlayer
from app.pipeline.schema import Extraction, LineItem, TaxLine, Value
from app.readers import qwen, textract
from app.seed import reset_demo
from app.storage import sha256

DATA = Path(__file__).resolve().parents[2] / "eval" / "data"
TRUTH = (
    json.loads((DATA / "ground_truth.json").read_text())
    if (DATA / "ground_truth.json").exists()
    else []
)
BY_SHA = {sha256((DATA / "invoices" / t["file"]).read_bytes()): t for t in TRUTH}
GROUPS: dict[str, list[dict]] = defaultdict(list)
for t in TRUTH:
    GROUPS[t["group"]].append(t)


def _v(x: object) -> Value:
    empty = x in (None, "")
    return Value(value=None if empty else str(x), source_text=None if empty else str(x))


def _extraction(t: dict) -> Extraction:
    f = t["fields"]
    keys = (
        "invoice_number",
        "invoice_date",
        "po_number",
        "vendor_name",
        "vendor_gstin",
        "buyer_gstin",
        "subtotal",
        "total",
        "bank_account",
        "ifsc",
    )
    return Extraction(
        document_type="invoice",
        **{k: _v(f[k]) for k in keys},
        currency=_v("INR"),
        lines=[
            LineItem(
                description=_v(ln["description"]),
                hsn=_v(ln["hsn"]),
                quantity=_v(ln["qty"]),
                unit_price=_v(ln["rate"]),
                amount=_v(ln["amount"]),
            )
            for ln in f["lines"]
        ],
        taxes=[
            TaxLine(type=_v(x["type"]), rate_percent=_v(x["rate"]), amount=_v(x["amount"]))
            for x in f["taxes"]
        ],
    )


@pytest.fixture
def app_env(tmp_path, monkeypatch):
    from app.config import get_settings

    monkeypatch.setattr(get_settings(), "data_dir", str(tmp_path))
    db.init_db()
    with db.session_scope() as s:
        reset_demo(s)
        s.query(ReaderResult).delete()  # each test controls its own reader stub

    def fake_read(sha: str, pages: int, version: str | None = None) -> qwen.ReadResult:
        return qwen.ReadResult(
            _extraction(BY_SHA[sha]), 1000, 400, Decimal("0.0016"), 1, "stub", ""
        )

    monkeypatch.setattr(qwen, "read_invoice", fake_read)
    monkeypatch.setattr(textract, "analyze", lambda sha, pages: _reader_b(BY_SHA[sha]))
    yield


def _reader_b(t: dict, overrides: dict | None = None) -> textract.ReaderBResult:
    """What Textract would report: the printed values, plus OCR words (so scans can be grounded)."""
    f = {**t["fields"], **(overrides or {})}
    keys = (
        "invoice_number",
        "invoice_date",
        "po_number",
        "vendor_name",
        "vendor_gstin",
        "buyer_gstin",
        "subtotal",
        "total",
        "bank_account",
        "ifsc",
    )
    fields = {k: {"value": f[k], "confidence": 99.0} for k in keys if f.get(k)}
    lines = [
        {
            "description": ln["description"],
            "quantity": str(ln["qty"]),
            "unit_price": ln["rate"],
            "amount": ln["amount"],
        }
        for ln in f["lines"]
    ]
    taxes = [{"label": x["type"], "amount": x["amount"]} for x in f["taxes"]]
    tokens: list[str] = []
    for v in [
        *(x["value"] for x in fields.values()),
        *(str(c) for ln in lines for c in ln.values()),
        *(x["type"] for x in f["taxes"]),
        *(x["amount"] for x in f["taxes"]),
    ]:
        tokens += str(v).split()
    words = [
        textlayer.Word(
            tok, 1, (i % 20) / 20, (i // 20) / 40, (i % 20) / 20 + 0.04, (i // 20) / 40 + 0.02
        )
        for i, tok in enumerate(tokens)
    ]
    return textract.ReaderBResult(
        fields=fields,
        lines=lines,
        taxes=taxes,
        words=words,
        pages=1,
        usd=Decimal("0.01"),
        latency_ms=1,
    )


def run_file(file: str) -> Run:
    run_id = runner.create_run((DATA / "invoices" / file).read_bytes(), file)
    runner.execute(run_id)
    with db.session_scope() as s:
        return s.get(Run, run_id)


def expected_for(case: dict) -> tuple[str, list[str]]:
    return case["expected_decision"], list(case["expected_reasons"])


@pytest.mark.skipif(not TRUTH, reason="run eval/world/render.py first")
@pytest.mark.parametrize("group", sorted(GROUPS), ids=sorted(GROUPS))
def test_scenario_reaches_expected_decisions(group, app_env):
    """Each group runs in order on freshly seeded state (order-dependent cases share a group)."""
    for case in sorted(GROUPS[group], key=lambda c: c["seq"]):
        run = run_file(case["file"])
        outcome, reasons = expected_for(case)
        d = run.facts["decision"]
        assert run.status == "done"
        assert run.outcome == outcome, (case["file"], d["reasons"], d["explanation"])
        for r in reasons:
            assert r in run.reasons, (case["file"], run.reasons)
        assert d["question"] or outcome == "approve"
        if outcome == "approve":
            assert run.facts["posting"]["posted"] is True
            assert all(r["matched"] for r in run.facts["match"]["rows"])
    with db.session_scope() as s:
        ok, n = events.verify_chain(s)
        assert ok and n > 0


def test_split_billing_explains_the_running_total(app_env):
    a, b, c = (run_file(f) for f in ("sig1_split_a.pdf", "sig1_split_b.pdf", "sig1_split_c.pdf"))
    assert (a.outcome, b.outcome) == (
        "approve",
        "approve",
    )  # A3 only means something if these posted
    assert c.outcome == "hold" and c.reasons[0] == "PO_OVER_BILLED"
    row = c.facts["match"]["rows"][0]
    assert (row["ordered"], row["billed_by_others"], row["this_qty"]) == (100, 75, 30)
    assert "75 already billed" in c.facts["decision"]["explanation"]


def test_two_candidate_pos_asks_which_one(app_env):
    run = run_file("sig2_two_pos.pdf")
    cands = {c["po"] for c in run.facts["match"]["candidates"]}
    assert run.reasons == ["AMBIGUOUS_PO"] and {"PO-1090", "PO-1091"} <= cands
    assert run.facts["decision"]["question"] == "Which PO is this invoice for?"


def test_bank_change_is_held_for_call_back(app_env):
    run = run_file("sig3_bank_change.pdf")
    assert run.outcome == "hold"
    assert {"BANK_DETAILS_CHANGED", "BANK_CHANGE_NOTICE"} <= set(run.reasons)
    assert "number already on file" in run.facts["decision"]["question"]


def test_rescan_and_late_resubmission_are_possible_duplicates(app_env):
    scan = run_file("sig4_rescan_duplicate.pdf")
    assert scan.reasons[0] == "POSSIBLE_DUPLICATE"  # the informative reason leads, not "scan"
    assert scan.facts["duplicates"]["candidates"][0]["invoice_number"] == "KE/1150"
    late = run_file("inv_late_resubmission.pdf")
    assert "POSSIBLE_DUPLICATE" in late.reasons
    repeat = run_file("inv_repeat_purchase.pdf")  # same lines, different PO: a real repeat order
    assert repeat.outcome == "approve", repeat.facts["decision"]


def test_reupload_of_a_posted_file_is_rejected_but_rerun_is_idempotent(app_env):
    first = run_file("inv_clean_intra.pdf")
    assert first.outcome == "approve"
    again = run_file("inv_clean_intra.pdf")  # same bytes uploaded again
    assert again.outcome == "reject" and again.reasons[0] == "DUPLICATE_FILE"

    with db.session_scope() as s:  # explicit "run again" re-evaluates without double posting
        rerun = Run(document_id=first.document_id, rerun_of=first.id)
        s.add(rerun)
        s.flush()
        rerun_id = rerun.id
    runner.execute(rerun_id)
    with db.session_scope() as s:
        r = s.get(Run, rerun_id)
        assert r.outcome == "approve" and r.facts["posting"]["idempotent"] is True
        assert s.query(PostedInvoice).filter_by(document_id=first.document_id).count() == 1


def test_post_rechecks_the_ledger_and_refuses_if_it_moved(app_env):
    """Race: B was matched when only 20 of 100 were billed, but by the time B posts, 75 are.
    B's post must re-read the ledger and refuse. (SQLite's shared test connection can't run a
    true two-thread race; this interleaving is exactly the case the lock and re-read exist for.)"""
    run_file("sig1_split_a.pdf")
    run_file("sig1_split_b.pdf")  # 75 of 100 billed
    c = run_file("sig1_split_c.pdf")
    stale = json.loads(json.dumps(c.facts))
    stale["fields"]["invoice_number"]["value"] = "KE/1299"  # a different invoice racing for PO-1080
    stale["match"]["rows"][0].update(billed_by_others=20, remaining_before=80, remaining_after=50)
    with ledger.POST_LOCK, db.session_scope() as s:
        res = ledger.post(s, stale, "kaveri", "doc-race", "run-race", None)
    assert res["posted"] is False and res["reason"] == "PO_OVER_BILLED"
    line_id = stale["match"]["rows"][0]["po_line_id"]
    with db.session_scope() as s:
        assert sum(e.qty for e in s.query(LedgerEntry).filter_by(po_line_id=line_id)) == 75


def test_failsafe_reader_crash_becomes_hold(app_env, monkeypatch):
    def boom(sha: str, pages: int, version: str | None = None) -> qwen.ReadResult:
        raise RuntimeError("Bedrock throttled")

    monkeypatch.setattr(qwen, "read_invoice", boom)
    run = run_file("inv_clean_intra.pdf")
    assert run.outcome == "hold" and run.reasons == ["SYSTEM_FAILSAFE"]


def test_interrupted_runs_are_held_at_startup(app_env):
    run_id = runner.create_run((DATA / "invoices" / "inv_clean_intra.pdf").read_bytes(), "x.pdf")
    assert runner.recover_interrupted_runs() == 1
    with db.session_scope() as s:
        run = s.get(Run, run_id)
        assert run.status == "done" and run.outcome == "hold" and run.reasons == ["SYSTEM_FAILSAFE"]


def test_unreadable_line_quantity_holds_instead_of_posting_zero(app_env, monkeypatch):
    real = qwen.read_invoice

    def no_qty(sha: str, pages: int, version: str | None = None) -> qwen.ReadResult:
        r = real(sha, pages, version)
        r.extraction.lines[0].quantity = Value()
        return r

    monkeypatch.setattr(qwen, "read_invoice", no_qty)
    run = run_file("inv_clean_intra.pdf")
    assert run.outcome == "hold" and "LINE_VALUE_MISSING" in run.reasons
    assert run.facts["posting"]["posted"] is False


def test_refused_post_is_an_explicit_failed_event(app_env, monkeypatch):
    run_file("sig1_split_a.pdf")
    real_post = ledger.post

    def racing_post(s, facts, vendor_id, document_id, run_id, exclude):  # type: ignore[no-untyped-def]
        # Simulate another invoice consuming the PO between this run's match and its post.
        facts["match"]["rows"][0]["this_qty"] = 999
        return real_post(s, facts, vendor_id, document_id, run_id, exclude)

    monkeypatch.setattr(ledger, "post", racing_post)
    run = run_file("sig1_split_b.pdf")
    assert run.outcome == "hold" and "PO_OVER_BILLED" in run.reasons
    with db.session_scope() as s:
        post_events = [e for e in events.since(s, run.id, 0) if e.stage == "post"]
        assert post_events[-1].status == "failed"
        assert "decision changed to hold" in post_events[-1].payload["summary"]


def test_reader_outage_is_a_clear_retryable_hold(app_env, monkeypatch):
    from botocore.exceptions import ReadTimeoutError

    def slow(sha: str, pages: int, version: str | None = None) -> qwen.ReadResult:
        raise ReadTimeoutError(endpoint_url="https://bedrock-runtime")

    monkeypatch.setattr(qwen, "read_invoice", slow)
    run = run_file("inv_clean_intra.pdf")
    assert run.outcome == "hold" and run.reasons == ["READER_UNAVAILABLE"]
    assert run.facts["decision"]["question"] == "Retry in a minute."
    with db.session_scope() as s:
        failed = [e for e in events.since(s, run.id, 0) if e.status == "failed"]
        assert failed[0].payload["error"] == "ReadTimeoutError"
        from app.spend import SpendEntry

        billed = [e for e in s.query(SpendEntry).all() if e.run_id == run.id]
        timed_out = [e for e in billed if "timed out" in e.service]
        assert len(timed_out) == 1  # exactly one estimate for the read that timed out


def test_readers_disagreeing_on_the_total_holds(app_env, monkeypatch):
    case = next(t for t in TRUTH if t["file"] == "inv_clean_intra.pdf")
    monkeypatch.setattr(
        textract, "analyze", lambda sha, pages: _reader_b(case, {"total": "5881.50"})
    )
    run = run_file("inv_clean_intra.pdf")
    assert run.outcome == "hold" and "DISPUTED_VALUE" in run.reasons
    assert run.facts["fields"]["total"]["trust"] == "DISPUTED"
    assert run.facts["posting"]["posted"] is False


def test_scan_is_approved_when_both_readers_agree(app_env):
    run = run_file("inv_scanned_intra.pdf")
    assert run.facts["doc"]["ground_source"] == "Textract OCR (scan)"
    assert run.outcome == "approve", run.facts["decision"]
    assert run.facts["fields"]["total"]["trust"] == "TRUSTED"


@pytest.mark.parametrize(
    ("file", "overrides", "field"),
    [
        ("inv_clean_intra.pdf", {"total": "5881.50"}, "total"),
        ("inv_clean_intra.pdf", {"invoice_number": "SSF/2026/0418"}, "invoice_number"),
        ("inv_scanned_intra.pdf", {"total": "3850.50"}, "total"),
        ("inv_scanned_intra.pdf", {"invoice_number": "SSF/2026/0481"}, "invoice_number"),
    ],
)
def test_reader_b_disagreement_always_holds(app_env, monkeypatch, file, overrides, field):
    case = next(t for t in TRUTH if t["file"] == file)
    monkeypatch.setattr(textract, "analyze", lambda sha, pages: _reader_b(case, overrides))
    run = run_file(file)
    assert run.outcome == "hold" and "DISPUTED_VALUE" in run.reasons, run.reasons
    assert run.facts["fields"][field]["trust"] == "DISPUTED"


def test_reader_b_disagreeing_on_a_line_amount_holds(app_env, monkeypatch):
    case = next(t for t in TRUTH if t["file"] == "inv_scanned_intra.pdf")
    bad = json.loads(json.dumps(case))
    bad["fields"]["lines"][0]["amount"] = "2,904.00"
    monkeypatch.setattr(textract, "analyze", lambda sha, pages: _reader_b(bad))
    run = run_file("inv_scanned_intra.pdf")
    assert run.outcome == "hold" and "DISPUTED_VALUE" in run.reasons


def test_reader_b_silent_on_a_critical_scan_field_holds(app_env, monkeypatch):
    case = next(t for t in TRUTH if t["file"] == "inv_scanned_intra.pdf")

    def silent(sha: str, pages: int) -> textract.ReaderBResult:
        r = _reader_b(case)
        r.fields.pop("total")
        return r

    monkeypatch.setattr(textract, "analyze", silent)
    run = run_file("inv_scanned_intra.pdf")
    assert run.outcome == "hold" and run.facts["fields"]["total"]["trust"] == "DISPUTED"


def test_textract_down_degrades_digital_but_holds_scans(app_env, monkeypatch):
    def down(sha: str, pages: int) -> textract.ReaderBResult:
        raise RuntimeError("Textract unavailable")

    monkeypatch.setattr(textract, "analyze", down)
    digital = run_file("inv_clean_intra.pdf")
    assert digital.outcome == "approve" and digital.facts["reader_b"]["unavailable"] is True
    assert digital.facts["decision"]["trust_basis"].startswith("Reader B unavailable")
    scan = run_file("inv_scanned_intra.pdf")
    assert scan.outcome == "hold" and scan.reasons == ["SYSTEM_FAILSAFE"]


def test_scorecard_and_dashboard_reflect_runs(app_env):
    from fastapi.testclient import TestClient

    from app.api import insights
    from app.main import create_app

    run_file("inv_clean_intra.pdf")
    run_file("inv_math_error.pdf")
    with TestClient(create_app()) as client:
        sc = client.get("/api/scorecard").json()
        dash = client.get("/api/dashboard").json()
    assert sc["label"].startswith("Smoke test")
    assert sc["evaluated"] == 2 and sc["decisions_matched"] == 2 and sc["wrong_approvals"] == 0
    assert sc["wrong_approval_upper_bound_95"] == round(insights.upper_bound_zero(2), 3)
    assert dash["approved"] == 1 and dash["held"] == 1
    assert dash["holds_by_reason"]["TOTAL_MISMATCH"] == 1
    assert abs(insights.upper_bound_zero(20) - 0.139) < 0.001  # the "~14% at n=20" in doc 02


def test_review_queue_lists_latest_holds_with_owner_and_question(app_env):
    from fastapi.testclient import TestClient

    from app.main import create_app

    run_file("inv_clean_intra.pdf")
    math = run_file("inv_math_error.pdf")
    bank = run_file("sig3_bank_change.pdf")
    with TestClient(create_app()) as client:
        queue = client.get("/api/review").json()
        listed = client.get("/api/runs").json()
    assert [q["id"] for q in queue] == [math.id, bank.id]  # holds only, oldest first
    by_id = {q["id"]: q for q in queue}
    assert by_id[bank.id]["owner"] == bank.facts["decision"]["owner"] and by_id[bank.id]["owner"]
    assert "number already on file" in by_id[bank.id]["question"]
    assert all(q["question"] and q["headline"] for q in queue)
    assert all(r["replay"] is False for r in listed)


def test_review_queue_shows_a_resent_copy_of_an_invoice_once(app_env, monkeypatch):
    import hashlib

    from fastapi.testclient import TestClient

    from app.main import create_app

    run_file("sig3_bank_change.pdf")
    copy = (DATA / "invoices" / "sig3_bank_change.pdf").read_bytes() + b"\n% copy\n"
    original = (DATA / "invoices" / "sig3_bank_change.pdf").read_bytes()
    monkeypatch.setitem(
        BY_SHA, hashlib.sha256(copy).hexdigest(), BY_SHA[hashlib.sha256(original).hexdigest()]
    )
    run_id = runner.create_run(copy, "sig3_bank_change.pdf")
    runner.execute(run_id)
    with TestClient(create_app()) as client:
        queue = client.get("/api/review").json()
    assert [q["id"] for q in queue] == [run_id]  # the latest of the two files, listed once


def _choose(
    client,
    run_id: str,
    po: str,
    reviewer: str = "Asha (buyer)",
    reason: str = "PO-1090 is the Q4 order",
):
    return client.post(
        f"/api/runs/{run_id}/choose-po", json={"po": po, "reviewer": reviewer, "reason": reason}
    )


def test_reviewer_chooses_the_po_and_the_rerun_is_decided_on_it(app_env):
    from fastapi.testclient import TestClient

    from app.main import create_app

    held = run_file("sig2_two_pos.pdf")
    assert held.reasons == ["AMBIGUOUS_PO"]
    with TestClient(create_app()) as client:
        res = _choose(client, held.id, "PO-1090")
    assert res.status_code == 201
    with db.session_scope() as s:
        run = s.get(Run, res.json()["run_id"])
        assert run.rerun_of == held.id
        assert run.outcome == "approve" and run.facts["posting"]["posted"] is True
        assert run.facts["match"]["po"] == "PO-1090" and run.facts["match"]["chosen_by_reviewer"]
        ov = run.facts["po_override"]
        assert (ov["po"], ov["reviewer"], ov["answers_run"]) == ("PO-1090", "Asha (buyer)", held.id)
        assert ov["reason"] and ov["at"]
        recorded = [e for e in events.since(s, run.id, 0) if e.stage == "override"]
        assert len(recorded) == 1 and recorded[0].payload["reviewer"] == "Asha (buyer)"
        ok, _ = events.verify_chain(s)
        assert ok
    with TestClient(create_app()) as client:  # the scorecard still scores the system's own hold
        row = next(
            r
            for r in client.get("/api/scorecard").json()["rows"]
            if r["file"] == "sig2_two_pos.pdf"
        )
    assert row["run"] == held.id and row["match"] is True


def test_choose_po_only_among_the_listed_candidates_and_only_for_ambiguous_po(app_env):
    from fastapi.testclient import TestClient

    from app.main import create_app

    held = run_file("sig2_two_pos.pdf")
    bank = run_file("sig3_bank_change.pdf")
    with TestClient(create_app()) as client:
        not_listed = _choose(client, held.id, "PO-1042")
        wrong_hold = _choose(client, bank.id, "PO-1095")
        no_name = _choose(client, held.id, "PO-1090", reviewer="  ")
    assert not_listed.status_code == 422 and "PO-1090" in not_listed.json()["detail"]
    assert wrong_hold.status_code == 409  # a bank change is never resolved by picking a PO
    assert no_name.status_code == 422
    with db.session_scope() as s:
        assert s.query(Run).filter(Run.rerun_of.isnot(None)).count() == 0


def test_a_chosen_po_still_holds_when_another_check_fails(app_env):
    from fastapi.testclient import TestClient

    from app.main import create_app
    from app.master import Vendor, VendorBankAccount

    held = run_file("sig2_two_pos.pdf")
    with db.session_scope() as s:  # the vendor's verified account disappears from the master
        vendor = (
            s.query(Vendor)
            .filter(Vendor.gstin == held.facts["fields"]["vendor_gstin"]["value"])
            .one()
        )
        s.query(VendorBankAccount).filter(VendorBankAccount.vendor_id == vendor.id).delete()
    with TestClient(create_app()) as client:
        res = _choose(client, held.id, "PO-1090")
    with db.session_scope() as s:
        run = s.get(Run, res.json()["run_id"])
        assert run.outcome == "hold" and "BANK_DETAILS_CHANGED" in run.reasons
        assert run.facts["match"]["po"] == "PO-1090"  # the PO question is answered...
        assert run.facts["posting"]["posted"] is False  # ...but nothing posts


OUTSIDE = Path(__file__).resolve().parents[2] / "eval" / "data" / "outside"


@pytest.mark.skipif(not OUTSIDE.exists(), reason="run eval/world/outside.py first")
@pytest.mark.parametrize(
    ("file", "reason"),
    [
        ("truncated.pdf", "UNREADABLE_FILE"),
        ("password_protected.pdf", "UNREADABLE_FILE"),
        ("forty_pages.pdf", "PAGES_EXCEEDED"),
    ],
)
def test_hostile_files_hold_clearly_without_reading(app_env, monkeypatch, file, reason):
    calls = {"n": 0}

    def counting(*_a: object, **_k: object) -> qwen.ReadResult:
        calls["n"] += 1
        raise AssertionError("must not read")

    monkeypatch.setattr(qwen, "read_invoice", counting)
    run_id = runner.create_run((OUTSIDE / file).read_bytes(), file)
    runner.execute(run_id)
    with db.session_scope() as s:
        run = s.get(Run, run_id)
        assert run.outcome == "hold" and run.reasons == [reason]
        assert run.facts["decision"]["question"] and calls["n"] == 0
        assert "step could not finish" not in run.facts["decision"]["explanation"]
        q = run.facts["decision"]["question"]
        if file == "password_protected.pdf":
            assert "without a password" in q
        if file == "truncated.pdf":
            assert "damaged or cut off" in q and "password" not in q


@pytest.mark.skipif(not OUTSIDE.exists(), reason="run eval/world/outside.py first")
def test_image_uploads_become_one_page_pdfs(app_env):
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as client:
        ok = client.post(
            "/api/runs",
            files={
                "file": (
                    "phone_photo.jpg",
                    (OUTSIDE / "phone_photo.jpg").read_bytes(),
                    "image/jpeg",
                )
            },
        )
        bad = client.post("/api/runs", files={"file": ("notes.txt", b"hello", "text/plain")})
    assert ok.status_code == 201
    assert bad.status_code == 415
    with db.session_scope() as s:
        run = s.get(Run, ok.json()["run_id"])
        doc = s.get(Document, run.document_id)
        assert doc.filename == "phone_photo.pdf" and doc.pages == 1


@pytest.mark.skipif(not OUTSIDE.exists(), reason="run eval/world/outside.py first")
def test_the_same_photo_always_becomes_the_same_pdf():
    """A re-sent photo must be recognised as the same file (duplicate check and read cache)."""
    import time

    from app.api.runs import _image_to_pdf

    photo = (OUTSIDE / "phone_photo.jpg").read_bytes()
    first = _image_to_pdf(photo)
    time.sleep(1.1)  # Pillow used to stamp the current second into the PDF
    assert _image_to_pdf(photo) == first
