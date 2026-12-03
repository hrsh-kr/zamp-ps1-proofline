"""Matching helpers: invoice-number normalisation, name and description similarity, line
fingerprints, and optimal invoice-line ↔ PO-line assignment.

Two kinds of invoice-number normalisation, on purpose:
- `norm_invoice_number` is conservative (case, whitespace, punctuation only). It backs the
  uniqueness constraint, so different invoices must never collide.
- `fuzzy_invoice_number` is aggressive (drops alpha prefixes and leading zeros). It only feeds
  the duplicate *score*, where a near-miss should raise suspicion.
"""

import itertools
import math
import re
from collections.abc import Sequence
from decimal import Decimal
from difflib import SequenceMatcher

_PUNCT = re.compile(r"[^0-9a-z]")
_COMPANY_NOISE = re.compile(
    r"\b(pvt|private|ltd|limited|llp|inc|co|company|corp|corporation|the)\b|&|\band\b"
)

MAX_PERMUTATIONS = 50_000


def norm_invoice_number(raw: str) -> str:
    return _PUNCT.sub("", raw.casefold())


def fuzzy_invoice_number(raw: str) -> str:
    """'INV-0005521' → '5521'; 'KE/1172' → '1172'. Score input only, never a key."""
    digits = re.findall(r"\d+", raw)
    return (digits[-1].lstrip("0") or "0") if digits else norm_invoice_number(raw)


def number_similarity(a: str, b: str) -> float:
    fa, fb = fuzzy_invoice_number(a), fuzzy_invoice_number(b)
    if fa == fb:
        return 1.0
    return SequenceMatcher(None, norm_invoice_number(a), norm_invoice_number(b)).ratio()


def norm_name(raw: str) -> str:
    """'Sharma Steel and Fasteners Pvt. Ltd.' → 'sharma steel fasteners'."""
    text = re.sub(r"[.,()]", " ", raw.casefold())
    text = _COMPANY_NOISE.sub(" ", text)
    return " ".join(text.split())


def name_similarity(a: str, b: str) -> float:
    return SequenceMatcher(None, norm_name(a), norm_name(b)).ratio()


def _tokens(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.casefold()))


def desc_similarity(a: str, b: str) -> float:
    """Token Jaccard blended with sequence ratio: robust to reordering and small OCR slips."""
    ta, tb = _tokens(a), _tokens(b)
    jac = len(ta & tb) / len(ta | tb) if ta | tb else 0.0
    seq = SequenceMatcher(None, a.casefold(), b.casefold()).ratio()
    return 0.6 * jac + 0.4 * seq


def fingerprint(lines: Sequence[tuple[int | None, Decimal | None]]) -> str:
    """Order-independent signature of (qty, unit price) pairs. Descriptions are left out:
    they vary with OCR and rewording; quantities and prices don't."""
    parts = sorted(f"{q}@{p.quantize(Decimal('0.01')) if p is not None else '?'}" for q, p in lines)
    return ";".join(parts)


# Words that make a line a charge on the delivery (freight, packing...) rather than goods. Only used
# for a line that matches no PO line, and its amount is capped by policy (matching.extra_charge_max_pct).
_CHARGE_WORDS = re.compile(
    r"\b(freight|shipping|transport(?:ation)?|cartage|courier|handling|packing|packaging|"
    r"forwarding|loading|unloading|delivery|logistics)\b",
    re.IGNORECASE,
)


def is_charge_description(desc: str) -> bool:
    return bool(_CHARGE_WORDS.search(desc or ""))


def line_cost(
    inv_desc: str,
    inv_hsn: str | None,
    inv_price: Decimal | None,
    po_desc: str,
    po_hsn: str,
    po_price: Decimal,
) -> float:
    """Lower is better. Features: description similarity (main), HSN equality, price closeness."""
    cost = 1.0 - desc_similarity(inv_desc, po_desc)
    if inv_hsn and po_hsn and inv_hsn.strip() == po_hsn.strip():
        cost -= 0.15
    if inv_price is not None and po_price:
        rel = abs(inv_price - po_price) / po_price
        cost += float(min(rel, Decimal(1))) * 0.5
    return cost


def assign(cost: list[list[float]], max_cost: float = 0.75) -> list[int | None]:
    """Assign each invoice line (row) to a distinct PO line (column), minimising total cost.

    Optimal by exhaustive search when the search space is small (≤ MAX_PERMUTATIONS), greedy
    otherwise. Pairs costing more than `max_cost` are left unmatched (None).
    """
    n = len(cost)
    m = len(cost[0]) if cost else 0
    if n == 0:
        return []
    if m == 0:
        return [None] * n
    k = min(n, m)
    space = math.perm(m, k) * (math.comb(n, k) if n > m else 1)
    best: list[int | None] = [None] * n

    if space <= MAX_PERMUTATIONS:
        best_total = math.inf
        rows_sets = itertools.combinations(range(n), k) if n > m else [tuple(range(n))]
        for rows in rows_sets:
            for cols in itertools.permutations(range(m), k):
                total = sum(cost[r][c] for r, c in zip(rows, cols, strict=True))
                if total < best_total:
                    best_total = total
                    best = [None] * n
                    for r, c in zip(rows, cols, strict=True):
                        best[r] = c
    else:
        pairs = sorted((cost[r][c], r, c) for r in range(n) for c in range(m))
        used_r: set[int] = set()
        used_c: set[int] = set()
        for _, r, c in pairs:
            if r not in used_r and c not in used_c:
                best[r] = c
                used_r.add(r)
                used_c.add(c)

    return [c if c is not None and cost[r][c] <= max_cost else None for r, c in enumerate(best)]
