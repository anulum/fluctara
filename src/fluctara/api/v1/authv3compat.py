# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Auth v3 Standalone Compatibility (Batch E Phase 2)
"""Standalone-compatible /api/v3/auth/* routes (CCW auth_routes.py).

Mirrors the contract surface of CCW Standalone `auth_routes.py
auth_v3_router` — register, login, logout, refresh, /me get/update,
password change, tier-map, tier-info, upgrade guidance, and
session-usage stats.

**Authorisation (lead first):**
- The global fluctara ``AuthMiddleware`` guards every route here (this
  prefix is NOT in ``EXEMPT_PREFIXES``) and it trusts *any* access
  token signed with the shared secret. A compat token must therefore
  never carry a subject an attacker could aim at a real platform
  identity: were the JWT subject the caller-chosen username,
  ``/login`` would be an oracle minting a platform-trusted token for
  any user id (impersonation + enterprise-tier escalation). Each
  account is instead minted a **random, namespaced** token subject
  (``authv3compat:<uuid>``) decoupled from the username and disjoint
  from real platform user ids; ``request.state.user_id`` is resolved
  back to the shim account through ``_subject_index``, so a real
  platform token never matches a same-named shim record.

**Caveats (lead first):**
- This is a **shape-parity shim**, NOT a production auth system.
  Tokens issued by /login and /refresh ARE valid fluctara JWTs (via
  `fluctara.platform.auth.create_token`) so the global auth
  middleware accepts them as the sandboxed shim identity, but the
  in-memory user store, password hashing, and refresh-token rotation
  are NOT production-grade.
- Passwords are stored with `hashlib.sha256` (NOT bcrypt or argon2).
  This is intentionally weak — the standalone uses crud.create_user
  with proper hashing in production. The compat shim is for shape
  parity only.
- `/upgrade` rejects with platform checkout guidance; it never creates a payment.
- Tier and usage projections reuse canonical membership and the durable listening ledger.
  In-memory profile tier values never confer entitlement.
- `/me` updates and password changes are stored in-memory and reset
  on restart.
- All routes pass through the global fluctara auth middleware, so a
  valid bearer token is required even for routes the standalone
  exposes publicly (register, login, tier-map, tier-info). In test
  environments the test client supplies a default fluctara JWT;
  production deployments must front this with their own gateway.
- Tests verify SHAPE only (status codes, key set, token round-trip,
  401/400 paths). They do NOT verify cryptographic security.
"""

from __future__ import annotations

import hashlib
import hmac
import uuid
from datetime import UTC, datetime
from threading import RLock
from typing import Any

from fastapi import APIRouter, Body, HTTPException, Request
from pydantic import BaseModel, Field

from fluctara.api.v1.billing import _get_engine
from fluctara.api.v1.listening import listening_status
from fluctara.billing.subscriptions import BillingProviderError
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.platform.membership import FEATURE_GATES, Tier
from fluctara.platform.membership import get_tier_info as membership_tiers

router = APIRouter(prefix="/api/v3/auth", tags=["authentication-v3"])


# -----------------------------------------------------------------------------
# Tier catalogue — mirrors standalone tier-map / tier-info
# -----------------------------------------------------------------------------

# Old feature names are adapters to canonical feature IDs, not a second policy.
_FEATURE_ALIASES = {
    "basic_protocols": "tab:frequencies",
    "session_history": "tab:profile",
    "biometrics_basic": "device_integration",
    "biometrics_full": "tab:biofeedback",
    "ai_coach": "tab:ai-coach",
    "advanced_analytics": "tab:analytics",
    "white_label": "white_label_sdk",
}


def _feature_gates() -> dict[str, str]:
    return {
        alias: FEATURE_GATES[feature].name.lower() for alias, feature in _FEATURE_ALIASES.items()
    }


# -----------------------------------------------------------------------------
# In-memory state
# -----------------------------------------------------------------------------

# Prefix for the platform token subject minted per shim account. Real platform
# user ids are ``uuid.uuid4().hex`` (no separator), so a subject in this
# namespace can never equal a real user id — the containment for the
# token-minting oracle described in the module docstring.
_SUBJECT_PREFIX = "authv3compat:"

_LOCK = RLock()
_users: dict[str, dict[str, Any]] = {}
_username_index: dict[str, str] = {}
_email_index: dict[str, str] = {}
_refresh_tokens: dict[str, str] = {}
# Platform token subject -> shim username. A compat account's JWT subject is a
# random value in the ``_SUBJECT_PREFIX`` namespace (never the caller-chosen
# username), so a v3 token can never authenticate as a real platform user id.
_subject_index: dict[str, str] = {}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _hash_password(password: str) -> str:
    return hashlib.sha256(password.encode("utf-8")).hexdigest()


def _password_matches(user: dict[str, Any], candidate: str) -> bool:
    """Compare a candidate password against the stored digest in constant time.

    A plain ``!=`` on the hex digests leaks a timing signal proportional to the
    length of the matching digest prefix, which lets an attacker reconstruct
    the stored hash incrementally; ``hmac.compare_digest`` removes the
    early-exit. (The digest is unsalted sha256 by documented shim design — see
    the module caveats — so the stored hash itself must not leak.)
    """
    return hmac.compare_digest(user["password_hash"], _hash_password(candidate))


def _build_user_dict(user: dict[str, Any]) -> dict[str, Any]:
    tier: str | None
    try:
        tier = _get_engine().user_tier(user["subject"]).lower()
    except BillingProviderError:
        # Authentication must remain usable during a billing outage. Null is
        # explicitly unavailable, never an invented Free or paid entitlement.
        tier = None
    return {
        "id": user["id"],
        "username": user["username"],
        "email": user["email"],
        "display_name": user["display_name"],
        "roles": list(user["roles"]),
        "tier": tier,
        "account_scope": "legacy_compatibility",
        "membership_verified": tier is not None,
        "is_active": user["is_active"],
        "created_at": user["created_at"],
    }


def _get_secret() -> str:
    """Read the shared auth secret lazily so test fixtures can swap it."""
    return get_auth_secret()


def _issue_token_pair(user: dict[str, Any]) -> tuple[str, str]:
    """Mint an access/refresh pair for one shim account.

    The access token's subject is the account's random namespaced subject
    (``user["subject"]``), never the caller-chosen username, so the global
    middleware cannot be tricked into treating the caller as a real platform
    user. The refresh token maps back to the username server-side.
    """
    secret = _get_secret()
    access = create_token(user["subject"], secret, ttl_s=3600)
    refresh = uuid.uuid4().hex
    with _LOCK:
        _refresh_tokens[refresh] = user["id"]
    return access, refresh


def _current_user(request: Request) -> dict[str, Any]:
    """Resolve the v3 compat user from the global middleware state.

    The global fluctara AuthMiddleware has populated ``request.state.user_id``
    with the JWT subject for every non-exempt route. Only a subject this shim
    itself minted (an ``authv3compat:`` namespaced value) maps to a shim account
    via ``_subject_index``; a real platform token — or any other subject —
    resolves to nothing and is treated as "no such account" (404), never
    silently matched to a same-named record.
    """
    subject: str = request.state.user_id
    username = _subject_index.get(subject)
    user = _users.get(username) if username is not None else None
    if user is None:
        raise HTTPException(404, "User not found")
    if not user["is_active"]:
        raise HTTPException(401, "User inactive")
    return user


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=64)
    email: str = Field(..., min_length=5, max_length=255)
    password: str = Field(..., min_length=6, max_length=128)


class LoginRequest(BaseModel):
    username: str
    password: str


class ProfileUpdateRequest(BaseModel):
    display_name: str | None = None
    timezone: str | None = None
    preferences: dict[str, Any] | None = None


class PasswordChangeRequest(BaseModel):
    current_password: str
    new_password: str = Field(..., min_length=6, max_length=128)


# -----------------------------------------------------------------------------
# Routes — register / login / logout / refresh
# -----------------------------------------------------------------------------


@router.post("/register")
def register(request: RegisterRequest) -> dict[str, Any]:
    with _LOCK:
        if request.username in _username_index:
            raise HTTPException(400, "Username already exists")
        if request.email in _email_index:
            raise HTTPException(400, "Email already registered")
        # The record is keyed by username (the wire ``id``), but the platform
        # token subject is a random value in the ``authv3compat:`` namespace so
        # a v3 token can never be aimed at a real platform user id. The two are
        # bridged by ``_subject_index`` (subject -> username).
        user_id = request.username
        subject = f"{_SUBJECT_PREFIX}{uuid.uuid4().hex}"
        user = {
            "id": user_id,
            "username": request.username,
            "email": request.email,
            "display_name": request.username,
            "password_hash": _hash_password(request.password),
            "roles": ["user"],
            "tier": "free",
            "is_active": True,
            "created_at": _now_iso(),
            "timezone": None,
            "preferences": {},
            "subject": subject,
        }
        _users[user_id] = user
        _username_index[request.username] = user_id
        _email_index[request.email] = user_id
        _subject_index[subject] = user_id
    return {
        "message": "Account created successfully",
        "user": _build_user_dict(user),
    }


@router.post("/login")
def login(payload: LoginRequest) -> dict[str, Any]:
    with _LOCK:
        user_id = _username_index.get(payload.username)
        if user_id is None:
            raise HTTPException(401, "Invalid credentials")
        user = _users[user_id]
        if not _password_matches(user, payload.password):
            raise HTTPException(401, "Invalid credentials")
    access, refresh = _issue_token_pair(user)
    # The bearer token_type below is an OAuth scheme name, not a credential.
    return {
        "access_token": access,
        "refresh_token": refresh,
        "token_type": "bearer",  # nosec B105
        "expires_in": 3600,
        "user": _build_user_dict(user),
    }


@router.post("/logout")
def logout(refresh_token: str | None = Body(None, embed=True)) -> dict[str, Any]:
    with _LOCK:
        if refresh_token is not None and refresh_token in _refresh_tokens:
            del _refresh_tokens[refresh_token]
    return {"message": "Logged out successfully"}


@router.post("/refresh")
def refresh(refresh_token: str = Body(..., embed=True)) -> dict[str, Any]:
    with _LOCK:
        user_id = _refresh_tokens.get(refresh_token)
        if user_id is None:
            raise HTTPException(401, "Invalid refresh token")
        user = _users.get(user_id)
        if user is None or not user["is_active"]:
            raise HTTPException(401, "User not found or inactive")
        del _refresh_tokens[refresh_token]
    new_access, new_refresh = _issue_token_pair(user)
    # The bearer token_type below is an OAuth scheme name, not a credential.
    return {
        "access_token": new_access,
        "refresh_token": new_refresh,
        "token_type": "bearer",  # nosec B105
        "expires_in": 3600,
        "user": _build_user_dict(user),
    }


# -----------------------------------------------------------------------------
# Routes — profile / password
# -----------------------------------------------------------------------------


@router.get("/me")
def get_me(request: Request) -> dict[str, Any]:
    user = _current_user(request)
    result = _build_user_dict(user)
    result["timezone"] = user["timezone"]
    result["preferences"] = dict(user["preferences"])
    return result


@router.put("/me")
def update_me(payload: ProfileUpdateRequest, request: Request) -> dict[str, Any]:
    user = _current_user(request)
    with _LOCK:
        if payload.display_name is not None:
            user["display_name"] = payload.display_name
        if payload.timezone is not None:
            user["timezone"] = payload.timezone
        if payload.preferences is not None:
            user["preferences"] = dict(payload.preferences)
    return {
        "message": "Profile updated",
        "user": _build_user_dict(user),
    }


@router.put("/me/password")
def change_password(payload: PasswordChangeRequest, request: Request) -> dict[str, Any]:
    user = _current_user(request)
    with _LOCK:
        if not _password_matches(user, payload.current_password):
            raise HTTPException(400, "Current password is incorrect")
        user["password_hash"] = _hash_password(payload.new_password)
    return {"message": "Password changed successfully"}


# -----------------------------------------------------------------------------
# Routes — tier catalogue / upgrade / session usage
# -----------------------------------------------------------------------------


@router.get("/tier-map")
def get_tier_map() -> dict[str, Any]:
    return {
        "feature_gates": _feature_gates(),
        "tier_order": [tier.name.lower() for tier in Tier],
        "membership_scope": "personal",
    }


@router.get("/tier-info")
def get_tier_info() -> dict[str, Any]:
    gates = _feature_gates()
    return {
        "membership_scope": "personal",
        "tiers": {
            row["tier"]: {
                "name": row["tier"].title(),
                "price_chf_per_month": row["monthly"],
                "price_chf_per_year": row["yearly"],
                "currency": row["currency"],
                "max_sessions_per_week": row["limits"]["sessions_per_week"],
                "max_duration_min": row["limits"]["max_duration_min"],
                "features": [
                    alias
                    for alias, required in gates.items()
                    if Tier[row["tier"].upper()] >= Tier[required.upper()]
                ],
            }
            for row in membership_tiers()
        },
    }


@router.post("/upgrade")
def upgrade(request: Request, target_tier: str = Body(..., embed=True)) -> dict[str, Any]:
    _current_user(request)
    if target_tier not in {tier.name.lower() for tier in Tier}:
        raise HTTPException(400, f"Invalid tier: {target_tier}")
    # Never represent a placeholder as a pending payment or create a second checkout.
    raise HTTPException(
        409,
        {
            "code": "platform_checkout_required",
            "message": "Sign in with your platform account and use the membership checkout.",
            "membership_url": "/membership",
        },
    )


@router.get("/session-usage")
def get_session_usage(request: Request) -> dict[str, Any]:
    subject: str = request.state.user_id
    if subject in _subject_index:
        _current_user(request)  # Preserve inactive-account rejection and subject isolation.
    status = listening_status(request, subject)
    usage = status.usage
    return {
        "allowed": usage.remaining is None or usage.remaining > 0,
        "used": usage.used,
        "limit": "unlimited" if usage.limit is None else usage.limit,
        "tier": status.policy.tier.lower(),
        "remaining": usage.remaining,
        "resets_at": usage.resets_at,
        "usage_unit": "free_listening_starts",
        "membership_scope": "personal",
    }
