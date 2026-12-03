"""Hold-only guards added after the 3 Dec audit. Each case below was approved before the fix:
a negative-quantity "invoice" (which also freed PO balance for a second bill of the same goods),
an invoice in another currency than its PO, an invoice with no buyer GSTIN, and the same goods
re-billed within days against a different PO. Two false holds are covered too: ordinary body text
("as per our quotation", "no credit note without...") no longer makes the document type unsure."""

import sys
from copy import deepcopy
from decimal import Decimal
from pathlib import Path

import pytest
from test_pipeline import BY_SHA, DATA, TRUTH, run_file
from test_rules import COMPANY, TODAY, checked, decide, facts

from app import db
from app.models import Run
from app.pipeline import ledger, runner, validate
from app.pipeline.classify import by_title
from app.pipeline.normalize import currency_in_amount, norm_currency
from app.pipeline.schema import Value
from app.pipeline.textlayer import Word
from app.readers import qwen
from app.seed import reset_demo
from app.storage import sha256

needs_truth = pytest.mark.skipif(not TRUTH, reason="run eval/world/render.py first")

# --- rules -------------------------------------------------------------------------------------


def test_negative_quantity_holds():
    f = facts()
    f["lines"][0]["quantity"]["value"] = "-500"
    d = decide.decide(checked(f))
    assert d["outcome"] == "hold" and "NEGATIVE_AMOUNT" in d["reasons"]
    assert "line 1 quantity is -500" in d["explanation"].lower()


@pytest.mark.parametrize("total", ["-5811.50", "0.00"])
def test_zero_or_negative_total_holds(total):
    d = decide.decide(checked(facts(total=total)))
    assert d["outcome"] == "hold" and "NEGATIVE_AMOUNT" in d["reasons"]


def test_missing_buyer_gstin_holds_unless_our_gstin_is_on_the_page():
    f = facts()
    f["fields"]["buyer_gstin"]["value"] = None
    f["checks"] = validate.run_checks(f, COMPANY, TODAY, page_text="Bill to: someone")
    d = decide.decide(f)
    assert d["outcome"] == "hold" and d["reasons"] == ["BUYER_GSTIN_MISSING"]

    f["checks"] = validate.run_checks(
        f, COMPANY, TODAY, page_text=f"Bill to: Northline GSTIN {COMPANY}"
    )
    assert decide.decide(f)["outcome"] == "approve"


@pytest.mark.parametrize(
    "raw, code",
    [
        ("₹", "INR"),
        ("Rs.", "INR"),
        ("inr", "INR"),
        ("Indian Rupees", "INR"),
        ("$", "USD"),
        ("US$", "USD"),
        ("usd", "USD"),
        ("€", "EUR"),
        ("SGD", "SGD"),
        ("", None),
        (None, None),
    ],
)
def test_currency_names_normalise(raw, code):
    assert norm_currency(raw) == code


def test_foreign_marks_in_printed_amounts():
    assert currency_in_amount("$1,250.00") == "USD"
    assert currency_in_amount("USD 1,250") == "USD"
    assert currency_in_amount("€ 900") == "EUR"
    assert currency_in_amount("₹ 1,250.00") is None
    assert currency_in_amount("Rs. 1,250/-") is None


# --- document type from the title ---------------------------------------------------------------


def _words(*rows: tuple[str, float, float]) -> list[Word]:
    """(text, top, height) rows → words on page 1, one word per token."""
    out = []
    for text, top, h in rows:
        for i, tok in enumerate(text.split()):
            out.append(Word(tok, 1, 0.1 + i * 0.05, top, 0.14 + i * 0.05, top + h))
    return out


def test_title_decides_over_body_text():
    invoice = _words(
        ("Sharma Steel & Fasteners", 0.03, 0.015),
        ("TAX INVOICE", 0.08, 0.03),
        ("As per our quotation Q-2291", 0.30, 0.012),
        ("No credit note without return challan", 0.9, 0.01),
    )
    assert by_title(invoice) == "invoice"


def test_credit_note_title_still_routes_even_when_it_cites_an_invoice():
    note = _words(
        ("Original Invoice No SSF/2026/0412", 0.05, 0.012),
        ("CREDIT NOTE", 0.10, 0.03),
    )
    assert by_title(note) == "credit_note"


@pytest.mark.parametrize(
    "title, expected",
    [
        ("CREDIT NOTE", "credit_note"),
        ("PROFORMA INVOICE", "quote"),
        ("PAYMENT REMINDER", "reminder"),
        ("STATEMENT OF ACCOUNT", "statement"),
    ],
)
def test_non_invoice_titles_win_over_an_invoice_keyword_of_the_same_size(title, expected):
    same_size = _words(("Tax Invoice No SSF/2026/0412", 0.05, 0.03), (title, 0.10, 0.03))
    larger_invoice_word_below = _words((title, 0.05, 0.02), ("Invoice No 0412", 0.12, 0.02))
    assert by_title(same_size) == expected
    assert by_title(larger_invoice_word_below) == expected


def test_zero_quantity_holds():
    f = facts()
    f["lines"][1]["quantity"]["value"] = "0"
    d = decide.decide(checked(f))
    assert "NEGATIVE_AMOUNT" in d["reasons"]


def test_no_title_keyword_falls_back_to_the_whole_text():
    assert by_title(_words(("Acme", 0.05, 0.02), ("Payment reminder", 0.7, 0.01))) == "reminder"


# --- end to end --------------------------------------------------------------------------------


def _with_reader_a(monkeypatch, change):
    real = qwen.read_invoice

    def patched(sha: str, pages: int, version: str | None = None) -> qwen.ReadResult:
        r = real(sha, pages, version)
        change(r.extraction)
        return r

    monkeypatch.setattr(qwen, "read_invoice", patched)


@needs_truth
def test_invoice_in_another_currency_than_the_po_holds(app_env, monkeypatch):
    _with_reader_a(monkeypatch, lambda ex: setattr(ex, "currency", Value(value="USD")))
    run = run_file("inv_clean_intra.pdf")
    assert run.outcome == "hold" and "CURRENCY_MISMATCH" in run.reasons
    assert run.facts["match"]["currency"]["found"] == "USD"
    assert run.facts["posting"]["posted"] is False


@needs_truth
def test_a_dollar_sign_on_the_total_holds_even_if_the_currency_reads_inr(app_env, monkeypatch):
    def dollar(ex):
        ex.total = Value(value=ex.total.value, source_text=f"${ex.total.value}")

    _with_reader_a(monkeypatch, dollar)
    run = run_file("inv_clean_intra.pdf")
    assert "CURRENCY_MISMATCH" in run.reasons


@needs_truth
def test_rupee_spellings_match_an_inr_po(app_env, monkeypatch):
    _with_reader_a(monkeypatch, lambda ex: setattr(ex, "currency", Value(value="Rs.")))
    run = run_file("inv_clean_intra.pdf")
    assert run.outcome == "approve", run.reasons
    assert run.facts["match"]["currency"]["status"] == "match"


def test_post_refuses_a_non_positive_quantity_even_if_asked():
    f = {
        "fields": {"invoice_number": {"value": "X-1"}, "total": {"value": "100.00"}},
        "match": {
            "po": "PO-1",
            "rows": [
                {"matched": True, "this_qty": -5, "po_line_id": 1, "ordered": 10, "po_line_no": 1}
            ],
        },
        "as_of": "2026-12-01",
    }
    with db.session_scope() as s:
        res = ledger.post(s, f, "v-1", "doc-1", "run-1", None)
    assert res == {
        "posted": False,
        "reason": "NEGATIVE_AMOUNT",
        "detail": "A quantity or the total isn't positive, so nothing is posted.",
    }


# Rendered variants of a demo invoice (needs the eval generator and reportlab).
WORLD = Path(__file__).resolve().parents[2] / "eval" / "world"


@pytest.fixture
def render_mod():
    pytest.importorskip("reportlab")
    sys.path.insert(0, str(WORLD))
    try:
        import render

        yield render
    finally:
        sys.path.remove(str(WORLD))


def _truth(render, inv) -> dict:
    v = render.VENDORS[inv.vendor]
    return {
        "file": inv.file,
        "fields": {
            "invoice_number": inv.number,
            "invoice_date": inv.date,
            "po_number": inv.po,
            "vendor_name": v.name,
            "vendor_gstin": v.gstin,
            "buyer_gstin": render.BUYER.gstin,
            "subtotal": str(inv.subtotal),
            "total": str(inv.total),
            "taxes": [{"type": a, "rate": str(r), "amount": str(m)} for a, r, m in inv.taxes()],
            "bank_account": v.bank_account,
            "ifsc": v.ifsc,
            "lines": [
                {
                    "description": ln.description,
                    "hsn": ln.hsn,
                    "qty": ln.qty,
                    "rate": str(ln.rate),
                    "amount": str(ln.amount),
                }
                for ln in inv.lines
            ],
        },
    }


def _run_variant(render, base: str, **changes) -> Run:
    inv = deepcopy(next(i for i in render.invoices() if i.file == base))
    for k, v in changes.items():
        setattr(inv, k, v)
    pdf = render.draw(inv)
    BY_SHA[sha256(pdf)] = _truth(render, inv)
    run_id = runner.create_run(pdf, inv.file)
    runner.execute(run_id)
    with db.session_scope() as s:
        return s.get(Run, run_id)


@needs_truth
def test_negative_invoice_cannot_free_po_balance_for_a_second_bill(app_env, render_mod):
    r = render_mod
    assert run_file("inv_clean_intra.pdf").outcome == "approve"  # PO-1042 bolts now fully billed
    bolts = r.Line("Hex bolts M8 x 40, zinc plated", "7318", -500, Decimal("6.40"))
    neg = _run_variant(
        r, "inv_clean_intra.pdf", file="neg.pdf", number="SSF/2026/0991", lines=[bolts]
    )
    assert neg.outcome == "hold" and "NEGATIVE_AMOUNT" in neg.reasons
    again = r.Line("Hex bolts M8 x 40, zinc plated", "7318", 500, Decimal("6.40"))
    rebill = _run_variant(
        r, "inv_clean_intra.pdf", file="rebill.pdf", number="SSF/2026/0992", lines=[again]
    )
    assert rebill.outcome == "hold" and "PO_OVER_BILLED" in rebill.reasons


@needs_truth
def test_same_goods_on_another_po_within_a_week_is_a_possible_duplicate(app_env, render_mod):
    r = render_mod
    boxes = [r.Line("Corrugated boxes 5-ply 450x300x300", "4819", 1000, Decimal("38.50"))]
    first = _run_variant(
        r, "inv_clean_igst.pdf", file="a.pdf", number="DPL-1", po="PO-1057", lines=boxes
    )
    assert first.outcome == "approve", first.reasons
    second = _run_variant(
        r, "inv_clean_igst.pdf", file="b.pdf", number="DPL-2", po="PO-1090", lines=boxes
    )
    assert second.outcome == "hold" and "POSSIBLE_DUPLICATE" in second.reasons
    signals = second.facts["duplicates"]["candidates"][0]["signals"]
    assert "a different PO quoted" in signals


@needs_truth
def test_body_text_mentioning_a_quotation_or_credit_note_still_approves(app_env, render_mod):
    for note in ("As per our quotation Q-2291.", "No credit note without return challan."):
        with db.session_scope() as s:
            reset_demo(s)
        run = _run_variant(render_mod, "inv_clean_intra.pdf", file="q.pdf", bank_note=note)
        assert run.outcome == "approve", (note, run.reasons)


# --- reviewer resolution ------------------------------------------------------------------------


def _resolve(client, run_id: str, action: str, reviewer: str = "Meera (controller)"):
    return client.post(
        f"/api/runs/{run_id}/resolve",
        json={"action": action, "reviewer": reviewer, "reason": "Checked against the contract"},
    )


@pytest.fixture
def low_approval_limit():
    """A policy version with a ₹1,000 single-approver limit, removed afterwards."""
    from app.policy import DEFAULT_YAML, PolicyVersion

    with db.session_scope() as s:
        version = (s.query(PolicyVersion).count() or 0) + 1
        yaml = DEFAULT_YAML.replace(
            "second_approver_over_inr: 500000.00", "second_approver_over_inr: 1000.00"
        )
        assert yaml != DEFAULT_YAML
        s.add(PolicyVersion(version=version, yaml=yaml, author="test"))
    yield
    with db.session_scope() as s:
        s.query(PolicyVersion).filter(PolicyVersion.author == "test").delete()


@needs_truth
def test_second_approver_signs_off_and_every_check_runs_again(app_env, low_approval_limit):
    from fastapi.testclient import TestClient

    from app import events
    from app.main import create_app

    held = run_file("inv_clean_intra.pdf")
    assert held.reasons == ["NEEDS_SECOND_APPROVER"]
    with TestClient(create_app()) as client:
        res = _resolve(client, held.id, "second_approval")
        assert res.status_code == 201
        again = _resolve(client, held.id, "second_approval")
        assert again.status_code == 409  # answered once
        queue = [r["id"] for r in client.get("/api/review").json()]
    with db.session_scope() as s:
        run = s.get(Run, res.json()["run_id"])
        assert run.rerun_of == held.id and run.outcome == "approve"
        assert run.facts["posting"]["posted"] is True
        assert "second approval by Meera (controller)" in run.facts["decision"]["explanation"]
        assert any(e.stage == "override" for e in events.since(s, run.id, 0))
    assert held.id not in queue


@needs_truth
def test_second_approval_cannot_override_any_other_hold(app_env):
    from fastapi.testclient import TestClient

    from app.main import create_app

    bank = run_file("sig3_bank_change.pdf")
    with TestClient(create_app()) as client:
        res = _resolve(client, bank.id, "second_approval")
    assert res.status_code == 409
    with db.session_scope() as s:
        assert s.query(Run).filter(Run.rerun_of.isnot(None)).count() == 0


@needs_truth
def test_reviewer_can_close_any_hold_as_rejected_and_it_leaves_the_queue(app_env):
    from fastapi.testclient import TestClient

    from app import events
    from app.main import create_app

    bank = run_file("sig3_bank_change.pdf")
    clean = run_file("inv_clean_intra.pdf")
    with TestClient(create_app()) as client:
        assert bank.id in [r["id"] for r in client.get("/api/review").json()]
        res = _resolve(client, bank.id, "reject")
        approved = _resolve(client, clean.id, "reject")
        queue = [r["id"] for r in client.get("/api/review").json()]
        listed = next(r for r in client.get("/api/runs").json() if r["id"] == bank.id)
    assert res.status_code == 201 and res.json()["run_id"] == bank.id
    assert approved.status_code == 409  # only holds are resolved
    assert bank.id not in queue
    assert listed["resolution"]["action"] == "reject"
    with db.session_scope() as s:
        run = s.get(Run, bank.id)
        assert run.facts["posting"]["posted"] is False
        recorded = [e for e in events.since(s, bank.id, 0) if e.stage == "override"]
        assert recorded and recorded[-1].payload["kind"] == "rejected_by_reviewer"
        ok, _ = events.verify_chain(s)
        assert ok


@needs_truth
def test_second_approval_still_holds_when_another_check_fails_on_the_rerun(
    app_env, low_approval_limit
):
    from fastapi.testclient import TestClient

    from app.main import create_app
    from app.master import Vendor, VendorBankAccount

    held = run_file("inv_clean_intra.pdf")
    assert held.reasons == ["NEEDS_SECOND_APPROVER"]
    with db.session_scope() as s:  # the vendor's verified account disappears before the sign-off
        vendor = (
            s.query(Vendor)
            .filter(Vendor.gstin == held.facts["fields"]["vendor_gstin"]["value"])
            .one()
        )
        s.query(VendorBankAccount).filter(VendorBankAccount.vendor_id == vendor.id).delete()
    with TestClient(create_app()) as client:
        res = _resolve(client, held.id, "second_approval")
    with db.session_scope() as s:
        run = s.get(Run, res.json()["run_id"])
        assert run.outcome == "hold" and "BANK_DETAILS_CHANGED" in run.reasons
        assert run.facts["posting"]["posted"] is False


@needs_truth
def test_a_rejection_sticks_to_reruns_and_resent_copies(app_env):
    from fastapi.testclient import TestClient

    from app.main import create_app

    bank = run_file("sig3_bank_change.pdf")
    with TestClient(create_app()) as client:
        assert _resolve(client, bank.id, "reject").status_code == 201
        rerun_id = client.post(f"/api/runs/{bank.id}/rerun").json()["run_id"]
        queue = [r["id"] for r in client.get("/api/review").json()]
    with db.session_scope() as s:
        rerun = s.get(Run, rerun_id)
        assert rerun.outcome == "reject" and "PREVIOUSLY_REJECTED" in rerun.reasons
        assert "Meera (controller)" in rerun.facts["decision"]["explanation"]
    assert rerun_id not in queue

    # Another copy of the same invoice (a fresh upload of different bytes) is rejected too.
    pdf = (DATA / "invoices" / "sig3_bank_change.pdf").read_bytes() + b"\n% resent\n"
    BY_SHA[sha256(pdf)] = BY_SHA[sha256((DATA / "invoices" / "sig3_bank_change.pdf").read_bytes())]
    copy_id = runner.create_run(pdf, "resent.pdf")
    runner.execute(copy_id)
    with db.session_scope() as s:
        copy = s.get(Run, copy_id)
        assert copy.outcome == "reject" and "PREVIOUSLY_REJECTED" in copy.reasons


@needs_truth
def test_a_rejected_over_limit_invoice_cannot_be_second_approved_later(app_env, low_approval_limit):
    from fastapi.testclient import TestClient

    from app.main import create_app

    held = run_file("inv_clean_intra.pdf")
    assert held.reasons == ["NEEDS_SECOND_APPROVER"]
    with TestClient(create_app()) as client:
        assert _resolve(client, held.id, "reject").status_code == 201
        assert _resolve(client, held.id, "second_approval").status_code == 409
        rerun_id = client.post(f"/api/runs/{held.id}/rerun").json()["run_id"]
        with db.session_scope() as s:
            rerun = s.get(Run, rerun_id)
            assert rerun.outcome == "reject" and "PREVIOUSLY_REJECTED" in rerun.reasons
        assert _resolve(client, rerun_id, "second_approval").status_code == 409


# --- round-2 robustness ------------------------------------------------------------------------


@needs_truth
def test_same_file_read_by_two_runs_at_once_still_decides(app_env, monkeypatch):
    """The other run stores the read first (simulated inside our read); ours mustn't fail."""
    from app.models import ReaderResult

    real = qwen.read_invoice

    def racing(sha: str, pages: int, version: str | None = None) -> qwen.ReadResult:
        r = real(sha, pages, version)
        from app.config import get_settings

        with db.session_scope() as s:  # a concurrent run of the same bytes finishes first
            s.add(
                ReaderResult(
                    sha256=sha,
                    reader="qwen",
                    prompt_version=qwen.prompt_version(),
                    model=get_settings().reader_a_model,
                    result=r.extraction.model_dump(),
                    usage={"model": "stub"},
                )
            )
        return r

    monkeypatch.setattr(qwen, "read_invoice", racing)
    run = run_file("inv_clean_intra.pdf")
    assert run.outcome == "approve", run.reasons


@needs_truth
def test_an_internal_error_never_shows_its_raw_text(app_env, monkeypatch):
    def boom(sha: str, pages: int, version: str | None = None) -> qwen.ReadResult:
        raise RuntimeError("INSERT INTO secret_table VALUES (...)")

    monkeypatch.setattr(qwen, "read_invoice", boom)
    run = run_file("inv_clean_intra.pdf")
    assert run.reasons == ["SYSTEM_FAILSAFE"]
    assert "secret_table" not in run.facts["decision"]["explanation"]
    assert "internal error (RuntimeError" in run.facts["decision"]["explanation"]


def test_a_document_that_is_not_an_invoice_reads_naturally():
    d = decide.decide(checked(facts(doc_type="other")))
    assert d["outcome"] == "route" and d["headline"] == "Routed: this isn't an invoice"


def test_an_empty_upload_says_it_is_empty(app_env):
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as client:
        res = client.post("/api/runs", files={"file": ("empty.pdf", b"", "application/pdf")})
    assert res.status_code == 422 and "empty" in res.json()["detail"]


def test_explanations_keep_codes_capitalised():
    from app.pipeline.decide import _lower_first

    assert _lower_first("PO-1080 line 1 ordered 100") == "PO-1080 line 1 ordered 100"
    assert _lower_first("GSTIN 06AAKCN4821M1Z5 is valid") == "GSTIN 06AAKCN4821M1Z5 is valid"
    assert _lower_first("Line 1 bills a quantity of -5") == "line 1 bills a quantity of -5"
    assert _lower_first("A") == "a" and _lower_first("") == ""


def test_run_list_limit_is_validated_not_a_server_error(app_env):
    from fastapi.testclient import TestClient

    from app.main import create_app

    with TestClient(create_app()) as client:
        assert client.get("/api/runs?limit=-5").status_code == 422
        assert client.get("/api/runs?limit=0").status_code == 422
        assert client.get("/api/runs?limit=201").status_code == 422
        assert client.get("/api/runs?limit=200").status_code == 200


@needs_truth
def test_every_read_endpoint_answers(app_env):
    """Smoke test for routes no other test calls: master data, audit chain, page image, live stream."""
    from fastapi.testclient import TestClient

    from app.main import create_app

    run = run_file("inv_clean_intra.pdf")
    with TestClient(create_app()) as client:
        pos = client.get("/api/master/purchase-orders").json()
        assert pos and {"number", "vendor", "status", "lines"} <= set(pos[0])
        assert client.get("/api/master/vendors").status_code == 200
        posted = client.get("/api/master/posted-invoices").json()
        assert any(
            p["invoice_number"] == run.facts["fields"]["invoice_number"]["value"] for p in posted
        )
        audit = client.get("/api/audit/verify").json()
        assert audit["ok"] is True
        detail = client.get(f"/api/runs/{run.id}").json()
        img = client.get(f"/api/documents/{detail['document_id']}/pages/1.png")
        assert img.status_code == 200 and img.headers["content-type"] == "image/png"
        assert client.get(f"/api/documents/{detail['document_id']}/pages/99.png").status_code == 404
        stream = client.get(f"/api/runs/{run.id}/events?after=0").text
        assert "event: stage" in stream and "event: end" in stream
        assert "event: error" in client.get("/api/runs/nope/events").text


def test_invoice_with_no_readable_lines_holds_instead_of_posting_nothing(app_env, monkeypatch):
    """Found by the never-approve sweep: with every line unreadable, the header, tax and PO all
    checked out and the invoice was approved and posted, consuming none of the PO's balance."""
    real = qwen.read_invoice

    def no_lines(sha: str, pages: int, version: str | None = None) -> qwen.ReadResult:
        r = real(sha, pages, version)
        r.extraction.lines = []
        return r

    monkeypatch.setattr(qwen, "read_invoice", no_lines)
    run = run_file("inv_clean_intra.pdf")
    assert run.outcome == "hold" and "NO_LINE_ITEMS" in run.reasons
    assert run.facts["posting"]["posted"] is False


# --- freight-type lines that aren't on the PO ---------------------------------------------------


def _po_lines_plus(extra: list[tuple[str, str]]):
    """Invoice lines that match every line of PO-1042 (1 unit each), plus (description, amount) extras."""
    from sqlalchemy import select

    from app import policy as policy_mod
    from app.master import POLine, PurchaseOrder

    with db.session_scope() as s:
        po = s.scalar(select(PurchaseOrder).where(PurchaseOrder.number == "PO-1042"))
        pls = list(s.scalars(select(POLine).where(POLine.po_number == "PO-1042")))
        lines = [
            {
                "index": i,
                "description": pl.description,
                "hsn": pl.hsn,
                "qty": 1,
                "unit_price": pl.unit_price,
                "amount": pl.unit_price,
            }
            for i, pl in enumerate(pls, 1)
        ]
        for desc, amount in extra:
            lines.append(
                {
                    "index": len(lines) + 1,
                    "description": desc,
                    "hsn": None,
                    "qty": None,
                    "unit_price": None,
                    "amount": Decimal(amount),
                }
            )
        _, pol, _ = policy_mod.active(s)
        pol.matching.extra_charge_max_pct = Decimal(
            "5"
        )  # the option is off by default; on for these tests
        goods = sum((pl.unit_price for pl in pls), Decimal("0"))
        return ledger._evaluate(s, po, lines, pol, None), goods, pol


def test_a_small_freight_line_is_accepted_and_a_large_one_is_not(app_env):
    ev, goods, pol = _po_lines_plus([("Freight charges", "0.40")])
    assert ev["fits"] and ev["charges"] and ev["charges"][0]["amount"] == "0.40"
    assert goods * pol.matching.extra_charge_max_pct / 100 >= Decimal("0.40")  # inside the limit
    big, _, _ = _po_lines_plus([("Freight charges", "5000.00")])
    assert not big["fits"] and big["issues"][0]["reason"] == "UNMATCHED_LINE"
    assert "policy limit" in big["issues"][0]["detail"]


def test_only_freight_words_with_a_positive_amount_count_as_a_charge(app_env):
    for desc, amount in (("Spare gearbox", "0.40"), ("Freight charges", "-0.40")):
        ev, _, _ = _po_lines_plus([(desc, amount)])
        assert not ev["fits"] and not ev["charges"], desc


def test_freight_is_held_when_the_policy_limit_is_zero(app_env):
    from sqlalchemy import select

    from app import policy as policy_mod
    from app.master import PurchaseOrder

    _, _, pol = _po_lines_plus([("Freight charges", "0.40")])
    pol.matching.extra_charge_max_pct = Decimal("0")
    with db.session_scope() as s:
        po = s.scalar(select(PurchaseOrder).where(PurchaseOrder.number == "PO-1042"))
        lines = [
            {
                "index": 1,
                "description": "Freight charges",
                "hsn": None,
                "qty": None,
                "unit_price": None,
                "amount": Decimal("10.00"),
            }
        ]
        assert not ledger._evaluate(s, po, lines, pol, None)["fits"]
    assert policy_mod  # imported for parity with the helper
