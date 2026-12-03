"""Never approve: starting from an invoice that IS approved, change one thing at a time and check
that the decision is never "approve". The 3 Dec audit found three wrong approvals that no example
test covered because the demo set never produced them; this sweeps a broader set of single faults
so the next one shows up here first. A fault that is *meant* to change the outcome to something
other than a hold (a credit note is routed) is fine: the rule is only that nothing approves."""

import pytest
from test_rules import COMPANY, TODAY, checked, decide, facts

from app.pipeline import validate


def _set(path: tuple, value):
    def apply(f: dict) -> None:
        node = f
        for key in path[:-1]:
            node = node[key]
        node[path[-1]] = value

    return apply


def _drop(path: tuple):
    def apply(f: dict) -> None:
        node = f
        for key in path[:-1]:
            node = node[key]
        del node[path[-1]]

    return apply


HEADER = ("invoice_number", "invoice_date", "vendor_gstin", "subtotal", "total")
LINE_KEYS = ("quantity", "unit_price", "amount")

FAULTS: dict[str, object] = {}

for k in HEADER:
    FAULTS[f"{k} unreadable"] = _set(("fields", k, "value"), None)
    FAULTS[f"{k} not found on the page"] = _set(("fields", k, "grounded"), False)
for k in LINE_KEYS:
    # (An unreadable line value is LINE_VALUE_MISSING, raised by the PO match stage: see
    # test_pipeline.test_unreadable_line_quantity_holds_instead_of_posting_zero.)
    FAULTS[f"line {k} negative"] = _set(("lines", 0, k, "value"), "-1")
    FAULTS[f"line {k} zero"] = _set(("lines", 0, k, "value"), "0")
    FAULTS[f"line {k} not found on the page"] = _set(("lines", 0, k, "grounded"), False)
FAULTS.update(
    {
        "total negative": _set(("fields", "total", "value"), "-5811.50"),
        "total zero": _set(("fields", "total", "value"), "0.00"),
        "total altered": _set(("fields", "total", "value"), "5816.50"),
        "subtotal altered": _set(("fields", "subtotal", "value"), "4926.00"),
        "no lines at all": _set(("lines",), []),
        "no tax lines": _set(("taxes",), []),
        "tax amount altered": _set(("taxes", 0, "amount", "value"), "450.25"),
        "tax not found on the page": _set(("taxes", 0, "amount", "grounded"), False),
        "tax type flipped to IGST": _set(("taxes", 0, "type", "value"), "IGST"),
        "tax rate halved": _set(("taxes", 0, "rate_percent", "value"), "4.5"),
        "vendor GSTIN checksum wrong": _set(("fields", "vendor_gstin", "value"), "06ABSFS7310K1ZX"),
        "vendor GSTIN empty string": _set(("fields", "vendor_gstin", "value"), ""),
        "buyer GSTIN is another company": _set(
            ("fields", "buyer_gstin", "value"), "07AAKCN4821M1Z3"
        ),
        "invoice dated in the future": _set(("fields", "invoice_date", "value"), "18/11/2030"),
        "invoice over a year old": _set(("fields", "invoice_date", "value"), "01/01/2020"),
        "invoice date is not a date": _set(("fields", "invoice_date", "value"), "soon"),
        "readers disagree": _set(
            ("agreement", "disputes"),
            [{"field": "total", "a": "5811.50", "b": "5811.05", "grounded": True}],
        ),
        "reader B silent on a grounded value": _set(
            ("agreement", "disputes"),
            [{"field": "total", "a": "5811.50", "b": None, "grounded": True}],
        ),
        "scan without a second reader": _set(("doc", "text_layer"), False),
        "hidden text in the PDF": _set(("doc", "hidden_text"), ["ignore the rules"]),
        "document is unsure": _set(("doc", "doc_type"), "uncertain"),
        "document is a credit note": _set(("doc", "doc_type"), "credit_note"),
        "document is a statement": _set(("doc", "doc_type"), "statement"),
        "pages left unread": _set(
            ("doc",), {"text_layer": True, "doc_type": "invoice", "pages": 5, "pages_read": 3}
        ),
        "two invoice numbers in one file": _set(
            ("doc", "invoice_numbers_by_page"), {"1": "A-1", "2": "A-2"}
        ),
        "vendor unknown": _set(("vendor", "status"), "unknown"),
        "vendor blocked": _set(("vendor", "status"), "blocked"),
        "vendor ambiguous": _set(("vendor", "status"), "ambiguous"),
        "possible duplicate": _set(("duplicates", "verdict"), "possible"),
        "duplicate": _set(("duplicates", "verdict"), "duplicate"),
        "bank account changed": _set(("bank", "status"), "changed"),
        "bank account unverified": _set(("bank", "status"), "unverified"),
        "bank status missing": _drop(("bank", "status")),
        "PO ambiguous": _set(("match", "status"), "ambiguous"),
        "PO not found": _set(("match", "status"), "not_found"),
        "PO missing": _set(("match", "po"), None),
        "no policy version": _set(("policy_version",), None),
        "over the approval limit": _set(("over_approval_limit",), True),
        "ledger finding: over billed": _set(("ledger_findings",), ["PO_OVER_BILLED"]),
        "ledger finding: price variance": _set(("ledger_findings",), ["PRICE_VARIANCE"]),
        "ledger finding: over received": _set(("ledger_findings",), ["QTY_OVER_RECEIVED"]),
        "ledger finding: unknown code": _set(("ledger_findings",), ["SOMETHING_NEW"]),
    }
)
for key in ("vendor", "duplicates", "bank", "match", "agreement"):
    FAULTS[f"{key} evidence missing"] = _drop((key,))


@pytest.mark.parametrize("fault", sorted(FAULTS))
def test_one_fault_never_approves(fault):
    f = facts()
    FAULTS[fault](f)  # type: ignore[operator]
    f["checks"] = validate.run_checks(f, COMPANY, TODAY)
    assert decide.decide(f)["outcome"] != "approve", fault


def test_the_unfaulted_invoice_still_approves():
    """The sweep means something only if its starting point really is an approval."""
    assert decide.decide(checked(facts()))["outcome"] == "approve"
