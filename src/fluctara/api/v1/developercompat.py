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

**Authorisation (lead first):**
- The key store is per-caller: every key records the ``owner`` (the
  authenticated ``request.state.user_id`` — this surface is behind the
  global ``AuthMiddleware``, not in ``EXEMPT_PREFIXES``). List returns
  only the caller's keys; revoke and usage resolve a key only when the
  caller owns it (a foreign or unknown ``key_id`` is a 404, so key
  existence is never disclosed across tenants). The ``owner`` field is
  stored inline on the record and never serialised into any response,
  so the wire shape is unchanged.

**Caveats:**
- Closed-form stubs only — there is NO real key authentication, NO
  real rate-limiting enforcement, NO real catalogue introspection.
- "Created" keys are random hex strings stored in-memory; they are
  NOT cryptographically derived from any seed and are NOT validated
  by any middleware. Production deployments must NOT trust these
  keys for authentication.
- The catalogue introspects the registry's router tree (through
  nested includes), but it lists shape metadata only.
- Tests verify SHAPE only (key set, types, status codes, tier
  enforcement, 404 paths).
"""

from __future__ import annotations

import secrets
from collections.abc import Iterator
from datetime import UTC, datetime
from threading import RLock
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.routing import APIRoute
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


_CATALOGUE_LOCK = RLock()
_catalogue_cache: list[dict[str, Any]] | None = None


# -----------------------------------------------------------------------------
# In-memory key store
# -----------------------------------------------------------------------------

_LOCK = RLock()
_keys: dict[str, dict[str, Any]] = {}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _humanise(value: str) -> str:
    return " ".join(part.capitalize() for part in value.replace("-", " ").replace("_", " ").split())


def _guess_category(path: str, tags: list[str]) -> str:
    if tags:
        return _humanise(tags[0])
    parts = [part for part in path.split("/") if part]
    if len(parts) >= 3 and parts[0] == "api":
        return _humanise(parts[2])
    if parts:
        return _humanise(parts[0])
    return "General"


def _guess_tier(path: str, tags: list[str]) -> str:
    haystack = f"{path} {' '.join(tags)}".lower()
    if any(token in haystack for token in ("enterprise", "tenant", "developer", "partners")):
        return "enterprise"
    if any(
        token in haystack
        for token in (
            "analytics",
            "biometrics",
            "closedloop",
            "community",
            "marketplace",
            "monitor",
            "notifications",
            "research",
            "sdk",
        )
    ):
        return "pro"
    if any(
        token in haystack
        for token in (
            "billing",
            "devices",
            "discovery",
            "lazarus",
            "player",
            "protocol",
            "session",
            "voice",
        )
    ):
        return "starter"
    return "free"


def _describe_route(route: APIRoute, method: str) -> dict[str, Any]:
    path = getattr(route, "path_format", route.path)
    tags = list(getattr(route, "tags", []) or [])
    summary = route.summary or _humanise(route.name or f"{method} {path}")
    description = route.description or ""
    return {
        "method": method,
        "path": path,
        "category": _guess_category(path, tags),
        "summary": summary,
        "description": description,
        "tier_required": _guess_tier(path, tags),
    }


def _leaf_routes(container: Any) -> Iterator[APIRoute]:
    """Yield every APIRoute reachable from a router, through nested includes.

    FastAPI 0.139 stopped flattening ``include_router`` — an including
    router's ``.routes`` may now hold wrapper entries (not ``APIRoute``)
    whose real routes sit behind ``.routes`` or ``.original_router.routes``
    (e.g. the wearables-compat provider sub-routers). Walk duck-typed so the
    catalogue stays complete on both the flattened and the wrapped layout.
    """
    for route in getattr(container, "routes", []) or []:
        if isinstance(route, APIRoute):
            yield route
            continue
        for owner in (route, getattr(route, "original_router", None)):
            if owner is not None and getattr(owner, "routes", None):
                yield from _leaf_routes(owner)
                break


def _build_catalogue() -> list[dict[str, Any]]:
    from fluctara.api.v1.registry import ROUTERS

    entries: dict[tuple[str, str], dict[str, Any]] = {}

    for lazy_router in ROUTERS:
        router = lazy_router.load()
        for route in _leaf_routes(router):
            methods = sorted((route.methods or set()) - {"HEAD", "OPTIONS"})
            for method in methods:
                entry = _describe_route(route, method)
                key = (entry["method"], entry["path"])
                entries.setdefault(key, entry)

    return sorted(
        entries.values(),
        key=lambda item: (item["category"], item["path"], item["method"]),
    )


def _catalogue() -> list[dict[str, Any]]:
    global _catalogue_cache
    with _CATALOGUE_LOCK:
        if _catalogue_cache is None:
            _catalogue_cache = _build_catalogue()
        return list(_catalogue_cache)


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
    catalogue = _catalogue()
    categories = sorted({e["category"] for e in catalogue})
    return {
        "total_endpoints": len(catalogue),
        "categories": categories,
        "endpoints": catalogue,
    }


@router.post("/keys")
def dev_create_key(request: CreateKeyRequest, http_request: Request) -> dict[str, Any]:
    if request.tier not in _TIER_LIMITS:
        raise HTTPException(
            400,
            f"Invalid tier: {request.tier}. Valid: {sorted(_TIER_LIMITS.keys())}",
        )
    owner: str = http_request.state.user_id
    raw_key = f"sk_{secrets.token_hex(16)}"
    key_id = f"key_{secrets.token_hex(8)}"
    record = {
        "key_id": key_id,
        "owner": owner,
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
def dev_list_keys(http_request: Request) -> dict[str, Any]:
    owner: str = http_request.state.user_id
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
            if k["owner"] == owner
        ]
    return {"keys": keys}


@router.post("/keys/revoke")
def dev_revoke_key(request: RevokeKeyRequest, http_request: Request) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    with _LOCK:
        record = _keys.get(request.key_id)
        if record is None or record["owner"] != owner:
            raise HTTPException(404, "Key not found")
        record["revoked"] = True
    return {"status": "revoked", "key_id": request.key_id}


@router.get("/keys/{key_id}/usage")
def dev_key_usage(key_id: str, http_request: Request) -> dict[str, Any]:
    owner: str = http_request.state.user_id
    with _LOCK:
        key = _keys.get(key_id)
    if key is None or key["owner"] != owner:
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
