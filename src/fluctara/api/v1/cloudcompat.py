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

**Caveats (lead first):**
- Closed-form stubs only — there is NO real cloud backend, NO encrypted
  storage, NO network sync. All state lives in module-level dicts
  guarded by `threading.RLock` and resets on restart.
- "Login" accepts any non-empty user_id and stores it in memory; there
  is NO password or token validation.
- Backups are stored in-memory only — they are NOT durable.
- Protocol sharing has NO moderation, NO abuse detection, NO ownership
  enforcement. Anyone can rate any protocol and the rating is naively
  averaged.
- Tests verify SHAPE only (key set, types, status codes, pagination
  bounds). They do NOT verify cloud durability or encryption.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v3/cloud", tags=["cloud-sync"])


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


class CloudLoginRequest(BaseModel):
    email: str | None = None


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
    protocol_id: str
    rating: int = Field(..., ge=1, le=5)
    review: str | None = None


# -----------------------------------------------------------------------------
# In-memory state
# -----------------------------------------------------------------------------

_LOCK = RLock()
_session: dict[str, Any] = {"logged_in": False, "user_id": None, "email": None}
_backups: list[dict[str, Any]] = []
_protocols: dict[str, dict[str, Any]] = {}
_ratings: dict[str, list[dict[str, Any]]] = {}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _require_login() -> None:
    if not _session["logged_in"]:
        raise HTTPException(401, "Cloud session not authenticated. Call /login first.")


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------


@router.post("/login")
def cloud_login(
    request: CloudLoginRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        _session["logged_in"] = True
        _session["user_id"] = user_id
        _session["email"] = request.email
    return {
        "success": True,
        "user_id": user_id,
        "email": request.email,
        "logged_in_at": _now_iso(),
    }


@router.post("/logout")
def cloud_logout() -> dict[str, Any]:
    with _LOCK:
        _session["logged_in"] = False
        _session["user_id"] = None
        _session["email"] = None
    return {"success": True}


@router.get("/status")
def get_cloud_status() -> dict[str, Any]:
    with _LOCK:
        return {
            "logged_in": _session["logged_in"],
            "user_id": _session["user_id"],
        }


@router.post("/backup")
def backup_session(request: BackupRequest) -> dict[str, Any]:
    _require_login()
    backup_id = str(uuid.uuid4())
    record = {
        "backup_id": backup_id,
        "session_id": request.session_id,
        "session_data": request.session_data,
        "encrypted": request.encrypt,
        "created_at": _now_iso(),
        "owner": _session["user_id"],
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
def get_backups(limit: int = Query(100, ge=1, le=500)) -> dict[str, Any]:
    _require_login()
    with _LOCK:
        owner_backups = [b for b in _backups if b["owner"] == _session["user_id"]]
    return {"backups": owner_backups[-limit:]}


@router.post("/protocols/share")
def share_protocol(request: ShareProtocolRequest) -> dict[str, Any]:
    _require_login()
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
        "owner": _session["user_id"],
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
        public = [p for p in _protocols.values() if p["privacy"] == "public"]
    if goal is not None:
        public = [p for p in public if p["goal"] == goal]
    total = len(public)
    page = public[offset : offset + limit]
    return {"total": total, "offset": offset, "limit": limit, "protocols": page}


@router.post("/protocols/rate")
def rate_protocol(request: RateProtocolRequest) -> dict[str, Any]:
    _require_login()
    with _LOCK:
        if request.protocol_id not in _protocols:
            raise HTTPException(404, "Protocol not found")
        rating_entry = {
            "rater": _session["user_id"],
            "rating": request.rating,
            "review": request.review,
            "rated_at": _now_iso(),
        }
        _ratings[request.protocol_id].append(rating_entry)
        ratings = _ratings[request.protocol_id]
        avg_rating = sum(r["rating"] for r in ratings) / len(ratings)
    return {
        "protocol_id": request.protocol_id,
        "rating": request.rating,
        "average_rating": round(avg_rating, 2),
        "rating_count": len(ratings),
    }


@router.get("/insights")
def get_community_insights() -> dict[str, Any]:
    with _LOCK:
        total_protocols = len(_protocols)
        public_count = sum(1 for p in _protocols.values() if p["privacy"] == "public")
        all_ratings = [r for rs in _ratings.values() for r in rs]
    avg_rating = (
        round(sum(r["rating"] for r in all_ratings) / len(all_ratings), 2) if all_ratings else 0.0
    )
    return {
        "total_protocols_shared": total_protocols,
        "public_protocols": public_count,
        "total_ratings": len(all_ratings),
        "community_avg_rating": avg_rating,
        "active_users": 1 if _session["logged_in"] else 0,
    }
