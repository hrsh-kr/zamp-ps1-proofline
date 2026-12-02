"""Grounding: find each value the reader returned on the actual page.

A value that can't be found on the page is not trusted, however confident the reader sounds.
On 30 Nov, Nova Pro invented three whole invoices from one page image; this is the guard.
"""

from decimal import Decimal, InvalidOperation
from typing import Any

from app.pipeline.normalize import squash, squash_number
from app.pipeline.textlayer import TextLayer, Word

MAX_WINDOW = 8


def _bbox(words: list[Word]) -> dict[str, Any]:
    return {
        "page": words[0].page,
        "bbox": [
            round(min(w.x0 for w in words), 4),
            round(min(w.top for w in words), 4),
            round(max(w.x1 for w in words), 4),
            round(max(w.bottom for w in words), 4),
        ],
        "text": " ".join(w.text for w in words),
    }


def _same_number(printed: str, wanted: str) -> bool:
    """40.50 on the page is the 40.5 a reader returned (and 405.00 is 405.0 or 405)."""
    if "." not in printed and "." not in wanted:
        return False  # whole numbers already compared exactly
    try:
        return Decimal(printed) == Decimal(wanted)
    except InvalidOperation:
        return False


def locate(layer: TextLayer, candidate: str | None, numeric: bool) -> dict[str, Any] | None:
    """First run of up to MAX_WINDOW consecutive words on one page that spells `candidate`."""
    if not candidate or not candidate.strip():
        return None
    # Squash word by word, exactly as the page words are, so a lone '&' or '-' between words
    # drops out on both sides ('SHARMA STEEL & FASTENERS').
    target = squash_number(candidate) if numeric else "".join(squash(t) for t in candidate.split())
    if not target or (numeric and not any(ch.isdigit() for ch in target)):
        return None
    words = layer.words
    for i in range(len(words)):
        joined = ""
        for j in range(i, min(i + MAX_WINDOW, len(words))):
            if words[j].page != words[i].page:
                break
            piece = squash_number(words[j].text) if numeric else squash(words[j].text)
            if not piece:
                if j == i:
                    break  # a match never starts on a word that contributes nothing (labels, ₹)
                continue
            joined += piece
            if joined == target or (numeric and _same_number(joined, target)):
                return _bbox(words[i : j + 1])
            if len(joined) >= len(target) and not target.startswith(joined):
                break
    return None


def ground_value(
    layer: TextLayer, value: str | None, source_text: str | None, numeric: bool = False
) -> dict[str, Any]:
    """Prefer the bare value (most specific), then the printed source text."""
    evidence = locate(layer, value, numeric) or locate(layer, source_text, numeric)
    return {
        "value": value,
        "source_text": source_text,
        "evidence": evidence,
        "grounded": evidence is not None,
    }


_LABEL_NEXT = {"no", "no.", "no:", "number", "number:", "#", "#:", "num", "num:"}


def invoice_numbers_by_page(layer: TextLayer) -> dict[int, str]:
    """The first "Invoice No: X" on each page. Two pages announcing different numbers means the
    file is a bundle of invoices, which is not split yet (doc 02 E2), so the run must hold."""
    found: dict[int, str] = {}
    words = layer.words
    for i, w in enumerate(words):
        if w.page in found or w.text.strip().lower().rstrip(":") != "invoice":
            continue
        j = i + 1
        if (
            j < len(words)
            and words[j].page == w.page
            and words[j].text.strip().lower() in _LABEL_NEXT
        ):
            j += 1
            while (
                j < len(words)
                and words[j].page == w.page
                and words[j].text.strip() in {":", "-", "#"}
            ):
                j += 1
            if (
                j < len(words)
                and words[j].page == w.page
                and any(ch.isdigit() for ch in words[j].text)
            ):
                found[w.page] = squash(words[j].text).upper()
    return found
