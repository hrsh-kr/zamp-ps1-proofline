"""Sign-in: the login page's API, the session cookie, and failing closed."""

import base64
import time

import bcrypt
import pytest
from fastapi.testclient import TestClient

from app import auth
from app.config import get_settings
from app.main import create_app

PASSWORD = "correct horse battery staple"  # a test value, never a real login


@pytest.fixture
def signin(app_env, monkeypatch):
    s = get_settings()
    monkeypatch.setattr(s, "login_user", "zamp")
    monkeypatch.setattr(
        s, "login_hash", bcrypt.hashpw(PASSWORD.encode(), bcrypt.gensalt(rounds=4)).decode()
    )
    monkeypatch.setattr(s, "session_secret", "s" * 40)
    monkeypatch.setattr(s, "admin_token", "admin-test-token")
    monkeypatch.setattr(auth, "FAIL_DELAY_S", 0)
    with TestClient(create_app()) as client:
        yield client


def _login(client, user="zamp", password=PASSWORD):
    return client.post("/api/auth/login", json={"username": user, "password": password})


def test_everything_under_api_needs_sign_in(signin):
    for path in ("/api/runs", "/api/review", "/api/dashboard", "/api/policy", "/api/inbox"):
        assert signin.get(path).status_code == 401, path
    assert (
        signin.post(
            "/api/runs", files={"file": ("x.pdf", b"%PDF-1.4", "application/pdf")}
        ).status_code
        == 401
    )


def test_health_is_public_but_says_little_until_signed_in(signin):
    h = signin.get("/api/health").json()
    assert h["status"] == "ok" and h["spend"] is None and h["reader_a_model"] is None
    _login(signin)
    h = signin.get("/api/health").json()
    assert h["spend"] is not None and h["reader_a_model"]


def test_sign_in_sets_a_cookie_that_opens_the_api_and_sign_out_closes_it(signin):
    assert _login(signin, password="wrong").status_code == 401
    assert _login(signin, user="someone").status_code == 401
    res = _login(signin)
    assert res.status_code == 200 and res.json()["user"] == "zamp"
    cookie = res.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie
    assert signin.get("/api/runs").status_code == 200
    assert signin.get("/api/auth/me").json() == {"user": "zamp", "auth_required": True}
    signin.post("/api/auth/logout")
    assert signin.get("/api/runs").status_code == 401


def test_forged_expired_or_foreign_tokens_are_refused(signin):
    s = get_settings()
    good = auth.make_token(s, "zamp")
    user, expires, sig = base64.urlsafe_b64decode(good).decode().rsplit("|", 2)
    forged = base64.urlsafe_b64encode(f"{user}|{int(expires) + 9999}|{sig}".encode()).decode()
    expired = auth.make_token(s, "zamp", now=time.time() - s.session_hours * 3600 - 60)
    other = auth.make_token(s, "mallory")
    for token in (forged, expired, other, "not-a-token", ""):
        signin.cookies.set(auth.COOKIE, token)
        assert signin.get("/api/runs").status_code == 401, token
    signin.cookies.set(auth.COOKIE, good)
    assert signin.get("/api/runs").status_code == 200


def test_the_admin_token_stands_in_for_a_session(signin):
    assert signin.get("/api/runs", headers={"X-Admin-Token": "admin-test-token"}).status_code == 200
    assert signin.get("/api/runs", headers={"X-Admin-Token": "wrong"}).status_code == 401


def test_a_base64_or_caddy_style_hash_works(signin, monkeypatch):
    s = get_settings()
    caddy_style = "$2a$" + s.login_hash[4:]  # Caddy writes $2a$; bcrypt reads both
    monkeypatch.setattr(s, "login_hash", caddy_style)
    assert _login(signin).status_code == 200
    monkeypatch.setattr(s, "login_hash", base64.b64encode(caddy_style.encode()).decode())
    assert _login(signin).status_code == 200


@pytest.mark.parametrize("missing", ["login_hash", "session_secret", "login_user"])
def test_prod_without_a_complete_login_config_refuses_everything(signin, monkeypatch, missing):
    s = get_settings()
    monkeypatch.setattr(s, "env", "prod")
    monkeypatch.setattr(s, missing, "")
    assert signin.get("/api/runs").status_code == 503
    assert signin.get("/api/runs", headers={"X-Admin-Token": "admin-test-token"}).status_code == 503
    assert signin.get("/api/health").status_code == 200  # the page can still say what's wrong


def test_prod_sets_a_secure_cookie(signin, monkeypatch):
    monkeypatch.setattr(get_settings(), "env", "prod")
    res = _login(signin)
    assert res.status_code == 200 and "secure" in res.headers["set-cookie"].lower()


def test_without_a_login_configured_locally_sign_in_is_off(app_env):
    with TestClient(create_app()) as client:
        assert client.get("/api/runs").status_code == 200
        assert client.get("/api/auth/me").json() == {"user": None, "auth_required": False}


def test_a_burst_of_sign_ins_can_not_take_every_worker(signin):
    # All password-check slots busy: the next attempt is turned away at once, and the rest of the
    # API (which shares the same threadpool) still answers.
    from app.api import auth as auth_api

    slots = [auth_api._CHECKS.acquire(blocking=False) for _ in range(4)]
    try:
        assert all(slots)
        assert _login(signin).status_code == 429
        assert signin.get("/api/health").status_code == 200
    finally:
        for _ in slots:
            auth_api._CHECKS.release()
    assert _login(signin).status_code == 200
