"""Sign-in for the shared demo login: a password check and a signed session cookie.

The login is one user name and a bcrypt hash (PROOFLINE_LOGIN_USER, PROOFLINE_LOGIN_HASH; the hash
may be base64-encoded so it survives env files). A successful sign-in sets an HttpOnly cookie that
carries the user name and an expiry, signed with HMAC-SHA256 (PROOFLINE_SESSION_SECRET). Every
/api route except the few in PUBLIC needs that cookie, or the admin token (scripts and evals).

Fail closed: in prod, a missing hash or secret means nothing under /api answers, rather than the
site opening up. With no hash outside prod (local, tests), sign-in is off.
"""

import base64
import binascii
import hashlib
import hmac
import time

import bcrypt

from app.config import Settings

COOKIE = "proofline_session"
PUBLIC = {"/api/health", "/api/auth/login", "/api/auth/logout", "/api/auth/me"}

# A failed sign-in waits this long before answering. With bcrypt's own cost that keeps online
# guessing slow, without a lockout: behind CloudFront every viewer can share one address, so
# locking an address out could lock out everyone.
FAIL_DELAY_S = 1.0


def _hash_bytes(raw: str) -> bytes | None:
    raw = raw.strip()
    if raw.startswith("$2"):
        return raw.encode()
    try:
        decoded = base64.b64decode(raw, validate=True)
    except (binascii.Error, ValueError):
        return None
    return decoded if decoded.startswith(b"$2") else None


def enabled(s: Settings) -> bool:
    return bool(s.login_hash)


def misconfigured(s: Settings) -> bool:
    """Prod must have a login: a hash that parses and a session secret."""
    if s.env != "prod":
        return False
    return not (s.login_user and _hash_bytes(s.login_hash) and len(s.session_secret) >= 32)


def check_password(s: Settings, user: str, password: str) -> bool:
    stored = _hash_bytes(s.login_hash)
    if stored is None:
        return False
    user_ok = hmac.compare_digest(user.strip().encode(), s.login_user.encode())
    try:
        pw_ok = bcrypt.checkpw(password.encode(), stored)
    except ValueError:
        return False
    return user_ok and pw_ok


def _sign(secret: str, payload: str) -> str:
    return hmac.new(secret.encode(), payload.encode(), hashlib.sha256).hexdigest()


def make_token(s: Settings, user: str, now: float | None = None) -> str:
    expires = int((now or time.time()) + s.session_hours * 3600)
    payload = f"{user}|{expires}"
    raw = f"{payload}|{_sign(s.session_secret, payload)}"
    return base64.urlsafe_b64encode(raw.encode()).decode()


def read_token(s: Settings, token: str | None, now: float | None = None) -> str | None:
    """The signed-in user, or None when the cookie is missing, forged or expired."""
    if not token or not s.session_secret:
        return None
    try:
        user, expires, sig = base64.urlsafe_b64decode(token.encode()).decode().rsplit("|", 2)
    except (binascii.Error, ValueError, UnicodeDecodeError):
        return None
    if not hmac.compare_digest(sig, _sign(s.session_secret, f"{user}|{expires}")):
        return None
    if not expires.isdigit() or int(expires) < (now or time.time()):
        return None
    return user if hmac.compare_digest(user, s.login_user) else None
