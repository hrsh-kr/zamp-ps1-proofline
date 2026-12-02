"""Document type from two independent signals: keyword rules on the text, and the reader.

They must agree. Paying a credit note or a payment reminder is a classic, expensive AP error.
"""

import re
from bisect import bisect_right
from collections.abc import Sequence

from app.pipeline.textlayer import Word

_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("credit_note", re.compile(r"\bcredit\s+note\b", re.I)),
    ("statement", re.compile(r"\bstatement\s+of\s+account\b", re.I)),
    ("reminder", re.compile(r"\b(payment\s+reminder|overdue\s+notice|final\s+reminder)\b", re.I)),
    ("quote", re.compile(r"\b(quotation|proforma)\b", re.I)),
    ("invoice", re.compile(r"\b(tax\s+invoice|invoice)\b", re.I)),
]


def by_rules(text: str) -> str | None:
    for doc_type, pattern in _RULES:  # order matters: "credit note" beats "invoice"
        if pattern.search(text):
            return doc_type
    return None


TITLE_ZONE = 0.4  # the top 40% of page 1, where a document's title is printed


def by_title(words: Sequence[Word]) -> str | None:
    """The document type from its title, near the top of page 1. Body text such as "as per our
    quotation Q-2291" or "no credit note without a return challan" doesn't change what the
    document is. Conservative: "invoice" wins only when it is set in strictly larger type than
    every other document keyword in the title zone; a credit note, reminder, statement or quote
    keyword at the same size or larger wins instead (a credit note cites "Invoice No"). Falls back
    to `by_rules` on the whole text when no keyword is in the title zone."""
    zone = [w for w in words if w.page == 1 and w.top < TITLE_ZONE]
    text, starts = "", []
    for w in zone:
        starts.append(len(text))
        text += w.text + " "
    tallest: dict[str, tuple[float, float]] = {}  # type → (height, top of its tallest mention)
    for doc_type, pattern in _RULES:
        for m in pattern.finditer(text):
            w = zone[bisect_right(starts, m.start()) - 1]
            h = round(w.bottom - w.top, 3)
            if doc_type not in tallest or (h, -w.top) > (
                tallest[doc_type][0],
                -tallest[doc_type][1],
            ):
                tallest[doc_type] = (h, w.top)
    if not tallest:
        return by_rules(" ".join(w.text for w in words))
    others = {t: v for t, v in tallest.items() if t != "invoice"}
    if "invoice" in tallest and all(v[0] < tallest["invoice"][0] for v in others.values()):
        return "invoice"
    return max(others.items(), key=lambda kv: (kv[1][0], -kv[1][1]))[0]


def combine(rule_type: str | None, reader_type: str) -> tuple[str, str]:
    """Returns (doc_type, basis). 'uncertain' when the two signals disagree."""
    if rule_type is None:
        return reader_type, "reader only (no text layer to check)"
    if rule_type == reader_type:
        return rule_type, "keyword rules and reader agree"
    return "uncertain", f"rules say {rule_type}, reader says {reader_type}"
