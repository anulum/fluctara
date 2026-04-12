# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multi-person Session Standalone Compatibility (Batch E Phase 3)
"""Standalone-compatible /api/v2/multiperson/* routes.

Mirrors the contract surface of CCW Standalone `app.py` multi-person
session module — room CRUD, join/leave by code, session lifecycle
(start/pause/end), sync mode, biometric updates, and group coherence
metrics.

**Caveats (lead first):**
- Closed-form stub only — there is NO real WebSocket fan-out, NO
  real coherence computation, NO real biometric stream. Group
  coherence metrics are deterministic averages of submitted
  participant biometrics.
- Leader-only operations (start, pause, end, sync-mode) check the
  in-memory `leader_id` field but no real RBAC.
- Tests verify SHAPE only — they do NOT verify real-time delivery
  semantics or coherence math fidelity.
- WebSocket /ws/multiperson/{room_id} is NOT included — REST only.
"""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime
from enum import StrEnum
from threading import RLock
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v2/multiperson", tags=["multi-person-session"])


# -----------------------------------------------------------------------------
# Enums — match standalone multiperson_session module
# -----------------------------------------------------------------------------


class SyncMode(StrEnum):
    LEADER_FOLLOWS = "leader_follows"
    DEMOCRATIC = "democratic"
    INDEPENDENT = "independent"
    ADAPTIVE = "adaptive"


class SessionState(StrEnum):
    WAITING = "waiting"
    RUNNING = "running"
    PAUSED = "paused"
    ENDED = "ended"


class ParticipantRole(StrEnum):
    LEADER = "leader"
    PARTICIPANT = "participant"


# -----------------------------------------------------------------------------
# In-memory state
# -----------------------------------------------------------------------------

_LOCK = RLock()
_rooms: dict[str, dict[str, Any]] = {}
_code_index: dict[str, str] = {}
_user_room: dict[str, str] = {}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _new_room_code() -> str:
    """Generate a 6-character uppercase room join code."""
    return secrets.token_hex(3).upper()


def _new_user_id() -> str:
    return f"user_{int(datetime.now(UTC).timestamp() * 1000)}_{uuid.uuid4().hex[:6]}"


def _parse_sync_mode(value: str) -> SyncMode:
    try:
        return SyncMode(value)
    except ValueError:
        return SyncMode.ADAPTIVE


def _require_room(room_id: str) -> dict[str, Any]:
    room = _rooms.get(room_id)
    if room is None:
        raise HTTPException(404, "Room not found")
    return room


def _require_leader(room: dict[str, Any], user_id: str, action: str) -> None:
    if room["leader_id"] != user_id:
        raise HTTPException(403, f"Only the leader can {action}")


# -----------------------------------------------------------------------------
# Coherence helpers — closed-form averages, NOT real signal processing
# -----------------------------------------------------------------------------


def _compute_coherence(room: dict[str, Any]) -> dict[str, float]:
    biometrics = [
        p["biometrics"] for p in room["participants"].values() if p["biometrics"] is not None
    ]
    if not biometrics:
        return {
            "collective_coherence": 0.0,
            "hrv_phase_coherence": 0.0,
            "hr_synchronization": 0.0,
            "breath_synchronization": 0.0,
            "inter_brain_coherence": 0.0,
            "participants_in_coherence": 0,
        }
    coherences = [b.get("coherence", 0.0) for b in biometrics]
    hrvs = [b.get("hrv", 0.0) for b in biometrics]
    hrs = [b.get("heart_rate", 0.0) for b in biometrics]
    breaths = [b.get("breath_rate", 0.0) for b in biometrics]
    eeg_alphas = [b.get("eeg_alpha", 0.0) for b in biometrics]
    n = len(biometrics)
    return {
        "collective_coherence": round(sum(coherences) / n, 4),
        "hrv_phase_coherence": round(min(1.0, sum(hrvs) / (n * 100.0)), 4),
        "hr_synchronization": round(1.0 - min(1.0, (max(hrs) - min(hrs)) / 100.0), 4),
        "breath_synchronization": round(1.0 - min(1.0, (max(breaths) - min(breaths)) / 30.0), 4),
        "inter_brain_coherence": round(sum(eeg_alphas) / (n * 100.0), 4),
        "participants_in_coherence": sum(1 for c in coherences if c >= 0.7),
    }


def _serialise_participants(room: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        {
            "id": p["user_id"],
            "username": p["username"],
            "display_name": p["display_name"],
            "role": p["role"],
            "connected": p["connected"],
            "biometrics": p["biometrics"],
        }
        for p in room["participants"].values()
    ]


def _basic_room_envelope(room: dict[str, Any]) -> dict[str, Any]:
    return {
        "status": "ok",
        "id": room["room_id"],
        "name": room["name"],
        "join_code": room["room_code"],
        "state": room["state"],
        "max_participants": room["max_participants"],
        "sync_mode": room["sync_mode"],
        "participants": _serialise_participants(room),
    }


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


class CreateRoomRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=200)
    username: str = "Guest"
    display_name: str | None = None
    max_participants: int = Field(10, ge=2, le=20)
    sync_mode: str = "adaptive"


class JoinRoomRequest(BaseModel):
    username: str = Field(..., min_length=1)
    display_name: str | None = None


class BiometricsUpdateRequest(BaseModel):
    heart_rate: float | None = None
    hrv: float | None = None
    breath_rate: float | None = None
    coherence: float | None = None
    eeg_alpha: float | None = None
    eeg_theta: float | None = None
    gsr: float | None = None


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------


@router.get("/status")
def multiperson_status() -> dict[str, Any]:
    with _LOCK:
        return {
            "status": "ok",
            "available": True,
            "active_rooms": len(_rooms),
        }


@router.post("/rooms")
def create_multiperson_room(request: CreateRoomRequest) -> dict[str, Any]:
    sync_mode = _parse_sync_mode(request.sync_mode)
    creator_id = _new_user_id()
    room_id = f"room_{uuid.uuid4().hex[:12]}"
    room_code = _new_room_code()
    leader_participant = {
        "user_id": creator_id,
        "username": request.username,
        "display_name": request.display_name or request.username,
        "role": ParticipantRole.LEADER.value,
        "connected": True,
        "biometrics": None,
    }
    room = {
        "room_id": room_id,
        "name": request.name,
        "room_code": room_code,
        "state": SessionState.WAITING.value,
        "max_participants": request.max_participants,
        "sync_mode": sync_mode.value,
        "leader_id": creator_id,
        "created_at": _now_iso(),
        "participants": {creator_id: leader_participant},
    }
    with _LOCK:
        _rooms[room_id] = room
        _code_index[room_code] = room_id
        _user_room[creator_id] = room_id
    return _basic_room_envelope(room)


@router.post("/rooms/join/{join_code}")
def join_multiperson_room(join_code: str, request: JoinRoomRequest) -> dict[str, Any]:
    code = join_code.upper()
    with _LOCK:
        room_id = _code_index.get(code)
        if room_id is None:
            raise HTTPException(404, "Room not found")
        room = _rooms[room_id]
        if len(room["participants"]) >= room["max_participants"]:
            raise HTTPException(404, "Room is full")
        participant_id = _new_user_id()
        room["participants"][participant_id] = {
            "user_id": participant_id,
            "username": request.username,
            "display_name": request.display_name or request.username,
            "role": ParticipantRole.PARTICIPANT.value,
            "connected": True,
            "biometrics": None,
        }
        _user_room[participant_id] = room_id
    return _basic_room_envelope(room)


@router.post("/rooms/{room_id}/leave")
def leave_multiperson_room(room_id: str, user_id: str = Query(...)) -> dict[str, Any]:
    with _LOCK:
        room = _require_room(room_id)
        left = room["participants"].pop(user_id, None) is not None
        if left:
            _user_room.pop(user_id, None)
    return {"status": "ok", "left": left}


@router.post("/rooms/{room_id}/start")
def start_multiperson_session(room_id: str, user_id: str = Query(...)) -> dict[str, Any]:
    with _LOCK:
        room = _require_room(room_id)
        if room["state"] != SessionState.WAITING.value:
            raise HTTPException(400, "Cannot start: session is not waiting")
        _require_leader(room, user_id, "start the session")
        room["state"] = SessionState.RUNNING.value
    return {"status": "ok", "state": room["state"]}


@router.post("/rooms/{room_id}/pause")
def pause_multiperson_session(room_id: str, user_id: str = Query(...)) -> dict[str, Any]:
    with _LOCK:
        room = _require_room(room_id)
        _require_leader(room, user_id, "pause the session")
        room["state"] = SessionState.PAUSED.value
    return {"status": "ok", "state": room["state"]}


@router.post("/rooms/{room_id}/end")
def end_multiperson_session(room_id: str, user_id: str = Query(...)) -> dict[str, Any]:
    with _LOCK:
        room = _require_room(room_id)
        _require_leader(room, user_id, "end the session")
        room["state"] = SessionState.ENDED.value
    return {"status": "ok", "state": room["state"]}


@router.put("/rooms/{room_id}/sync-mode")
def set_sync_mode(
    room_id: str,
    sync_mode: str = Query(...),
    user_id: str = Query(...),
) -> dict[str, Any]:
    try:
        new_mode = SyncMode(sync_mode)
    except ValueError as exc:
        raise HTTPException(400, "Invalid sync mode") from exc
    with _LOCK:
        room = _require_room(room_id)
        _require_leader(room, user_id, "change sync mode")
        room["sync_mode"] = new_mode.value
    return {"status": "ok", "sync_mode": room["sync_mode"]}


@router.post("/rooms/{room_id}/biometrics")
def update_participant_biometrics(
    room_id: str,
    request: BiometricsUpdateRequest,
    user_id: str = Query(...),
) -> dict[str, Any]:
    with _LOCK:
        room = _require_room(room_id)
        participant = room["participants"].get(user_id)
        if participant is None:
            raise HTTPException(400, "Participant not in this room")
        biometrics = {k: v for k, v in request.model_dump().items() if v is not None}
        participant["biometrics"] = biometrics if biometrics else None
    return {"status": "ok"}


@router.get("/rooms/{room_id}")
def get_room_info(room_id: str) -> dict[str, Any]:
    with _LOCK:
        room = _require_room(room_id)
        coherence = _compute_coherence(room)
        envelope = {
            "status": "ok",
            "id": room["room_id"],
            "name": room["name"],
            "join_code": room["room_code"],
            "state": room["state"],
            "max_participants": room["max_participants"],
            "sync_mode": room["sync_mode"],
            "created_at": room["created_at"],
            "group_coherence": {
                "collective_coherence": coherence["collective_coherence"],
                "hrv_phase_coherence": coherence["hrv_phase_coherence"],
                "hr_synchronization": coherence["hr_synchronization"],
                "breath_synchronization": coherence["breath_synchronization"],
                "participants_in_coherence": coherence["participants_in_coherence"],
            },
            "participants": _serialise_participants(room),
        }
    return envelope


@router.get("/rooms/{room_id}/coherence")
def get_group_coherence(room_id: str) -> dict[str, Any]:
    with _LOCK:
        room = _require_room(room_id)
        coherence = _compute_coherence(room)
        total = len(room["participants"])
    return {
        "status": "ok",
        "collective_coherence": coherence["collective_coherence"],
        "hrv_phase_coherence": coherence["hrv_phase_coherence"],
        "hr_synchronization": coherence["hr_synchronization"],
        "breath_synchronization": coherence["breath_synchronization"],
        "inter_brain_coherence": coherence["inter_brain_coherence"],
        "participants_in_coherence": coherence["participants_in_coherence"],
        "total_participants": total,
    }
