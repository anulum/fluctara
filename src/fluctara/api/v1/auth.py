# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Auth
"""Authentication REST endpoints."""

from __future__ import annotations

import os
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from fluctara.platform.auth import create_token, verify_token
from fluctara.platform.store import UserStore

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

_store: UserStore | None = None


def _lazy_store() -> UserStore:
    global _store
    if _store is None:
        from pathlib import Path

        base_db = os.environ.get("FLUCTARA_DB_PATH", ":memory:")
        # UserStore has its own schema — keep it separate from ORM DB
        db_path = ":memory:" if base_db == ":memory:" else str(Path(base_db).parent / "auth.db")
        _store = UserStore(db_path=db_path)
    return _store


_ephemeral_secret: str | None = None


def _secret() -> str:
    global _ephemeral_secret
    secret = os.environ.get("FLUCTARA_AUTH_SECRET")
    if not secret:
        import warnings

        warnings.warn(
            "FLUCTARA_AUTH_SECRET not set — using ephemeral secret. "
            "Set this variable in production.",
            stacklevel=2,
        )
        # Generate a per-process ephemeral secret so tokens at least
        # work within a single server lifetime.
        import secrets

        if _ephemeral_secret is None:
            _ephemeral_secret = secrets.token_hex(32)
        return _ephemeral_secret
    return secret


class RegisterRequest(BaseModel):
    email: str = Field(..., min_length=3)
    password: str = Field(..., min_length=8)
    display_name: str = Field(..., min_length=1)


class LoginRequest(BaseModel):
    email: str
    password: str


class PreferencesRequest(BaseModel):
    preferences: dict[str, Any]


@router.post("/register", status_code=201)
def register(req: RegisterRequest) -> Any:
    store = _lazy_store()
    try:
        user = store.create_user(req.email, req.display_name, req.password)
    except ValueError:
        raise HTTPException(409, "Email already registered") from None
    token = create_token(user.id, _secret())
    return {
        "token": token,
        "user": {
            "id": user.id,
            "email": user.email,
            "display_name": user.display_name,
            "created_at": user.created_at,
            "preferences": user.preferences,
        },
    }


@router.post("/login")
def login(req: LoginRequest) -> Any:
    store = _lazy_store()
    user = store.verify_password(req.email, req.password)
    if user is None:
        raise HTTPException(401, "Invalid credentials") from None
    token = create_token(user.id, _secret())
    return {
        "token": token,
        "user": {
            "id": user.id,
            "email": user.email,
            "display_name": user.display_name,
            "created_at": user.created_at,
            "preferences": user.preferences,
        },
    }


def _extract_user_id(request: Request) -> str:
    uid: str | None = getattr(request.state, "user_id", None)
    if uid is not None:
        return uid
    auth = request.headers.get("Authorization", "")
    if not auth.startswith("Bearer "):
        raise HTTPException(401, "Not authenticated") from None
    result = verify_token(auth[7:], _secret())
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
    return {
        "id": user.id,
        "email": user.email,
        "display_name": user.display_name,
        "created_at": user.created_at,
        "preferences": user.preferences,
    }


@router.patch("/preferences")
def update_preferences(req: PreferencesRequest, request: Request) -> Any:
    user_id = _extract_user_id(request)
    store = _lazy_store()
    user = store.update_preferences(user_id, req.preferences)
    if user is None:
        raise HTTPException(404, "User not found") from None
    return {"preferences": user.preferences}
