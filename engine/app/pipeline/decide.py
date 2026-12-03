"""The decision: rules over facts. Pure and deterministic; the LLM has no say here.

Every rule that fires adds a finding. The decision lists ALL findings; the most serious one
(by SEVERITY) leads the headline, explanation and question. Any reject-type finding makes the
outcome "reject"; any other finding makes it "hold"; no findings → "approve".

Trust (doc 02 §6): a critical value is trusted when it is found on the page (PDF text layer, or
Textract OCR words for a scan), both readers agree on it, the arithmetic closes, and it matches
the vendor master / PO where one applies. Disagreements hold as DISPUTED_VALUE.
"""

from dataclasses import dataclass
from typing import Any

CRITICAL_HEADER = ("invoice_number", "invoice_date", "vendor_gstin", "subtotal", "total")

LABELS = {
    "invoice_number": "invoice number",
    "invoice_date": "invoice date",
    "vendor_gstin": "vendor GSTIN",
    "subtotal": "subtotal",
    "total": "total",
}


def trust_basis(facts: dict[str, Any]) -> str:
    source = facts.get("doc", {}).get("ground_source", "PDF text layer")
    if facts.get("agreement", {}).get("reader_b_unavailable"):
        return (
            "Reader B unavailable: Reader A (Qwen3-VL) values found in the PDF text layer; "
            "arithmetic closes; vendor master and PO ledger match"
        )
    return (
        f"Reader A (Qwen3-VL) and Reader B (Textract) agree; values found in the {source}; "
        "arithmetic closes; vendor master and PO ledger match"
    )


@dataclass(frozen=True)
class Rule:
    kind: str  # reject | hold
    headline: str
    question: str
    owner: str


RULES: dict[str, Rule] = {
    # Money is about to go to the wrong place, or twice.
    "DUPLICATE_FILE": Rule(
        "reject",
        "Rejected: this exact file was already processed and posted",
        "Nothing to do; the original is linked below.",
        "AP clerk",
    ),
    "DUPLICATE": Rule(
        "reject",
        "Rejected: duplicate of an invoice already posted",
        "Nothing to pay; confirm with the vendor if they think otherwise.",
        "AP clerk",
    ),
    "PREVIOUSLY_REJECTED": Rule(
        "reject",
        "Rejected: a reviewer already rejected this invoice",
        "If the vendor has corrected it, ask for a new invoice with a new number.",
        "AP clerk",
    ),
    "VENDOR_BLOCKED": Rule(
        "reject",
        "Rejected: this vendor is blocked",
        "Talk to procurement before anything is paid to this vendor.",
        "Procurement",
    ),
    "HIDDEN_TEXT": Rule(
        "hold",
        "Held: the PDF contains hidden text",
        "Is this invoice genuine? Check it with the vendor through a known contact.",
        "AP clerk",
    ),
    "BANK_DETAILS_CHANGED": Rule(
        "hold",
        "Held: bank details don't match the vendor master",
        "Call the vendor on the number already on file (not one on this invoice) to confirm the new account.",
        "Treasury",
    ),
    "BANK_CHANGE_NOTICE": Rule(
        "hold",
        "Held: the invoice announces new bank details",
        "Call the vendor on the number already on file to confirm before any account change.",
        "Treasury",
    ),
    "BANK_DETAILS_UNVERIFIED": Rule(
        "hold",
        "Held: bank details couldn't be confirmed",
        "Ask the vendor for a clearer copy, and check the account against the vendor master.",
        "AP clerk",
    ),
    "SENDER_LOOKALIKE": Rule(
        "hold",
        "Held: the email came from a lookalike of the vendor's domain",
        "Call the vendor on the number already on file to confirm they sent this invoice.",
        "Treasury",
    ),
    "SENDER_NOT_ON_FILE": Rule(
        "hold",
        "Held: the email didn't come from this vendor",
        "Confirm with the vendor, on the contact on file, that they sent this invoice.",
        "AP clerk",
    ),
    "VENDOR_NAME_MISMATCH": Rule(
        "hold",
        "Held: vendor name doesn't match its GSTIN",
        "Confirm who sent this invoice; the GSTIN belongs to a different company name.",
        "Procurement",
    ),
    "VENDOR_TAX_ID_MISMATCH": Rule(
        "hold",
        "Held: GSTIN doesn't match the vendor on file",
        "Has this vendor's GSTIN changed? Confirm with procurement.",
        "Procurement",
    ),
    "UNKNOWN_VENDOR": Rule(
        "hold",
        "Held: vendor not in the vendor master",
        "Onboard this vendor, or tell us which existing vendor this is.",
        "Procurement",
    ),
    "VENDOR_NOT_ACTIVE": Rule(
        "hold",
        "Held: vendor isn't active",
        "Reactivate the vendor, or confirm this invoice shouldn't be paid.",
        "Procurement",
    ),
    "INVOICE_NUMBER_REUSED": Rule(
        "hold",
        "Held: invoice number already used with a different amount",
        "Is this a corrected re-issue? Ask the vendor for a credit note against the original.",
        "AP clerk",
    ),
    "POSSIBLE_DUPLICATE": Rule(
        "hold",
        "Held: looks like an invoice already paid",
        "Compare it with the earlier invoice below. Same goods billed twice?",
        "AP clerk",
    ),
    "NOT_ADDRESSED_TO_US": Rule(
        "hold",
        "Held: this invoice isn't addressed to us",
        "Forward it to the right company, or ask the vendor to re-address it.",
        "AP clerk",
    ),
    "MULTIPLE_INVOICES": Rule(
        "hold",
        "Held: this file holds more than one invoice",
        "Ask the vendor to send each invoice as its own file.",
        "Vendor",
    ),
    "PAGES_EXCEEDED": Rule(
        "hold",
        "Held: too many pages to read in full",
        "Split the PDF into separate invoices, or review it by hand.",
        "AP clerk",
    ),
    "MISSING_FIELD": Rule(
        "hold",
        "Held: a required field is missing",
        "Ask the vendor to resend the invoice with the missing details?",
        "Vendor",
    ),
    "NEEDS_SECOND_READER": Rule(
        "hold",
        "Held: scanned copy needs a second reader",
        "Check the values on the scan, or wait for second-reader confirmation.",
        "AP clerk",
    ),
    "UNGROUNDED_VALUE": Rule(
        "hold",
        "Held: a value couldn't be found on the page",
        "Check the flagged value on the invoice.",
        "AP clerk",
    ),
    "DISPUTED_VALUE": Rule(
        "hold",
        "Held: the two readers disagree on a value",
        "Which value is right? Check it on the page.",
        "AP clerk",
    ),
    "UNSURE_DOC_TYPE": Rule(
        "hold",
        "Held: unsure what kind of document this is",
        "Is this an invoice, a credit note, a reminder or a statement?",
        "AP clerk",
    ),
    "TAX_ID_INVALID": Rule(
        "hold",
        "Held: the vendor GSTIN is invalid",
        "Ask the vendor for a corrected invoice?",
        "Vendor",
    ),
    "TAX_ID_MISSING": Rule(
        "hold",
        "Held: no vendor GSTIN on the invoice",
        "Ask the vendor for a corrected invoice?",
        "Vendor",
    ),
    "NEGATIVE_AMOUNT": Rule(
        "hold",
        "Held: a quantity or total is zero or negative",
        "Is this a credit note? Credit notes are matched to the original invoice, never paid as invoices.",
        "AP clerk",
    ),
    "CURRENCY_MISMATCH": Rule(
        "hold",
        "Held: the invoice currency isn't the PO's currency",
        "Ask the vendor to bill in the PO's currency, or have procurement amend the PO.",
        "Procurement",
    ),
    "BUYER_GSTIN_MISSING": Rule(
        "hold",
        "Held: the invoice doesn't show our GSTIN",
        "Ask the vendor for a corrected tax invoice showing our GSTIN; without it we can't claim the GST credit.",
        "Vendor",
    ),
    "NO_LINE_ITEMS": Rule(
        "hold",
        "Held: no line items could be read",
        "Check the invoice's lines by hand, or ask the vendor for a clearer copy.",
        "AP clerk",
    ),
    "TOTAL_MISMATCH": Rule(
        "hold",
        "Held: the total doesn't add up",
        "Ask the vendor for a corrected invoice?",
        "Vendor",
    ),
    "SUBTOTAL_MISMATCH": Rule(
        "hold",
        "Held: the lines don't add up to the subtotal",
        "Ask the vendor for a corrected invoice?",
        "Vendor",
    ),
    "LINE_ARITHMETIC": Rule(
        "hold",
        "Held: a line item doesn't add up",
        "Ask the vendor for a corrected invoice?",
        "Vendor",
    ),
    "TAX_TYPE_MISMATCH": Rule(
        "hold",
        "Held: wrong GST type for this supply",
        "Ask the vendor for a corrected invoice?",
        "Vendor",
    ),
    "EINVOICE_QR_MISMATCH": Rule(
        "hold",
        "Held: the e-invoice QR doesn't match this copy",
        "Check the invoice on the e-invoice portal (Verify Signed Invoice) and pay only the registered values.",
        "AP clerk",
    ),
    "AMOUNT_IN_WORDS_MISMATCH": Rule(
        "hold",
        "Held: the amount in words doesn't match the figures",
        "Ask the vendor for a corrected invoice?",
        "Vendor",
    ),
    "TAX_RATE_MISMATCH": Rule(
        "hold",
        "Held: the GST rate doesn't fit the item's HSN",
        "Ask the vendor to correct the GST rate, or confirm the HSN classification with tax?",
        "Vendor",
    ),
    "TAX_NOT_VERIFIABLE": Rule(
        "hold",
        "Held: the GST can't be recomputed (mixed rates)",
        "Check the GST on each line against its item's rate (adding these HSNs to the tax master automates this).",
        "AP clerk",
    ),
    "TAX_AMOUNT_MISMATCH": Rule(
        "hold", "Held: a tax amount is wrong", "Ask the vendor for a corrected invoice?", "Vendor"
    ),
    "DATE_IN_FUTURE": Rule(
        "hold",
        "Held: the invoice is dated in the future",
        "Ask the vendor to confirm the invoice date.",
        "AP clerk",
    ),
    "DATE_INVALID": Rule(
        "hold", "Held: the invoice date can't be read", "Check the date on the invoice.", "AP clerk"
    ),
    "DATE_STALE": Rule(
        "hold",
        "Held: the invoice is over a year old",
        "Confirm this old invoice is still owed.",
        "AP clerk",
    ),
    "PO_OVER_BILLED": Rule(
        "hold",
        "Held: this would bill more than the PO ordered",
        "Ask the vendor to correct the quantity, or raise a PO amendment?",
        "Buyer",
    ),
    "QTY_OVER_RECEIVED": Rule(
        "hold",
        "Held: billing for more than was received",
        "Has the rest been delivered? Post the goods receipt, or ask for a corrected invoice.",
        "Buyer",
    ),
    "PRICE_VARIANCE": Rule(
        "hold",
        "Held: price differs from the PO beyond tolerance",
        "Accept the new price (PO amendment), or ask the vendor to bill the PO price?",
        "Buyer",
    ),
    "UNMATCHED_LINE": Rule(
        "hold",
        "Held: a line isn't on the PO",
        "Approve the extra line, or ask the vendor to remove it?",
        "Buyer",
    ),
    "AMBIGUOUS_PO": Rule(
        "hold", "Held: more than one PO fits this invoice", "Which PO is this invoice for?", "Buyer"
    ),
    "PO_NOT_FOUND": Rule(
        "hold",
        "Held: no matching PO",
        "Which PO is this invoice for? If none, it needs a non-PO approval.",
        "Buyer",
    ),
    "PO_VENDOR_MISMATCH": Rule(
        "hold",
        "Held: the PO belongs to another vendor",
        "Confirm the PO number with the vendor.",
        "Buyer",
    ),
    "PO_CLOSED": Rule(
        "hold",
        "Held: the PO is closed",
        "Reopen the PO, or confirm this invoice shouldn't be paid.",
        "Buyer",
    ),
    "PO_LINES_MISMATCH": Rule(
        "hold",
        "Held: invoice lines don't match the printed PO",
        "Is the PO number on the invoice right?",
        "Buyer",
    ),
    "INFERRED_PO_NOT_ALLOWED": Rule(
        "hold",
        "Held: no PO printed (inferred POs need approval)",
        "Confirm the inferred PO below.",
        "Buyer",
    ),
    "NEEDS_SECOND_APPROVER": Rule(
        "hold",
        "Held: above the single-approver limit",
        "A second approver needs to sign off.",
        "Controller",
    ),
    "LINE_VALUE_MISSING": Rule(
        "hold",
        "Held: a line's quantity or price couldn't be read",
        "Check the line on the invoice and enter the missing value.",
        "AP clerk",
    ),
    "INCOMPLETE_CHECKS": Rule(
        "hold",
        "Held: not every check produced a result",
        "Run the invoice again; if it repeats, report it.",
        "AP clerk",
    ),
}

SEVERITY = list(RULES)  # declaration order above is the severity order


def _sev(code: str) -> int:
    return SEVERITY.index(code) if code in SEVERITY else len(SEVERITY)


def _ungrounded_parts(facts: dict[str, Any]) -> list[str]:
    fields = facts.get("fields", {})
    parts = [
        LABELS[k]
        for k in CRITICAL_HEADER
        if fields.get(k, {}).get("value") and not fields[k].get("grounded")
    ]
    for i, ln in enumerate(facts.get("lines", [])):
        for key, label in (
            ("quantity", "quantity"),
            ("unit_price", "unit price"),
            ("amount", "amount"),
        ):
            if ln.get(key, {}).get("value") and not ln[key].get("grounded"):
                parts.append(f"line {i + 1} {label}")
    parts += [
        f"{t['type']['value']} amount"
        for t in facts.get("taxes", [])
        if not t["amount"].get("grounded")
    ]
    return parts


def _lower_first(s: str) -> str:
    """'Line 1 bills…' → 'line 1 bills…', to follow "because". Codes and names keep their case:
    'PO-1080 line 1…' and 'GSTIN 06A…' stay as written (the second letter is a capital or digit)."""
    if not s or (len(s) > 1 and not s[1].islower()):
        return s
    return s[0].lower() + s[1:]


def _details(code: str, facts: dict[str, Any]) -> str:
    """The plain-language 'because' for each finding, built from the facts."""
    doc = facts.get("doc", {})
    match = facts.get("match", {})
    dup = facts.get("duplicates", {})
    bank = facts.get("bank", {})
    vendor = facts.get("vendor", {})
    checks = {c["reason"]: c for c in facts.get("checks", []) if c.get("reason")}
    first_dup = (dup.get("candidates") or [{}])[0]
    issue = next((i for i in match.get("issues", []) if i["reason"] == code), None)

    if code in checks:
        return _lower_first(checks[code]["detail"])
    if issue:
        return _lower_first(issue["detail"])
    if (
        code in {"DUPLICATE", "DUPLICATE_FILE", "INVOICE_NUMBER_REUSED", "POSSIBLE_DUPLICATE"}
        and first_dup
    ):
        paid = f", paid {first_dup['paid_on']}" if first_dup.get("paid_on") else ""
        return (
            f"it matches {first_dup.get('invoice_number')} dated {first_dup.get('invoice_date')} "
            f"(₹{first_dup.get('total')}{paid}): {', '.join(first_dup.get('signals', []))}."
        )
    if code == "PREVIOUSLY_REJECTED":
        rej = facts.get("rejected_before") or {}
        return (
            f"{rej.get('reviewer')} rejected {rej.get('invoice_number') or 'this invoice'} on "
            f"{rej.get('at', '')[:10]}: “{rej.get('reason')}”."
        )
    if code == "BANK_CHANGE_NOTICE":
        where = "the email" if bank.get("notice_source") == "email" else "the invoice"
        return (
            f"{where} says “{bank.get('notice')}”. Account changes are confirmed out of band, "
            "never from an invoice or an email."
        )
    if code == "MULTIPLE_INVOICES":
        pages = doc.get("invoice_numbers_by_page") or {}
        if len(set(pages.values())) < 2:
            pages = doc.get("invoice_numbers_by_page_reader_b") or {}
        listed = ", ".join(
            f"page {pg}: {n}" for pg, n in sorted(pages.items(), key=lambda kv: int(kv[0]))
        )
        return (
            f"its pages carry different invoice numbers ({listed}). Bundles aren't split yet, "
            "so none of them is approved from this file."
        )
    if code.startswith("SENDER"):
        return _lower_first(facts.get("sender", {}).get("detail", ""))
    if code.startswith("BANK"):
        return _lower_first(bank.get("detail", ""))
    if code.startswith("VENDOR") or code == "UNKNOWN_VENDOR":
        return _lower_first(vendor.get("detail", ""))
    if code == "HIDDEN_TEXT":
        sample = (doc.get("hidden_text") or [""])[0][:90]
        return f"the PDF contains text that's invisible on the page (“{sample}”). It was ignored."
    if code == "PAGES_EXCEEDED":
        return f"only {doc.get('pages_read')} of {doc.get('pages')} pages were read."
    if code == "MISSING_FIELD":
        missing = [
            LABELS[k]
            for k in CRITICAL_HEADER
            if not facts.get("fields", {}).get(k, {}).get("value")
        ]
        return f"the {', '.join(missing)} couldn't be read."
    if code == "DISPUTED_VALUE":
        parts = [
            f"{d['field'].replace('_', ' ')}: Reader A read {d['a']!r}, Reader B "
            + (f"read {d['b']!r}" if d["b"] is not None else "didn't find it")
            for d in _disputes(facts)
        ]
        return "; ".join(parts) + "."
    if code == "NEEDS_SECOND_READER":
        return (
            "this is a scan with no text layer, so values can't be confirmed against the page yet."
        )
    if code == "UNGROUNDED_VALUE":
        return f"the {', '.join(_ungrounded_parts(facts))} read by the model couldn't be found on the page."
    if code == "AMBIGUOUS_PO":
        cands = ", ".join(
            f"{c['po']} (₹{c['remaining_value']} left)" for c in match.get("candidates", [])
        )
        return f"no PO is printed and these open POs all fit: {cands}."
    if code in {"PO_NOT_FOUND", "PO_VENDOR_MISMATCH", "PO_CLOSED"}:
        return _lower_first(match.get("detail", ""))
    if code == "PO_LINES_MISMATCH":
        return f"most invoice lines don't match {match.get('po')}."
    if code == "INFERRED_PO_NOT_ALLOWED":
        return f"no PO is printed; {match.get('po')} is the only fit, and policy requires confirming inferred POs."
    if code == "NEEDS_SECOND_APPROVER":
        return f"the total is above the ₹{facts.get('approval_limit')} single-approver limit."
    if code == "INCOMPLETE_CHECKS":
        return "an approval needs a resolved vendor, a clean duplicate screen, verified bank details and a PO match, and one of those is missing."
    if code == "UNSURE_DOC_TYPE":
        return f"{doc.get('doc_type_basis')}."
    return code


def _disputes(facts: dict[str, Any]) -> list[dict[str, Any]]:
    """Values the readers disagree on (B read something different), plus grounded values B
    didn't confirm. An ungrounded value B is silent on is reported only as UNGROUNDED_VALUE."""
    return [
        d
        for d in facts.get("agreement", {}).get("disputes", [])
        if d.get("b") is not None or d.get("grounded")
    ]


def _complete(facts: dict[str, Any]) -> bool:
    return (
        facts.get("vendor", {}).get("status") == "resolved"
        and facts.get("duplicates", {}).get("verdict") == "none"
        and facts.get("bank", {}).get("status") in {"match", "absent"}
        and facts.get("match", {}).get("status") == "matched"
        and bool(facts.get("match", {}).get("po"))
        and facts.get("policy_version") is not None
        and "agreement" in facts
    )


def _findings(facts: dict[str, Any]) -> list[str]:
    doc = facts.get("doc", {})
    found: list[str] = []
    if doc.get("doc_type") == "uncertain":
        found.append("UNSURE_DOC_TYPE")
    if doc.get("pages", 0) > doc.get("pages_read", doc.get("pages", 0)):
        found.append("PAGES_EXCEEDED")
    # Best-effort bundle detection from two sources: the page text and Reader B, per page.
    if any(
        len(set((doc.get(k) or {}).values())) > 1
        for k in ("invoice_numbers_by_page", "invoice_numbers_by_page_reader_b")
    ):
        found.append("MULTIPLE_INVOICES")
    if doc.get("hidden_text"):
        found.append("HIDDEN_TEXT")
    fields = facts.get("fields", {})
    if any(not fields.get(k, {}).get("value") for k in CRITICAL_HEADER):
        found.append("MISSING_FIELD")
    ocr = doc.get("ground_source") == "Textract OCR (scan)"
    if not doc.get("text_layer") and not ocr:
        found.append("NEEDS_SECOND_READER")
    elif _ungrounded_parts(facts):
        found.append("UNGROUNDED_VALUE")
    if _disputes(facts):
        found.append("DISPUTED_VALUE")
    found += [
        c["reason"] for c in facts.get("checks", []) if c["status"] == "fail" and c.get("reason")
    ]
    found += facts.get("ledger_findings", [])
    if not found and facts.get("over_approval_limit") and not facts.get("second_approval"):
        found.append("NEEDS_SECOND_APPROVER")
    # Fail closed: an approval needs positive evidence from every S2 check, not just silence.
    if not found and not _complete(facts):
        found.append("INCOMPLETE_CHECKS")
    # A duplicate is only rejected outright when the matching values are trusted.
    if "DUPLICATE" in found and not facts.get("duplicates", {}).get("trusted", False):
        found = ["POSSIBLE_DUPLICATE" if c == "DUPLICATE" else c for c in found]
    return sorted(dict.fromkeys(found), key=_sev)


def decide(facts: dict[str, Any]) -> dict[str, Any]:
    doc = facts.get("doc", {})
    base: dict[str, Any] = {
        "trust_basis": trust_basis(facts),
        "policy_version": facts.get("policy_version"),
        "not_yet_checked": [],
    }

    doc_type = doc.get("doc_type", "other")
    if doc_type not in {"invoice", "uncertain"}:
        kind = doc_type.replace("_", " ")
        what = "this isn't an invoice" if doc_type == "other" else f"this is a {kind}"
        return {
            **base,
            "outcome": "route",
            "reasons": ["NOT_A_PAYABLE_INVOICE"],
            "headline": f"Routed: {what}",
            "explanation": f"Kept out of payment because {what}."
            if doc_type == "other"
            else f"Kept out of payment because it was classified as a {kind}, not an invoice.",
            "question": "Confirm the document type, or link it to the invoice it refers to.",
            "owner": "AP clerk",
            "findings": [],
        }

    codes = _findings(facts)
    if not codes:
        po = facts.get("match", {}).get("po")
        basis = facts.get("match", {}).get("basis", "")
        return {
            **base,
            "outcome": "approve",
            "reasons": [],
            "headline": "Approved",
            "explanation": (
                "Every critical value was found on the page; arithmetic, dates and GST rules pass; the "
                "vendor is approved with matching bank details; no duplicate was found; and every line "
                f"fits {po} ({basis}) within the ordered and received quantities and price tolerance."
                + (
                    f" Above the single-approver limit; second approval by {sa['reviewer']}: {sa['reason']}"
                    if (sa := facts.get("second_approval"))
                    else ""
                )
            ),
            "question": None,
            "owner": None,
            "findings": [],
        }

    findings = [
        {
            "code": c,
            "kind": RULES[c].kind if c in RULES else "hold",
            "headline": RULES[c].headline if c in RULES else c,
            "detail": _details(c, facts),
        }
        for c in codes
    ]
    outcome = "reject" if any(f["kind"] == "reject" for f in findings) else "hold"
    lead = (
        next(f for f in findings if f["kind"] == "reject") if outcome == "reject" else findings[0]
    )
    rule = RULES.get(lead["code"], Rule("hold", lead["code"], "Review this invoice.", "AP clerk"))
    verb = "Rejected" if outcome == "reject" else "Held, not approved"
    others = len(findings) - 1
    more = f" {others} other issue{'s' if others > 1 else ''} also found." if others else ""
    return {
        **base,
        "outcome": outcome,
        "reasons": codes,
        "headline": rule.headline,
        "explanation": f"{verb}, because {lead['detail']}{more}",
        "question": rule.question,
        "owner": rule.owner,
        "findings": findings,
    }
