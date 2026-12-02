"""Turn printed text into exact values. Money is always Decimal; dates are locale-aware."""

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

_MONEY_JUNK = re.compile(r"(?i)(inr|rs\.?|₹|\$|usd)|/-\s*$|[,\s]")  # "/-" closes Indian amounts


_CURRENCY_ALIASES = {
    "INR": "INR",
    "₹": "INR",
    "RS": "INR",
    "RS.": "INR",
    "RUPEE": "INR",
    "RUPEES": "INR",
    "INDIAN RUPEE": "INR",
    "INDIAN RUPEES": "INR",
    "USD": "USD",
    "$": "USD",
    "US$": "USD",
    "US DOLLAR": "USD",
    "US DOLLARS": "USD",
    "EUR": "EUR",
    "€": "EUR",
    "EURO": "EUR",
    "EUROS": "EUR",
    "GBP": "GBP",
    "£": "GBP",
}
# Currency marks inside a printed amount ("$1,250.00", "USD 1,250"). Rupee marks are left out:
# they're the default and never conflict with an INR PO.
_FOREIGN_MARK = re.compile(r"(?i)(US\$|\bUSD\b|\bEUR\b|€|£|\bGBP\b|(?<![A-Z₹])\$)")


def norm_currency(raw: str | None) -> str | None:
    """'₹', 'Rs.', 'INR', 'rupees' → 'INR'; '$', 'US$' → 'USD'. Unknown text is kept as an
    upper-case code, so it can never silently equal the PO's currency."""
    if not raw or not str(raw).strip():
        return None
    key = " ".join(str(raw).strip().upper().split())
    return _CURRENCY_ALIASES.get(key, key)


def currency_in_amount(raw: str | None) -> str | None:
    """A foreign currency printed inside an amount, else None."""
    m = _FOREIGN_MARK.search(raw or "")
    return norm_currency(m.group(1)) if m else None


def parse_money(raw: str | None) -> Decimal | None:
    """'₹ 1,00,000.50' → Decimal('100000.50'). Handles Indian and Western digit grouping."""
    if raw is None:
        return None
    text = _MONEY_JUNK.sub("", str(raw)).strip()
    if text.startswith("(") and text.endswith(")"):  # accounting negative
        text = "-" + text[1:-1]
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def parse_int(raw: str | None) -> int | None:
    value = parse_money(raw)
    if value is None or value != value.to_integral_value():
        return None
    return int(value)


_DATE_FORMATS_DAYFIRST = ("%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d %b %Y", "%d %B %Y", "%Y-%m-%d")


def parse_date(raw: str | None, dayfirst: bool = True) -> date | None:
    """India (dayfirst) reads 03/04/2026 as 3 April. The tax pack decides the locale."""
    if not raw:
        return None
    text = str(raw).strip()
    formats = _DATE_FORMATS_DAYFIRST if dayfirst else ("%m/%d/%Y", "%Y-%m-%d", "%b %d, %Y")
    for fmt in formats:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def squash(text: str) -> str:
    """Comparison form for grounding: lowercase, no whitespace, no edge punctuation.

    '(INR)' and 'INR' compare equal; inner punctuation ('SSF/2026/0412') is kept.
    """
    return re.sub(r"^[^\w₹]+|[^\w₹]+$", "", re.sub(r"\s+", "", text)).lower()


def squash_number(text: str) -> str:
    """Comparison form for amounts: digits, sign and decimal point only."""
    return re.sub(r"[^0-9.\-]", "", text)
