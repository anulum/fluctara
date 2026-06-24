# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Auth
"""Authentication REST endpoints.

Browser clients use the SOTA cookie flow: a short-lived access token and a
rotating refresh token are set as httpOnly+Secure+SameSite cookies (invisible to
JS, so XSS cannot steal them), with a readable CSRF cookie echoed back in a header
for state-changing requests. Non-browser API clients may still send the access
token in an ``Authorization: Bearer`` header; the access token is also returned in
the response body for them.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, Field

from fluctara.platform.auth import (
    ACCESS_COOKIE,
    ACCESS_TTL_S,
    CSRF_COOKIE,
    REFRESH_COOKIE,
    REFRESH_TTL_S,
    create_token,
    get_auth_secret,
    new_csrf_token,
    new_refresh_token,
    verify_token,
)
from fluctara.platform.login_guard import LoginGuard
from fluctara.platform.refresh_store import RefreshTokenStore
from fluctara.platform.store import UserStore
from fluctara.platform.user_store_provider import (
    get_login_guard,
    get_refresh_store,
    get_user_store,
)

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

# The refresh cookie is scoped to the auth routes so it is never sent to (and so
# never leaks to) any other endpoint.
_REFRESH_PATH = "/api/v1/auth"


def _lazy_store() -> UserStore:
    return get_user_store()


def _refresh_store() -> RefreshTokenStore:
    return get_refresh_store()


def _guard() -> LoginGuard:
    return get_login_guard()


def _secret() -> str:
    return get_auth_secret()


class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=3)
    password: str = Field(..., min_length=8)
    display_name: str = Field(..., min_length=1)


class LoginRequest(BaseModel):
    email: str
    password: str


class PreferencesRequest(BaseModel):
    preferences: dict[str, Any]


def _user_dict(user: Any) -> dict[str, Any]:
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "created_at": user.created_at,
        "preferences": user.preferences,
    }


def _set_session_cookies(response: Response, access: str, refresh: str, csrf: str) -> None:
    response.set_cookie(
        ACCESS_COOKIE,
        access,
        max_age=ACCESS_TTL_S,
        httponly=True,
        secure=True,
        samesite="strict",
        path="/",
    )
    response.set_cookie(
        REFRESH_COOKIE,
        refresh,
        max_age=REFRESH_TTL_S,
        httponly=True,
        secure=True,
        samesite="strict",
        path=_REFRESH_PATH,
    )
    # Readable by JS so the SPA can echo it in the X-CSRF-Token header.
    response.set_cookie(
        CSRF_COOKIE,
        csrf,
        max_age=REFRESH_TTL_S,
        httponly=False,
        secure=True,
        samesite="strict",
        path="/",
    )


def _clear_session_cookies(response: Response) -> None:
    response.delete_cookie(ACCESS_COOKIE, path="/")
    response.delete_cookie(REFRESH_COOKIE, path=_REFRESH_PATH)
    response.delete_cookie(CSRF_COOKIE, path="/")


def _issue_session(response: Response, user_id: str) -> dict[str, Any]:
    """Mint an access + rotating refresh token for a user, set the cookies, and
    return the body (access token + csrf) for non-cookie clients."""
    access = create_token(user_id, _secret(), ttl_s=ACCESS_TTL_S, token_type="access")
    refresh = new_refresh_token()
    csrf = new_csrf_token()
    _refresh_store().issue(user_id, refresh)
    _set_session_cookies(response, access, refresh, csrf)
    return {"token": access, "csrf": csrf}


@router.post("/register", status_code=201)
def register(req: RegisterRequest, response: Response) -> Any:
    store = _lazy_store()
    try:
        user = store.create_user(req.email, req.display_name, req.password)
    except ValueError:
        raise HTTPException(409, "Email already registered") from None
    return {**_issue_session(response, user.id), "user": _user_dict(user)}


@router.post("/login")
def login(req: LoginRequest, response: Response) -> Any:
    guard = _guard()
    retry = guard.retry_after(req.email)
    if retry > 0:
        raise HTTPException(
            429,
            "Too many failed attempts; the account is temporarily locked.",
            headers={"Retry-After": str(retry)},
        ) from None
    store = _lazy_store()
    user = store.verify_password(req.email, req.password)
    if user is None:
        locked_for = guard.record_failure(req.email)
        if locked_for:
            raise HTTPException(
                429,
                "Too many failed attempts; the account is temporarily locked.",
                headers={"Retry-After": str(locked_for)},
            ) from None
        raise HTTPException(401, "Invalid credentials") from None
    guard.record_success(req.email)
    return {**_issue_session(response, user.id), "user": _user_dict(user)}


@router.post("/refresh")
def refresh(request: Request, response: Response) -> Any:
    """Rotate the refresh cookie and issue a fresh access token. Reuse of an
    already-rotated token revokes the whole family (theft response → 401)."""
    raw = request.cookies.get(REFRESH_COOKIE)
    if not raw:
        raise HTTPException(401, "No refresh token") from None
    rotated = new_refresh_token()
    user_id = _refresh_store().rotate(raw, rotated)
    if user_id is None:
        _clear_session_cookies(response)
        raise HTTPException(401, "Invalid or reused refresh token") from None
    access = create_token(user_id, _secret(), ttl_s=ACCESS_TTL_S, token_type="access")
    csrf = new_csrf_token()
    _set_session_cookies(response, access, rotated, csrf)
    return {"token": access, "csrf": csrf}


@router.post("/logout")
def logout(request: Request, response: Response) -> Any:
    """Revoke this session's refresh token and clear the cookies."""
    raw = request.cookies.get(REFRESH_COOKIE)
    if raw:
        _refresh_store().revoke(raw)
    _clear_session_cookies(response)
    return {"status": "logged_out"}


@router.post("/logout-all")
def logout_all(request: Request, response: Response) -> Any:
    """Revoke every refresh token for the caller (log out all devices)."""
    user_id = _extract_user_id(request)
    _refresh_store().revoke_user(user_id)
    _clear_session_cookies(response)
    return {"status": "logged_out_all"}


def _extract_user_id(request: Request) -> str:
    uid: str | None = getattr(request.state, "user_id", None)
    if uid is not None:
        return uid
    # Fallbacks for direct calls (no middleware): cookie, then Bearer header.
    cookie_tok = request.cookies.get(ACCESS_COOKIE)
    auth = request.headers.get("Authorization", "")
    token = cookie_tok or (auth[7:] if auth.startswith("Bearer ") else "")
    if not token:
        raise HTTPException(401, "Not authenticated") from None
    result = verify_token(token, _secret())
    if result is None:
        raise HTTPException(401, "Invalid or expired token") from None
    uid_val: str = result["user_id"]
    return uid_val


@router.get("/me")
def get_me(request: Request) -> Any:
    user_id = _extract_user_id(request)
    store = _lazy_store()
    user = store.get_user(user_id)
    if user is None:
        raise HTTPException(404, "User not found") from None
    return _user_dict(user)


@router.patch("/preferences")
def update_preferences(req: PreferencesRequest, request: Request) -> Any:
    user_id = _extract_user_id(request)
    store = _lazy_store()
    user = store.update_preferences(user_id, req.preferences)
    if user is None:
        raise HTTPException(404, "User not found") from None
    return {"preferences": user.preferences}
