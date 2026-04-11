# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Developer Portal Standalone Compatibility (Batch E Phase 2)
"""Standalone-compatible /api/v3/developer/* routes (Tier 3 portal).

Mirrors the contract surface of CCW Standalone `add_tier3_endpoints.py`
developer portal section — API catalogue, key creation/list/revoke/
usage, and tier limits.

**Caveats (lead first):**
- Closed-form stubs only — there is NO real key authentication, NO
  real rate-limiting enforcement, NO real catalogue introspection.
- "Created" keys are random hex strings stored in-memory; they are
  NOT cryptographically derived from any seed and are NOT validated
  by any middleware. Production deployments must NOT trust these
  keys for authentication.
- The catalogue is a static placeholder list of three example
  endpoints — it does NOT introspect the real fluctara router tree.
- Tests verify SHAPE only (key set, types, status codes, tier
  enforcement, 404 paths).
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime
from threading import RLock
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v3/developer", tags=["developer-portal"])


# -----------------------------------------------------------------------------
# Tier catalogue — mirrors standalone TIER_LIMITS
# -----------------------------------------------------------------------------

_TIER_LIMITS: dict[str, dict[str, Any]] = {
    "free": {
        "requests_per_hour": 100,
        "websocket_streams": 1,
        "scopes": ["sessions:read"],
    },
    "starter": {
        "requests_per_hour": 1_000,
        "websocket_streams": 5,
        "scopes": ["sessions:read", "sessions:write"],
    },
    "pro": {
        "requests_per_hour": 10_000,
        "websocket_streams": 20,
        "scopes": [
            "sessions:read",
            "sessions:write",
            "biometrics:read",
            "analytics:read",
        ],
    },
    "enterprise": {
        "requests_per_hour": 100_000,
        "websocket_streams": 100,
        "scopes": ["*"],
    },
}


# -----------------------------------------------------------------------------
# Static API catalogue — placeholder list (NOT real router introspection)
# -----------------------------------------------------------------------------

_CATALOGUE: list[dict[str, Any]] = [
    {
        "method": "GET",
        "path": "/api/v3/sessions",
        "category": "Sessions",
        "summary": "List user sessions",
        "tier_required": "free",
    },
    {
        "method": "POST",
        "path": "/api/v3/sessions",
        "category": "Sessions",
        "summary": "Create a new session",
        "tier_required": "starter",
    },
    {
        "method": "GET",
        "path": "/api/v3/biometrics",
        "category": "Biometrics",
        "summary": "Read biometric stream",
        "tier_required": "pro",
    },
]


# -----------------------------------------------------------------------------
# In-memory key store
# -----------------------------------------------------------------------------

_LOCK = RLock()
_keys: dict[str, dict[str, Any]] = {}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


class CreateKeyRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    tier: str = "free"


class RevokeKeyRequest(BaseModel):
    key_id: str


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------


@router.get("/catalogue")
def dev_catalogue() -> dict[str, Any]:
    categories = sorted({e["category"] for e in _CATALOGUE})
    return {
        "total_endpoints": len(_CATALOGUE),
        "categories": categories,
        "endpoints": list(_CATALOGUE),
    }


@router.post("/keys")
def dev_create_key(request: CreateKeyRequest) -> dict[str, Any]:
    if request.tier not in _TIER_LIMITS:
        raise HTTPException(
            400,
            f"Invalid tier: {request.tier}. Valid: {sorted(_TIER_LIMITS.keys())}",
        )
    raw_key = f"sk_{secrets.token_hex(16)}"
    key_id = f"key_{secrets.token_hex(8)}"
    record = {
        "key_id": key_id,
        "name": request.name,
        "tier": request.tier,
        "scopes": _TIER_LIMITS[request.tier]["scopes"],
        "rate_limit": _TIER_LIMITS[request.tier]["requests_per_hour"],
        "created_at": _now_iso(),
        "revoked": False,
        "key_prefix": raw_key[:8],
        "request_count": 0,
    }
    with _LOCK:
        _keys[key_id] = record
    return {
        "key": raw_key,
        "key_id": key_id,
        "name": request.name,
        "tier": request.tier,
        "scopes": record["scopes"],
        "rate_limit": record["rate_limit"],
        "warning": "Save this key now — it will not be shown again.",
    }


@router.get("/keys")
def dev_list_keys() -> dict[str, Any]:
    with _LOCK:
        keys = [
            {
                "key_id": k["key_id"],
                "name": k["name"],
                "tier": k["tier"],
                "key_prefix": k["key_prefix"],
                "created_at": k["created_at"],
                "revoked": k["revoked"],
            }
            for k in _keys.values()
        ]
    return {"keys": keys}


@router.post("/keys/revoke")
def dev_revoke_key(request: RevokeKeyRequest) -> dict[str, Any]:
    with _LOCK:
        if request.key_id not in _keys:
            raise HTTPException(404, "Key not found")
        _keys[request.key_id]["revoked"] = True
    return {"status": "revoked", "key_id": request.key_id}


@router.get("/keys/{key_id}/usage")
def dev_key_usage(key_id: str) -> dict[str, Any]:
    with _LOCK:
        key = _keys.get(key_id)
    if key is None:
        raise HTTPException(404, "Key not found")
    return {
        "key_id": key_id,
        "name": key["name"],
        "tier": key["tier"],
        "request_count": key["request_count"],
        "rate_limit": key["rate_limit"],
        "revoked": key["revoked"],
    }


@router.get("/tiers")
def dev_tiers() -> dict[str, Any]:
    return {"tiers": dict(_TIER_LIMITS)}
