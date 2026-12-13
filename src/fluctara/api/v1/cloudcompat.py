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

The bearer token identifies the account. Cloud login authorises backup access,
sharing and rating until logout or account erasure. Only public protocols appear
in the catalogue. Without a friend directory, friends-only and private protocols
are accessible only to the owner.

All data lives in the serving process and is cleared on restart. The compatibility
erasure registry calls ``erase_user_data``. Backup encryption flags record requests
only. This module provides no encryption, durable storage or network sync.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from itertools import islice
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
    """Describe a session snapshot and the requested encryption flag."""

    session_id: str
    session_data: dict[str, Any]
    encrypt: bool = False


class ShareProtocolRequest(BaseModel):
    """Specify catalogue metadata, protocol settings and visibility."""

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
    """Stamp a cloud record with the current UTC time."""
    return datetime.now(UTC).isoformat()


def _require_login(user_id: str) -> None:
    """Require an open session while the caller holds the state lock."""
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
    """Open a session for the token subject and echo the supplied email without storing it."""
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
    """Close the current account’s session while retaining its records."""
    with _LOCK:
        _sessions.pop(user_id, None)
    return {"success": True}


@router.get("/status")
def get_cloud_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return the account ID only while its cloud session is open."""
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
    """Keep a snapshot in memory and echo the requested encryption flag."""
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
        _require_login(user_id)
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
    """List the latest snapshots for the current account in insertion order."""
    with _LOCK:
        _require_login(user_id)
        recent = (b for b in reversed(_backups) if b["owner"] == user_id)
        page = list(islice(recent, limit))
    page.reverse()
    return {"backups": page}


@router.post("/protocols/share")
def share_protocol(
    request: ShareProtocolRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Store a protocol under the current account with the requested visibility."""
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
        _require_login(user_id)
        if request.privacy not in {"public", "friends", "private"}:
            raise HTTPException(400, f"Invalid privacy value: {request.privacy}")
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
    """Page public protocols by goal without exposing the owning account."""
    page: list[dict[str, Any]] = []
    total = 0
    with _LOCK:
        for protocol in _protocols.values():
            if protocol["privacy"] != "public" or (goal is not None and protocol["goal"] != goal):
                continue
            if total >= offset and len(page) < limit:
                page.append(_public_protocol(protocol))
            total += 1
    return {"total": total, "offset": offset, "limit": limit, "protocols": page}


@router.post("/protocols/rate")
def rate_protocol(
    request: RateProtocolRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Replace the caller’s score on a public or self-owned protocol."""
    with _LOCK:
        _require_login(user_id)
        protocol = _protocols.get(request.protocol_id)
        if protocol is None or (protocol["privacy"] != "public" and protocol["owner"] != user_id):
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
        count = len(ratings)
        avg_rating = sum(r["rating"] for r in ratings) / count
    return {
        "protocol_id": request.protocol_id,
        "rating": request.rating,
        "average_rating": round(avg_rating, 2),
        "rating_count": count,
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
