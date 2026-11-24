# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cloud Sync Standalone Compatibility (Batch E Phase 2)
"""Standalone-compatible /api/v3/cloud/* routes (Phase 18 Cloud Sync).

Mirrors the contract surface of CCW Standalone
`add_phase18_20_endpoints.py phase18_router` — login/logout, session
backup catalogue, protocol sharing/browsing/rating, and community
insights aggregator.

**Authorisation.** The acting account is always the bearer-token subject. ``/login``
opens a cloud session for that account and nothing else — it takes no identity from the
request — and backups, shares and ratings are recorded against it. The module docstring
claimed for a while that login accepted any user id without validation and that sharing
enforced no ownership; neither has been true since the account-binding work, and saying so
invited the next reader to trust a hole that was not there or to leave one that was.

**Caveats (lead first):**
- Closed-form stubs only — there is NO real cloud backend, NO encrypted storage, NO
  network sync. All state lives in module-level dicts guarded by `threading.RLock` and
  resets on restart. ``encrypt`` on a backup records what the caller asked for; nothing
  here encrypts anything.
- Backups are stored in-memory only — they are NOT durable, and they are not in the
  personal-data export or the erasure pipeline.
- Protocol sharing has NO moderation and NO abuse detection. An account rates a protocol
  once: a second rating replaces its first, so nobody can move an average by repeating.
- ``/insights`` counts shared protocols and open sessions across the platform, so it is
  operator-only.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id, require_operator

router = APIRouter(prefix="/api/v3/cloud", tags=["cloud-sync"])


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


class CloudLoginRequest(BaseModel):
    """What the client sends to open a cloud session; the account comes from the token."""

    email: str | None = Field(None, max_length=320)


class BackupRequest(BaseModel):
    session_id: str
    session_data: dict[str, Any]
    encrypt: bool = False


class ShareProtocolRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    description: str = Field(..., max_length=1000)
    goal: str
    parameters: dict[str, Any]
    tags: list[str] = Field(default_factory=list)
    privacy: str = "public"


class RateProtocolRequest(BaseModel):
    """One account's rating of a shared protocol; rating again replaces it."""

    protocol_id: str = Field(min_length=1, max_length=64)
    rating: int = Field(..., ge=1, le=5)
    review: str | None = Field(None, max_length=2000)


# -----------------------------------------------------------------------------
# In-memory state
# -----------------------------------------------------------------------------

_LOCK = RLock()
# Per-account cloud sessions keyed by the bearer-token subject: an account is
# "logged in" iff its id is present, mapping to when it opened the session. A single
# process-global session would let one caller's /login evict another's and misattribute
# every backup to whoever logged in last. The email the caller sends is echoed back and
# not stored: nothing here needs it, and storing it would put an address in process
# memory that no export or erasure can reach.
_sessions: dict[str, str] = {}
_backups: list[dict[str, Any]] = []
_protocols: dict[str, dict[str, Any]] = {}
_ratings: dict[str, list[dict[str, Any]]] = {}

# Fields on a shared protocol that must not surface in the public browse view.
_PRIVATE_PROTOCOL_FIELDS = frozenset({"owner"})


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _require_login(user_id: str) -> None:
    if user_id not in _sessions:
        raise HTTPException(401, "Cloud session not authenticated. Call /login first.")


def _public_protocol(protocol: dict[str, Any]) -> dict[str, Any]:
    """A shared-protocol view with the owning account id stripped."""
    return {k: v for k, v in protocol.items() if k not in _PRIVATE_PROTOCOL_FIELDS}


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------


@router.post("/login")
def cloud_login(
    request: CloudLoginRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    opened_at = _now_iso()
    with _LOCK:
        _sessions[user_id] = opened_at
    return {
        "success": True,
        "user_id": user_id,
        "email": request.email,
        "logged_in_at": opened_at,
    }


@router.post("/logout")
def cloud_logout(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    with _LOCK:
        _sessions.pop(user_id, None)
    return {"success": True}


@router.get("/status")
def get_cloud_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    with _LOCK:
        logged_in = user_id in _sessions
    return {
        "logged_in": logged_in,
        "user_id": user_id if logged_in else None,
    }


@router.post("/backup")
def backup_session(
    request: BackupRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    _require_login(user_id)
    backup_id = str(uuid.uuid4())
    record = {
        "backup_id": backup_id,
        "session_id": request.session_id,
        "session_data": request.session_data,
        "encrypted": request.encrypt,
        "created_at": _now_iso(),
        "owner": user_id,
    }
    with _LOCK:
        _backups.append(record)
    return {
        "backup_id": backup_id,
        "session_id": request.session_id,
        "encrypted": request.encrypt,
        "created_at": record["created_at"],
    }


@router.get("/backups")
def get_backups(
    limit: int = Query(100, ge=1, le=500),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    _require_login(user_id)
    with _LOCK:
        owner_backups = [b for b in _backups if b["owner"] == user_id]
    return {"backups": owner_backups[-limit:]}


@router.post("/protocols/share")
def share_protocol(
    request: ShareProtocolRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    _require_login(user_id)
    if request.privacy not in {"public", "friends", "private"}:
        raise HTTPException(400, f"Invalid privacy value: {request.privacy}")
    protocol_id = str(uuid.uuid4())
    protocol = {
        "protocol_id": protocol_id,
        "name": request.name,
        "description": request.description,
        "goal": request.goal,
        "parameters": request.parameters,
        "tags": list(request.tags),
        "privacy": request.privacy,
        "owner": user_id,
        "shared_at": _now_iso(),
    }
    with _LOCK:
        _protocols[protocol_id] = protocol
        _ratings[protocol_id] = []
    return {
        "protocol_id": protocol_id,
        "name": request.name,
        "privacy": request.privacy,
        "shared_at": protocol["shared_at"],
    }


@router.get("/protocols/browse")
def browse_protocols(
    goal: str | None = Query(None),
    limit: int = Query(50, ge=1, le=100),
    offset: int = Query(0, ge=0),
) -> dict[str, Any]:
    with _LOCK:
        public = [_public_protocol(p) for p in _protocols.values() if p["privacy"] == "public"]
    if goal is not None:
        public = [p for p in public if p["goal"] == goal]
    total = len(public)
    page = public[offset : offset + limit]
    return {"total": total, "offset": offset, "limit": limit, "protocols": page}


@router.post("/protocols/rate")
def rate_protocol(
    request: RateProtocolRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    _require_login(user_id)
    with _LOCK:
        if request.protocol_id not in _protocols:
            raise HTTPException(404, "Protocol not found")
        rating_entry = {
            "rater": user_id,
            "rating": request.rating,
            "review": request.review,
            "rated_at": _now_iso(),
        }
        ratings = _ratings[request.protocol_id]
        # One rating per account: a second rating replaces the first, so repeating cannot
        # move the average.
        ratings[:] = [entry for entry in ratings if entry["rater"] != user_id]
        ratings.append(rating_entry)
        avg_rating = sum(r["rating"] for r in ratings) / len(ratings)
    return {
        "protocol_id": request.protocol_id,
        "rating": request.rating,
        "average_rating": round(avg_rating, 2),
        "rating_count": len(ratings),
    }


@router.get("/insights")
def get_community_insights(_operator: str = Depends(require_operator)) -> dict[str, Any]:
    """Report shared protocols, ratings and open sessions platform-wide; operators only."""
    with _LOCK:
        total_protocols = len(_protocols)
        public_count = sum(1 for p in _protocols.values() if p["privacy"] == "public")
        all_ratings = [r for rs in _ratings.values() for r in rs]
        active_users = len(_sessions)
    avg_rating = (
        round(sum(r["rating"] for r in all_ratings) / len(all_ratings), 2) if all_ratings else 0.0
    )
    return {
        "total_protocols_shared": total_protocols,
        "public_protocols": public_count,
        "total_ratings": len(all_ratings),
        "community_avg_rating": avg_rating,
        "active_users": active_users,
    }


def erase_user_data(user_id: str) -> int:
    """Erase all process-memory cloud-sync records belonging to ``user_id``.

    Clears the account's cloud session, session backups, owned shared
    protocols, and per-account ratings left on other accounts' protocols
    under :data:`_LOCK`.
    """
    removed = 0
    with _LOCK:
        if _sessions.pop(user_id, None) is not None:
            removed += 1
        kept_backups = [b for b in _backups if b.get("owner") != user_id]
        removed += len(_backups) - len(kept_backups)
        _backups[:] = kept_backups

        owned_protocols = [
            pid for pid, proto in _protocols.items() if proto.get("owner") == user_id
        ]
        for pid in owned_protocols:
            del _protocols[pid]
            _ratings.pop(pid, None)
            removed += 1

        for ratings in _ratings.values():
            kept = [entry for entry in ratings if entry.get("rater") != user_id]
            dropped = len(ratings) - len(kept)
            if dropped:
                ratings[:] = kept
                removed += dropped
    return removed
