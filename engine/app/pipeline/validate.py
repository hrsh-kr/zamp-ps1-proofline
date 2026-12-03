"""Validation: maths, dates, GST rules. All in code, all Decimal. The reader never does sums.

Each check returns pass | fail | skip with a plain-language detail and the fields it concerns.
"""

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from decimal import Decimal
from itertools import product
from typing import Any, Literal

from app.pipeline.normalize import parse_date, parse_int, parse_money
from app.taxpacks import india, words

Status = Literal["pass", "fail", "skip"]

LINE_TOL = Decimal("0.01")
TAX_TOL = Decimal("0.05")
TOTAL_TOL = Decimal("1.00")  # rupee round-off is common on Indian invoices
# GST rates in use, old and new (the 22 Sep 2025 rationalisation kept 5/18/40 and dropped 12/28).
GST_SLABS = [Decimal(x) for x in ("0", "0.25", "3", "5", "12", "18", "28", "40")]


@dataclass
class Check:
    id: str
    label: str
    status: Status
    detail: str
    reason: str | None = None  # decision reason code when this check fails
    fields: list[str] = field(default_factory=list)


def inr(x: Decimal) -> str:
    sign = "-" if x < 0 else ""
    whole, frac = f"{abs(x):.2f}".split(".")
    if len(whole) > 3:
        head, tail = whole[:-3], whole[-3:]
        parts: list[str] = []
        while len(head) > 2:
            parts.insert(0, head[-2:])
            head = head[:-2]
        whole = ",".join([p for p in [head, *parts] if p] + [tail])
    return f"{sign}₹{whole}.{frac}"


def _v(facts: dict[str, Any], name: str) -> str | None:
    f = facts["fields"].get(name) or {}
    return f.get("value")


def _row_rate(ttype: str, rate: Decimal) -> Decimal:
    """The share of the taxable value a tax row carries. IGST r is r. A CGST/SGST row normally
    prints half the slab (9% of an 18% supply); when the rate given for it is itself a slab and
    doubling it isn't (18 → 36), the reader put the combined rate on the half row: use half."""
    if "IGST" in ttype:
        return rate
    if rate * 2 in GST_SLABS or rate not in GST_SLABS:
        return rate
    return rate / 2


def _slabs(taxes: list[dict[str, Any]]) -> set[Decimal]:
    """The GST rates an invoice charges: IGST r → r; CGST/SGST rows → twice their share."""
    out: set[Decimal] = set()
    for t in taxes:
        ttype = (t["type"]["value"] or "").upper()
        rate = parse_money(t["rate_percent"]["value"])
        if rate is None:
            continue
        if "IGST" in ttype:
            out.add(rate)
        elif "CGST" in ttype:
            out.add(_row_rate(ttype, rate) * 2)
    return out


def _pct(rate: Decimal) -> str:
    return f"{format(rate.normalize(), 'f')}%"  # normalize() alone prints 10 as 1E+1


def _norm_gstin(s: str) -> str:
    return india.normalize_gstin(s)


def _norm_number(s: str) -> str:
    return "".join(s.split()).upper()


def _norm_date(s: str) -> str:
    return str(parse_date(s) or s)


def _norm_money(s: str) -> str:
    value = parse_money(s)
    return f"{value:.2f}" if value is not None else s  # 19824.0 and 19824.00 are the same


SPLIT_MAX_LINES = 10  # the search tries every way to give each line one rate: 3^10 at most


def _split_by_rate(
    lines: list[dict[str, Any]], taxes: list[dict[str, Any]]
) -> list[Decimal] | None:
    """For an invoice charging several GST rates whose HSNs the tax master doesn't know: a rate for
    each line (from the rates the invoice itself prints) such that every rate's printed tax equals
    that rate times its lines. None when no assignment fits, or the invoice is too big to search.

    This checks the invoice's own arithmetic, not whether each rate is the legal one for its goods
    (that needs the HSN in the tax master), so a fit is reported as "rates not verified"."""
    tax_by_rate: dict[Decimal, Decimal] = {}
    for t in taxes:
        ttype = (t["type"]["value"] or "").upper()
        rate, amt = parse_money(t["rate_percent"]["value"]), parse_money(t["amount"]["value"])
        if rate is None or amt is None:
            return None
        share = _row_rate(ttype, rate)
        if "IGST" in ttype:
            slab = share
        elif any(k in ttype for k in ("CGST", "SGST", "UTGST")):
            slab = share * 2
        else:
            return None  # cess and other taxes aren't a share of the taxable value
        tax_by_rate[slab] = tax_by_rate.get(slab, Decimal("0")) + amt
    amounts = [parse_money(ln["amount"]["value"]) for ln in lines]
    rates = sorted(r for r in tax_by_rate if r > 0)
    if not rates or len(rates) != len(tax_by_rate) or len(rates) > 3:
        return None
    if any(a is None for a in amounts) or not 0 < len(amounts) <= SPLIT_MAX_LINES:
        return None
    for combo in product(rates, repeat=len(amounts)):
        base = dict.fromkeys(rates, Decimal("0"))
        for rate, amt in zip(combo, amounts, strict=True):
            base[rate] += amt  # type: ignore[operator]
        if all(abs(base[r] * r / 100 - tax_by_rate[r]) <= Decimal("1.00") for r in rates):
            return list(combo)
    return None


def gst_checks(
    facts: dict[str, Any],
    hsn_rate: Callable[[str | None], tuple[str, Decimal] | None],
    page_text: str,
) -> list[Check]:
    """Indian-invoice checks: GST rate vs the tax master's HSN rate, amount in words vs figures,
    and the e-invoice QR vs the printed invoice. Each adds a row only when it applies."""
    out: list[Check] = []

    # GST rate fits the HSN
    known = []
    for ln in facts.get("lines", []):
        hit = hsn_rate(ln.get("hsn", {}).get("value"))
        if hit:
            known.append((hit[0], hit[1], ln.get("description", {}).get("value") or "line"))
    charged = _slabs(facts.get("taxes", []))
    if known and charged:
        expected = {rate for _, rate, _ in known}
        wrong = [(h, r, d) for h, r, d in known if r not in charged]
        extra = charged - expected if len(known) == len(facts.get("lines", [])) else set()
        if wrong or extra:
            got = ", ".join(_pct(r) for r in sorted(charged))
            why = "; ".join(
                f"HSN {h} ({d}) is {_pct(r)} in the tax master" for h, r, d in wrong
            ) or (f"every line is {', '.join(_pct(r) for r in sorted(expected))} in the tax master")
            out.append(
                Check(
                    "gst_rate",
                    "GST rate fits each HSN",
                    "fail",
                    f"{why}, but the invoice charges {got}.",
                    "TAX_RATE_MISMATCH",
                    ["taxes", "lines"],
                )
            )
        else:
            out.append(
                Check(
                    "gst_rate",
                    "GST rate fits each HSN",
                    "pass",
                    f"{len(known)} line{'s' if len(known) != 1 else ''} at {', '.join(_pct(r) for r in sorted(expected))}, as the tax master expects.",
                    fields=["taxes", "lines"],
                )
            )

    # Amount in words
    found = words.find_amount_in_words(page_text)
    total = parse_money(_v(facts, "total"))
    if found:
        phrase, value = found
        if value is None:
            out.append(
                Check(
                    "amount_words",
                    "Amount in words matches the figures",
                    "skip",
                    f"Couldn't read “{phrase}” as an amount, so it wasn't compared.",
                    fields=["total"],
                )
            )
        elif total is not None and abs(value - total) > Decimal("0.01"):
            out.append(
                Check(
                    "amount_words",
                    "Amount in words matches the figures",
                    "fail",
                    f"In words the invoice says {inr(value)} (“{phrase}”), but in figures {inr(total)}.",
                    "AMOUNT_IN_WORDS_MISMATCH",
                    ["total"],
                )
            )
        elif total is not None:
            out.append(
                Check(
                    "amount_words",
                    "Amount in words matches the figures",
                    "pass",
                    f"“{phrase}” = {inr(value)}, the same as the total.",
                    fields=["total"],
                )
            )

    # E-invoice QR
    qr = facts.get("einvoice") or {}
    if qr.get("found"):
        data = qr.get("data") or {}
        diffs = []
        pairs = [
            (
                "seller GSTIN",
                data.get("SellerGstin"),
                _v(facts, "vendor_gstin"),
                _norm_gstin,
            ),
            (
                "buyer GSTIN",
                data.get("BuyerGstin"),
                _v(facts, "buyer_gstin"),
                _norm_gstin,
            ),
            (
                "invoice number",
                data.get("DocNo"),
                _v(facts, "invoice_number"),
                _norm_number,
            ),
            (
                "date",
                data.get("DocDt"),
                _v(facts, "invoice_date"),
                _norm_date,
            ),
            (
                "total",
                data.get("TotInvVal"),
                _v(facts, "total"),
                _norm_money,
            ),
        ]
        for label, in_qr, printed, norm in pairs:
            if in_qr is None or printed is None:
                continue
            if norm(str(in_qr)) != norm(str(printed)):
                diffs.append(f"{label}: QR {in_qr}, printed {printed}")
        if not qr.get("signature_valid"):
            diffs.append("the QR's signature doesn't verify")
        if diffs:
            out.append(
                Check(
                    "einvoice",
                    "E-invoice QR matches the invoice",
                    "fail",
                    "The registered e-invoice differs from this copy: " + "; ".join(diffs) + ".",
                    "EINVOICE_QR_MISMATCH",
                    ["total", "invoice_number"],
                )
            )
        else:
            out.append(
                Check(
                    "einvoice",
                    "E-invoice QR matches the invoice",
                    "pass",
                    f"Seller, buyer, number, date and total match the signed QR (IRN {str(data.get('Irn', ''))[:12]}…; "
                    f"signature verified with the {qr.get('trust', 'test key')}).",
                    fields=["total", "invoice_number"],
                )
            )
    return out


def run_checks(
    facts: dict[str, Any],
    company_gstin: str,
    today: date,
    hsn_rate: Callable[[str | None], tuple[str, Decimal] | None] | None = None,
    page_text: str = "",
    accept_consistent_unlisted: bool = False,
) -> list[dict[str, Any]]:
    checks: list[Check] = []
    add = checks.append

    # Required fields
    labels = {"invoice_number": "Invoice number", "invoice_date": "Invoice date", "total": "Total"}
    missing = [k for k in labels if not _v(facts, k)]
    add(
        Check(
            "required",
            "Required fields present",
            "fail" if missing else "pass",
            f"Missing: {', '.join(labels[k] for k in missing)}."
            if missing
            else "Invoice number, date and total are present.",
            "MISSING_FIELD" if missing else None,
            missing,
        )
    )

    # Date
    d = parse_date(_v(facts, "invoice_date"))
    if not _v(facts, "invoice_date"):
        add(
            Check(
                "date",
                "Invoice date is plausible",
                "skip",
                "No date to check.",
                fields=["invoice_date"],
            )
        )
    elif d is None:
        add(
            Check(
                "date",
                "Invoice date is plausible",
                "fail",
                f"Couldn't read '{_v(facts, 'invoice_date')}' as a date.",
                "DATE_INVALID",
                ["invoice_date"],
            )
        )
    elif d > today + timedelta(days=1):
        add(
            Check(
                "date",
                "Invoice date is plausible",
                "fail",
                f"{d:%d %b %Y} is in the future.",
                "DATE_IN_FUTURE",
                ["invoice_date"],
            )
        )
    elif d < today - timedelta(days=365):
        add(
            Check(
                "date",
                "Invoice date is plausible",
                "fail",
                f"{d:%d %b %Y} is more than a year old.",
                "DATE_STALE",
                ["invoice_date"],
            )
        )
    else:
        add(
            Check(
                "date",
                "Invoice date is plausible",
                "pass",
                f"Issued {d:%d %b %Y}.",
                fields=["invoice_date"],
            )
        )

    # GSTINs
    vg = _v(facts, "vendor_gstin")
    if not vg:
        add(
            Check(
                "vendor_gstin",
                "Vendor GSTIN is valid",
                "fail",
                "No vendor GSTIN on the invoice.",
                "TAX_ID_MISSING",
                ["vendor_gstin"],
            )
        )
    elif not india.is_valid_gstin(vg):
        add(
            Check(
                "vendor_gstin",
                "Vendor GSTIN is valid",
                "fail",
                f"{vg} fails the GSTIN format or checksum.",
                "TAX_ID_INVALID",
                ["vendor_gstin"],
            )
        )
    else:
        state = india.gstin_state(vg) or f"state {india.normalize_gstin(vg)[:2]}"
        add(
            Check(
                "vendor_gstin",
                "Vendor GSTIN is valid",
                "pass",
                f"{india.normalize_gstin(vg)} is valid (checksum OK, {state}).",
                fields=["vendor_gstin"],
            )
        )

    bg = _v(facts, "buyer_gstin")
    ours_on_page = india.normalize_gstin(company_gstin) in india.normalize_gstin(page_text)
    if not bg and not ours_on_page:
        # A GST tax invoice must show the recipient's GSTIN (CGST Rule 46); without it the input
        # tax credit can't be claimed, and nothing on the page says the invoice is ours.
        add(
            Check(
                "buyer",
                "Addressed to us",
                "fail",
                f"No buyer GSTIN is printed, and our GSTIN ({company_gstin}) isn't on the page.",
                "BUYER_GSTIN_MISSING",
                ["buyer_gstin"],
            )
        )
    elif not bg:
        add(
            Check(
                "buyer",
                "Addressed to us",
                "pass",
                f"Our GSTIN {company_gstin} is printed on the page.",
                fields=["buyer_gstin"],
            )
        )
    elif india.normalize_gstin(bg) != india.normalize_gstin(company_gstin):
        add(
            Check(
                "buyer",
                "Addressed to us",
                "fail",
                f"Billed to GSTIN {india.normalize_gstin(bg)}, not ours ({company_gstin}).",
                "NOT_ADDRESSED_TO_US",
                ["buyer_gstin"],
            )
        )
    else:
        add(
            Check(
                "buyer",
                "Addressed to us",
                "pass",
                f"Billed to our GSTIN {company_gstin}.",
                fields=["buyer_gstin"],
            )
        )

    # Line arithmetic
    lines = facts.get("lines", [])
    bad_lines = []
    line_sum = Decimal("0")
    for i, ln in enumerate(lines, 1):
        qty, rate, amt = (
            parse_int(ln["quantity"]["value"]),
            parse_money(ln["unit_price"]["value"]),
            parse_money(ln["amount"]["value"]),
        )
        if amt is not None:
            line_sum += amt
        if (
            qty is not None
            and rate is not None
            and amt is not None
            and abs(qty * rate - amt) > LINE_TOL
        ):
            bad_lines.append(
                f"line {i}: {qty} × {inr(rate)} = {inr(qty * rate)}, printed {inr(amt)}"
            )
    # Quantities and totals must be positive. A negative "invoice" is a credit note in disguise,
    # and posting one would hand back PO balance that has already been billed.
    negatives = []
    for i, ln in enumerate(lines, 1):
        q = parse_int(ln["quantity"]["value"])
        if q is not None and q <= 0:  # an unreadable quantity is LINE_VALUE_MISSING, not this
            negatives.append(f"line {i} quantity is {q}")
    for key, label in (("subtotal", "subtotal"), ("total", "total")):
        amount = parse_money(_v(facts, key))
        if amount is not None and amount <= 0:
            negatives.append(f"the {label} is {inr(amount)}")
    add(
        Check(
            "positive",
            "Quantities and totals are positive",
            "fail" if negatives else "pass",
            "; ".join(negatives).capitalize() + "."
            if negatives
            else "Every quantity and the total are above zero.",
            "NEGATIVE_AMOUNT" if negatives else None,
            ["lines", "total"],
        )
    )
    if not lines:
        # An invoice with no readable lines can't be matched to the PO, and approving it would post
        # nothing against the PO's balance (so the same goods could be billed again).
        add(
            Check(
                "lines",
                "Line items add up",
                "fail",
                "No line items could be read, so nothing can be matched to the PO.",
                "NO_LINE_ITEMS",
                ["lines"],
            )
        )
    else:
        add(
            Check(
                "lines",
                "Line items add up",
                "fail" if bad_lines else "pass",
                "; ".join(bad_lines)
                if bad_lines
                else f"{len(lines)} line{'s' if len(lines) != 1 else ''}: quantity × rate = amount on each.",
                "LINE_ARITHMETIC" if bad_lines else None,
                ["lines"],
            )
        )

    subtotal = parse_money(_v(facts, "subtotal"))
    if subtotal is not None and lines:
        diff = line_sum - subtotal
        ok = abs(diff) <= LINE_TOL * len(lines)
        add(
            Check(
                "subtotal",
                "Lines sum to the subtotal",
                "pass" if ok else "fail",
                f"Lines sum to {inr(line_sum)}; subtotal is {inr(subtotal)}."
                if ok
                else f"Lines sum to {inr(line_sum)} but the subtotal says {inr(subtotal)} ({inr(diff)} apart).",
                None if ok else "SUBTOTAL_MISMATCH",
                ["subtotal", "lines"],
            )
        )

    # Taxes: amounts and type
    taxes = facts.get("taxes", [])
    tax_sum = Decimal("0")
    bad_tax = []
    types = []
    for t in taxes:
        ttype = (t["type"]["value"] or "").upper()
        types.append(ttype)
        rate, amt = parse_money(t["rate_percent"]["value"]), parse_money(t["amount"]["value"])
        if amt is not None:
            tax_sum += amt
        if subtotal is not None and rate is not None and amt is not None:
            share = _row_rate(ttype, rate)
            expected = (subtotal * share / 100).quantize(Decimal("0.01"))
            if abs(expected - amt) > TAX_TOL:
                bad_tax.append(
                    f"{ttype} {_pct(share)} of {inr(subtotal)} is {inr(expected)}, printed {inr(amt)}"
                )
    # Tax rows at more than one rate (5% and 18% rows): "rate x whole subtotal" doesn't apply.
    mixed_rows = len(_slabs(taxes)) > 1

    def _unlisted_split() -> list[Decimal] | None:
        return _split_by_rate(lines, taxes) if accept_consistent_unlisted else None

    def _split_check(split: list[Decimal]) -> Check:
        by_rate = "; ".join(
            f"line{'s' if len(idx) > 1 else ''} {', '.join(map(str, idx))} at {_pct(r)}"
            for r in sorted(set(split))
            if (idx := [i for i, s in enumerate(split, 1) if s == r])
        )
        return Check(
            "tax_amounts",
            "Tax amounts are correct",
            "pass",
            f"Each rate's tax equals its rate × its lines ({by_rate}). The HSNs aren't all in the tax "
            "master, so the rates themselves weren't checked against the goods.",
            None,
            ["taxes", "lines"],
        )

    # Line by line, when the tax master knows every line's HSN: Indian invoices often mix rates
    # (5% on some lines, 18% on others), so "one rate x subtotal" isn't the right test for them.
    per_line: list[Decimal] = []
    for ln in lines:
        hit = hsn_rate(ln.get("hsn", {}).get("value")) if hsn_rate else None
        amt = parse_money(ln["amount"]["value"])
        if hit is None or amt is None:
            per_line = []
            break
        per_line.append(amt * hit[1] / 100)
    if taxes and per_line and len(per_line) == len(lines):
        expected_tax = sum(per_line, Decimal("0")).quantize(Decimal("0.01"))
        ok = abs(expected_tax - tax_sum) <= max(TAX_TOL * len(lines), Decimal("1.00"))
        add(
            Check(
                "tax_amounts",
                "Tax amounts are correct",
                "pass" if ok else "fail",
                f"Line by line at the tax master's rates the tax is {inr(expected_tax)}; the invoice charges {inr(tax_sum)}."
                if not ok
                else f"Recomputed line by line at the tax master's rates: {inr(expected_tax)}, as charged.",
                None if ok else "TAX_AMOUNT_MISMATCH",
                ["taxes", "lines"],
            )
        )
    elif taxes and mixed_rows and subtotal and (split := _unlisted_split()):
        add(_split_check(split))
    elif taxes and mixed_rows and subtotal:
        add(
            Check(
                "tax_amounts",
                "Tax amounts are correct",
                "fail",
                f"The invoice taxes lines at {', '.join(_pct(r) for r in sorted(_slabs(taxes)))}, and their HSNs "
                "aren't all in the tax master, so the tax can't be recomputed line by line.",
                "TAX_NOT_VERIFIABLE",
                ["taxes", "lines"],
            )
        )
    elif taxes and bad_tax and subtotal:
        effective = tax_sum / subtotal * 100
        one_rate = any(abs(effective - r) <= Decimal("0.05") for r in GST_SLABS)
        # Mixed rates pull the effective rate BELOW the highest rate printed; above it is an overcharge.
        overcharge = bool(_slabs(taxes)) and effective > max(_slabs(taxes)) + Decimal("0.05")
        if not (one_rate or overcharge) and (split := _unlisted_split()):
            add(_split_check(split))
        elif one_rate or overcharge:
            add(
                Check(
                    "tax_amounts",
                    "Tax amounts are correct",
                    "fail",
                    "; ".join(bad_tax),
                    "TAX_AMOUNT_MISMATCH",
                    ["taxes"],
                )
            )
        else:
            add(
                Check(
                    "tax_amounts",
                    "Tax amounts are correct",
                    "fail",
                    f"The tax ({inr(tax_sum)}) is {effective.quantize(Decimal('0.1'))}% of the subtotal, not one GST rate: "
                    "either the lines carry different rates or the tax is wrong, and their HSNs aren't all in "
                    "the tax master, so it can't be recomputed line by line.",
                    "TAX_NOT_VERIFIABLE",
                    ["taxes", "lines"],
                )
            )
    elif taxes:
        add(
            Check(
                "tax_amounts",
                "Tax amounts are correct",
                "fail" if bad_tax else "pass",
                "; ".join(bad_tax) if bad_tax else "Each tax line equals its rate × subtotal.",
                "TAX_AMOUNT_MISMATCH" if bad_tax else None,
                ["taxes"],
            )
        )

    # Judge the supply against the buyer printed on the invoice (an invoice billed to someone else
    # is already held as NOT_ADDRESSED_TO_US; its tax type is still checked on its own terms).
    buyer_for_tax = company_gstin if not bg else (bg if india.is_valid_gstin(bg) else "")
    if bg and not buyer_for_tax and taxes:
        add(
            Check(
                "tax_type",
                "Right GST type for the supply",
                "skip",
                f"The buyer GSTIN as read ({bg}) isn't valid, so the supply type wasn't judged.",
                fields=["taxes", "buyer_gstin"],
            )
        )
    if vg and india.is_valid_gstin(vg) and taxes and buyer_for_tax:
        intra = india.is_intra_state(vg, buyer_for_tax)
        has_igst = any("IGST" in t for t in types)
        has_split = any("CGST" in t for t in types) and any(
            "SGST" in t or "UTGST" in t for t in types
        )
        vs = india.gstin_state(vg) or india.normalize_gstin(vg)[:2]
        us = india.gstin_state(buyer_for_tax) or buyer_for_tax[:2]
        if intra and has_split and not has_igst:
            add(
                Check(
                    "tax_type",
                    "Right GST type for the supply",
                    "pass",
                    f"Both parties in {us}: intra-state, so CGST + SGST is correct.",
                    fields=["taxes"],
                )
            )
        elif not intra and has_igst and not has_split:
            add(
                Check(
                    "tax_type",
                    "Right GST type for the supply",
                    "pass",
                    f"{vs} → {us} is inter-state, so IGST is correct.",
                    fields=["taxes"],
                )
            )
        else:
            need = "CGST + SGST" if intra else "IGST"
            got = " + ".join(types) or "no GST"
            add(
                Check(
                    "tax_type",
                    "Right GST type for the supply",
                    "fail",
                    f"Vendor in {vs}, buyer in {us}: this supply needs {need}, but the invoice charges {got}.",
                    "TAX_TYPE_MISMATCH",
                    ["taxes", "vendor_gstin"],
                )
            )

    # Total
    total = parse_money(_v(facts, "total"))
    if total is not None and subtotal is not None:
        expected_total = subtotal + tax_sum
        diff = total - expected_total
        ok = abs(diff) <= TOTAL_TOL
        add(
            Check(
                "total",
                "Subtotal + tax = total",
                "pass" if ok else "fail",
                f"{inr(subtotal)} + {inr(tax_sum)} tax = {inr(expected_total)}, matching the total."
                if ok
                else f"{inr(subtotal)} + {inr(tax_sum)} tax = {inr(expected_total)}, but the invoice says {inr(total)} ({inr(abs(diff))} {'more' if diff > 0 else 'less'}).",
                None if ok else "TOTAL_MISMATCH",
                ["total", "subtotal", "taxes"],
            )
        )

    checks += gst_checks(facts, hsn_rate or (lambda _h: None), page_text)
    return [asdict(c) for c in checks]
