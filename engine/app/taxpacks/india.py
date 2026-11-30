"""India GST pack: GSTIN structure and checksum, state codes, CGST/SGST vs IGST.

GSTIN = 2-digit state code + 10-char PAN + entity number + 'Z' + checksum (15 chars).
The checksum is the standard mod-36 scheme: odd positions weighted 1, even weighted 2,
each product folded as quotient + remainder of division by 36.
"""

import re

_CHARS = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
_GSTIN_RE = re.compile(r"^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$")

STATE_CODES: dict[str, str] = {
    "06": "Haryana",
    "07": "Delhi",
    "09": "Uttar Pradesh",
    "24": "Gujarat",
    "27": "Maharashtra",
    "29": "Karnataka",
    "33": "Tamil Nadu",
    "36": "Telangana",
}


def gstin_check_char(first14: str) -> str:
    total = 0
    for i, ch in enumerate(first14.upper()):
        product = _CHARS.index(ch) * (1 if i % 2 == 0 else 2)
        total += product // 36 + product % 36
    return _CHARS[(36 - total % 36) % 36]


def normalize_gstin(raw: str) -> str:
    return re.sub(r"[^0-9A-Za-z]", "", raw).upper()


def is_valid_gstin(raw: str) -> bool:
    g = normalize_gstin(raw)
    return bool(_GSTIN_RE.match(g)) and gstin_check_char(g[:14]) == g[14]


def gstin_state(raw: str) -> str | None:
    return STATE_CODES.get(normalize_gstin(raw)[:2])


def pan_from_gstin(raw: str) -> str:
    return normalize_gstin(raw)[2:12]


def is_intra_state(vendor_gstin: str, buyer_gstin: str) -> bool:
    """Same state → CGST + SGST; different states → IGST."""
    return normalize_gstin(vendor_gstin)[:2] == normalize_gstin(buyer_gstin)[:2]
