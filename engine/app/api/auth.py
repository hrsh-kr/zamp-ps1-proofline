"""Sign in and out of the shared demo login (see app/auth.py)."""

import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from app import auth
from app.config import get_settings

router = APIRouter(tags=["auth"])


class Login(BaseModel):
    username: str = Field(min_length=1, max_length=80)
    password: str = Field(min_length=1, max_length=200)


@router.post("/auth/login")
def login(body: Login, response: Response) -> dict[str, Any]:
    s = get_settings()
    if not auth.enabled(s):
        return {"user": None, "auth_required": False}
    if auth.misconfigured(s):
        raise HTTPException(503, "Sign-in isn't configured on this server.")
    if not auth.check_password(s, body.username, body.password):
        time.sleep(auth.FAIL_DELAY_S)  # sync route: runs in the threadpool, not the event loop
        raise HTTPException(401, "That user name and password don't match.")
    response.set_cookie(
        auth.COOKIE,
        auth.make_token(s, s.login_user),
        max_age=s.session_hours * 3600,
        httponly=True,
        secure=s.env == "prod",
        samesite="lax",
        path="/",
    )
    return {"user": s.login_user, "auth_required": True}


@router.post("/auth/logout")
def logout(response: Response) -> dict[str, bool]:
    response.delete_cookie(auth.COOKIE, path="/")
    return {"ok": True}


@router.get("/auth/me")
def me(request: Request) -> dict[str, Any]:
    s = get_settings()
    if not auth.enabled(s):
        return {"user": None, "auth_required": False}
    return {"user": auth.read_token(s, request.cookies.get(auth.COOKIE)), "auth_required": True}
