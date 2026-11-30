"""Document type from two independent signals: keyword rules on the text, and the reader.

They must agree. Paying a credit note or a payment reminder is a classic, expensive AP error.
"""

import re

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


def combine(rule_type: str | None, reader_type: str) -> tuple[str, str]:
    """Returns (doc_type, basis). 'uncertain' when the two signals disagree."""
    if rule_type is None:
        return reader_type, "reader only (no text layer to check)"
    if rule_type == reader_type:
        return rule_type, "keyword rules and reader agree"
    return "uncertain", f"rules say {rule_type}, reader says {reader_type}"
