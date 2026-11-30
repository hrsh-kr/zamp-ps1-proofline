"""The email envelope as a risk signal (doc 02 §B1).

An invoice that arrived by email carries a second, independent claim about who sent it. The
sender is attacker-controlled, so it is used only to RAISE risk: it can add a hold, never remove
one, resolve a vendor or help an approval. The vendor always comes from the document itself.

The mailbox is mimicked (a CSV standing in for an enterprise mail client that captures sender,
time, subject and body); SPF/DKIM results would come from a real mail provider, so they are
reported as not checked.
"""

import re
import unicodedata
from difflib import SequenceMatcher
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.master import Vendor, VendorSender
from app.seed import _load as load_master

# Characters commonly swapped to imitate a domain (digit-for-letter, letter pairs).
_CONFUSABLE = [("rn", "m"), ("vv", "w"), ("0", "o"), ("1", "l"), ("3", "e"), ("5", "s")]


def domain_of(address: str) -> str:
    return address.rsplit("@", 1)[-1].strip().lower().rstrip(".")


def _fold(domain: str) -> str:
    """A domain reduced to what a reader sees: no accents/homoglyph marks, no separators."""
    d = unicodedata.normalize("NFKD", domain.lower())
    d = "".join(ch for ch in d if not unicodedata.combining(ch))
    for a, b in _CONFUSABLE:
        d = d.replace(a, b)
    return re.sub(r"[^a-z0-9]", "", d)


def _distance(a: str, b: str) -> int:
    """Levenshtein distance (domains are short)."""
    prev = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        cur = [i]
        for j, cb in enumerate(b, 1):
            cur.append(min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (ca != cb)))
        prev = cur
    return prev[-1]


def lookalike_of(domain: str, known: list[str]) -> str | None:
    """The known domain this one imitates, if any (it is not itself known)."""
    for k in known:
        if domain == k:
            return None
    for k in known:
        if _fold(domain) == _fold(k) or _distance(domain, k) <= 2:
            return k
    return None


def check(
    session: Session, envelope: dict[str, Any], vendor_id: str | None
) -> tuple[dict[str, Any], list[str]]:
    """Compare the email sender with the vendor the document resolved to. Findings only add risk."""
    address = (envelope.get("from_email") or "").strip().lower()
    domain = domain_of(address) if "@" in address else ""
    out: dict[str, Any] = {
        "from_email": address,
        "domain": domain,
        "auth": "SPF/DKIM not checked (simulated mailbox, no mail provider)",
        "notes": [],
    }
    company = [d.lower() for d in load_master()["company"].get("email_domains", [])]
    if domain and domain in company:
        out.update(
            status="internal_forward",
            detail=f"forwarded internally by {address}; the original sender isn't verified.",
        )
        out["notes"].append("Forwarded by our own staff: every document check still applies.")
        return out, []
    if not vendor_id:
        out.update(
            status="vendor_unknown",
            detail="The vendor isn't known, so the sender can't be checked.",
        )
        return out, []
    vendor = session.get(Vendor, vendor_id)
    rows = list(session.scalars(select(VendorSender).where(VendorSender.vendor_id == vendor_id)))
    domains = [r.value for r in rows if r.kind == "domain"]
    addresses = [r.value for r in rows if r.kind == "address"]
    name = vendor.name if vendor else vendor_id
    out["vendor_domains"] = domains

    if domain and domain in domains:
        if address in addresses:
            out.update(
                status="known_sender",
                detail=f"{address} is a known sender for {name} (not verified: no SPF/DKIM).",
            )
        else:
            out.update(
                status="known_domain",
                detail=f"{address} is a new address at {name}'s domain {domain}.",
            )
            out["notes"].append(
                "New sender at a known domain; organisations often have several senders."
            )
        display = (envelope.get("from_name") or "").strip()
        if (
            display
            and SequenceMatcher(None, display.lower(), name.lower()).ratio() < 0.3
            and not any(w in display.lower() for w in name.lower().split()[:1])
        ):
            out["notes"].append(
                f"Display name “{display}” doesn't look like {name} (a note, not a hold)."
            )
        return out, []

    imitated = lookalike_of(domain, domains) if domain else None
    if imitated:
        out.update(
            status="lookalike",
            imitates=imitated,
            detail=(
                f"the email came from {domain}, which imitates {name}'s domain {imitated}. "
                "Lookalike domains are how invoice fraud starts."
            ),
        )
        return out, ["SENDER_LOOKALIKE"]

    other = session.scalar(
        select(Vendor.name)
        .join(VendorSender, VendorSender.vendor_id == Vendor.id)
        .where(VendorSender.kind == "domain", VendorSender.value == domain, Vendor.id != vendor_id)
    )
    why = (
        f"it belongs to {other}, not {name}"
        if other
        else f"it isn't one of {name}'s known domains ({', '.join(domains) or 'none on file'})"
    )
    out.update(
        status="not_on_file", detail=f"the email came from {address or 'an unknown sender'}; {why}."
    )
    return out, ["SENDER_NOT_ON_FILE"]
