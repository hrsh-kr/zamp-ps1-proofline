"""Amounts in words, Indian style (lakh, crore, paise).

Indian invoices print the total twice: in figures and in words ("Rupees Fifty-Eight Thousand
One Hundred Fifteen and Fifty Paise Only"). The two must agree; a mismatch is a classic sign of
a typo or an edited invoice. `to_words` renders an amount; `from_words` reads one back.
"""

import re
from decimal import Decimal

_ONES = [
    "zero",
    "one",
    "two",
    "three",
    "four",
    "five",
    "six",
    "seven",
    "eight",
    "nine",
    "ten",
    "eleven",
    "twelve",
    "thirteen",
    "fourteen",
    "fifteen",
    "sixteen",
    "seventeen",
    "eighteen",
    "nineteen",
]
_TENS = ["_", "_", "twenty", "thirty", "forty", "fifty", "sixty", "seventy", "eighty", "ninety"]
_SMALL = {w: i for i, w in enumerate(_ONES)} | {w: i * 10 for i, w in enumerate(_TENS) if i >= 2}
_SCALES = {
    "hundred": 100,
    "thousand": 1_000,
    "lakh": 100_000,
    "lakhs": 100_000,
    "lac": 100_000,
    "lacs": 100_000,
    "crore": 10_000_000,
    "crores": 10_000_000,
}
_IGNORE = {
    "and",
    "only",
    "rupees",
    "rupee",
    "inr",
    "rs",
    "indian",
    "amount",
    "in",
    "words",
    "chargeable",
    "total",
    "the",
    "of",
    "a",
}


def _below_hundred(n: int) -> str:
    if n < 20:
        return _ONES[n]
    tens, ones = divmod(n, 10)
    return _TENS[tens] + (f"-{_ONES[ones]}" if ones else "")


def _below_thousand(n: int) -> str:
    hundreds, rest = divmod(n, 100)
    parts = [f"{_ONES[hundreds]} hundred"] if hundreds else []
    if rest:
        parts.append(_below_hundred(rest))
    return " ".join(parts)


def _integer_words(n: int) -> str:
    if n == 0:
        return "zero"
    parts = []
    crore, n = divmod(n, 10_000_000)
    lakh, n = divmod(n, 100_000)
    thousand, n = divmod(n, 1_000)
    if crore:
        parts.append(f"{_integer_words(crore)} crore")
    if lakh:
        parts.append(f"{_below_hundred(lakh)} lakh")
    if thousand:
        parts.append(f"{_below_hundred(thousand)} thousand")
    if n:
        parts.append(_below_thousand(n))
    return " ".join(parts)


def to_words(amount: Decimal) -> str:
    """5811.50 → 'Rupees Five Thousand Eight Hundred Eleven and Fifty Paise Only'."""
    rupees = int(amount)
    paise = int((amount - rupees) * 100 + Decimal("0.5"))
    text = f"Rupees {_integer_words(rupees)}"
    if paise:
        text += f" and {_below_hundred(paise)} paise"
    return " ".join(
        w.capitalize() if "-" not in w else "-".join(p.capitalize() for p in w.split("-"))
        for w in (text + " only").split()
    )


def _number(tokens: list[str]) -> int | None:
    total, current, seen = 0, 0, False
    for t in tokens:
        if t in _SMALL:
            current += _SMALL[t]
            seen = True
        elif t == "hundred":
            current = (current or 1) * 100
            seen = True
        elif t in _SCALES:
            total += (current or 1) * _SCALES[t]
            current = 0
            seen = True
        elif t.isdigit():
            current += int(t)
            seen = True
        else:
            return None  # a word we don't understand: don't guess
    return total + current if seen else None


def from_words(text: str) -> Decimal | None:
    """Read an amount written in words; None if any word isn't a number word."""
    words = [w for w in re.split(r"[\s,\-/]+", text.lower().replace(".", " ")) if w]
    paise_at = next((i for i, w in enumerate(words) if w in {"paise", "paisa"}), None)
    paise = 0
    if paise_at is not None:
        # The paise amount sits between the last "and" (or "rupees") and the word "paise".
        cut = max(
            (i for i in range(paise_at) if words[i] in {"and", "rupees", "rupee"}), default=None
        )
        if cut is None:
            return None
        p = _number([w for w in words[cut + 1 : paise_at] if w not in _IGNORE])
        if p is None or p >= 100:
            return None
        paise, words = p, words[:cut]
    rupee_words = [w for w in words if w not in _IGNORE]
    rupees = _number(rupee_words) if rupee_words else 0
    if rupees is None:
        return None
    return Decimal(rupees) + Decimal(paise) / 100


# "Amount in words: ... Only" / "Amount Chargeable (in words): INR ... Only" / "Rupees ... Only"
_PHRASE = re.compile(
    r"(?:in\s+words\s*\)?\s*[:\-]?\s*|(?<![a-z])(?=rupees\b))((?:inr|rs\.?|rupees)?[a-z\s,\-]+?)\s+only\b",
    re.IGNORECASE,
)


def find_amount_in_words(page_text: str) -> tuple[str, Decimal | None] | None:
    """The amount-in-words phrase printed on the page, and its value (None if unreadable)."""
    m = _PHRASE.search(page_text or "")
    if not m:
        return None
    phrase = m.group(1).strip()
    return phrase, from_words(phrase)
