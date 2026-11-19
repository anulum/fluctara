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
- Room state persists through Fluctara's DB-backed `generic_store`
  when the application database is available, but there is still NO
  distributed real-time engine or cross-process session coordination.
- Leader-only operations (start, pause, end, sync-mode) check the
  stored `leader_id` field but no real RBAC.
- Authorisation. The room id is an unguessable capability. Every
  room-scoped route (`leave`, `start`, `pause`, `end`, `sync-mode`,
  `biometrics`, the room read and the coherence read) binds the token
  subject and gates on membership first via `_require_member`, so a
  non-participant is refused identically to a missing room (404, no
  existence oracle); a joined participant then meets the per-action
  guard (`_require_leader` → 403 for a member who is not the leader,
  own-slot only for a biometric update). Joining is by room code.
- Tests verify contract shape and restart persistence — they do NOT
  verify real-time delivery semantics or coherence math fidelity.
- WebSocket /ws/multiperson/{room_id} is NOT included — REST only.
- Biometric choice. A participant's heart rate, HRV, breathing, coherence, EEG band
  and skin readings are biometric and are shown to every member of the room, so a
  biometric update needs the explicit ``PUR-BIOMETRIC`` choice and otherwise answers
  403 ``privacy_choice_required``. Withdrawing the choice clears the account's readings
  in every room (:func:`forget_multiperson_biometrics`).
"""

from __future__ import annotations

import secrets
import uuid
from datetime import UTC, datetime
from enum import StrEnum
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id, require_operator
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.db.deps import Session, get_db
from fluctara.db.persistent import PersistentEngineMixin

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
# Persistence store
# -----------------------------------------------------------------------------

_LOCK = RLock()


class _MultipersonStore(PersistentEngineMixin):
    _engine_name = "multiperson_compat"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def save_room(self, room: dict[str, Any]) -> None:
        self._store("room", room["room_id"], room, user_id=room.get("leader_id"))
        self._store(
            "join_code",
            str(room["room_code"]).upper(),
            {"room_id": room["room_id"]},
            user_id=room.get("leader_id"),
        )

    def get_room(self, room_id: str) -> dict[str, Any] | None:
        return self._load("room", room_id)

    def delete_room(self, room_id: str) -> bool:
        room = self.get_room(room_id)
        if room is None:
            return False
        self._delete("room", room_id)
        room_code = room.get("room_code")
        if isinstance(room_code, str):
            self._delete("join_code", room_code.upper())
        return True

    def list_rooms(self, limit: int | None = 1000) -> list[dict[str, Any]]:
        """List stored rooms, newest first; ``limit=None`` lists every room."""
        return self._list_entities("room", limit=limit)

    def get_room_by_code(self, join_code: str) -> dict[str, Any] | None:
        code = join_code.upper()
        mapping = self._load("join_code", code)
        if mapping is not None:
            room_id = mapping.get("room_id")
            if isinstance(room_id, str):
                room = self.get_room(room_id)
                if room is not None:
                    return room
        for room in self.list_rooms():
            if room.get("room_code") == code:
                return room
        return None

    def count_active_rooms(self) -> int:
        return sum(
            1
            for room in self.list_rooms()
            if room.get("participants") and room.get("state") != SessionState.ENDED.value
        )


_FALLBACK_STORE = _MultipersonStore()


def _get_store(db: Session | None) -> _MultipersonStore:
    return _MultipersonStore(db) if db is not None else _FALLBACK_STORE


def forget_multiperson_biometrics(user_id: str, db: Session) -> int:
    """Clear ``user_id``'s readings in every room they take part in; returns how many.

    Other members could read those readings, so every room is scanned, not only the rooms the
    account leads. Membership, names and roles stay: they are not readings.
    """
    store = _get_store(db)
    cleared = 0
    with _LOCK:
        for room in store.list_rooms(limit=None):
            participant = room.get("participants", {}).get(user_id)
            if participant is None or participant.get("biometrics") is None:
                continue
            participant["biometrics"] = None
            store.save_room(room)
            cleared += 1
    return cleared


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _new_room_code() -> str:
    """Generate a 6-character uppercase room join code."""
    return secrets.token_hex(3).upper()


def _parse_sync_mode(value: str) -> SyncMode:
    try:
        return SyncMode(value)
    except ValueError:
        return SyncMode.ADAPTIVE


def _require_room(store: _MultipersonStore, room_id: str) -> dict[str, Any]:
    room = store.get_room(room_id)
    if room is None:
        raise HTTPException(404, "Room not found")
    return room


def _require_leader(room: dict[str, Any], user_id: str, action: str) -> None:
    if room["leader_id"] != user_id:
        raise HTTPException(403, f"Only the leader can {action}")


def _require_member(room: dict[str, Any], user_id: str) -> None:
    """Refuse a non-participant identically to a missing room.

    The room id is an unguessable capability; every room-scoped route resolves
    the room by it and must not let an account that never joined tell an existing
    room from a missing one. Membership is therefore checked before any
    role-, state- or self-specific guard, so a non-member always sees the same
    404 `_require_room` raises for an absent room (no existence oracle) rather
    than a 403 / 400 that would confirm the room is real. A joined participant
    then proceeds to the per-action guard — `_require_leader` for a lifecycle
    change (a member-non-leader still, correctly, gets 403), or its own slot for
    a biometric update.
    """
    if user_id not in room["participants"]:
        raise HTTPException(404, "Room not found")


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
    participants = list(room["participants"].values())
    participants.sort(
        key=lambda participant: (
            0 if participant["role"] == ParticipantRole.LEADER.value else 1,
            participant["display_name"],
        )
    )
    return [
        {
            "id": p["user_id"],
            "username": p["username"],
            "display_name": p["display_name"],
            "role": p["role"],
            "connected": p["connected"],
            "biometrics": p["biometrics"],
        }
        for p in participants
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
        "created_at": room.get("created_at"),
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
    model_config = ConfigDict(allow_inf_nan=False)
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
def multiperson_status(
    _operator: str = Depends(require_operator),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Report how many rooms are active across the platform; operators only."""
    store = _get_store(db)
    with _LOCK:
        return {
            "status": "ok",
            "available": True,
            "active_rooms": store.count_active_rooms(),
        }


@router.post("/rooms")
def create_multiperson_room(
    request: CreateRoomRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    sync_mode = _parse_sync_mode(request.sync_mode)
    creator_id = user_id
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
    store = _get_store(db)
    with _LOCK:
        store.save_room(room)
    return _basic_room_envelope(room)


@router.post("/rooms/join/{join_code}")
def join_multiperson_room(
    join_code: str,
    request: JoinRoomRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    code = join_code.upper()
    store = _get_store(db)
    with _LOCK:
        room = store.get_room_by_code(code)
        if room is None:
            raise HTTPException(404, "Room not found")
        if room["state"] == SessionState.ENDED.value:
            raise HTTPException(400, "Room has ended")
        # The joining participant is the token user; re-joining is idempotent.
        if user_id not in room["participants"]:
            if len(room["participants"]) >= room["max_participants"]:
                raise HTTPException(404, "Room is full")
            room["participants"][user_id] = {
                "user_id": user_id,
                "username": request.username,
                "display_name": request.display_name or request.username,
                "role": ParticipantRole.PARTICIPANT.value,
                "connected": True,
                "biometrics": None,
            }
            store.save_room(room)
    return _basic_room_envelope(room)


@router.post("/rooms/{room_id}/leave")
def leave_multiperson_room(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    store = _get_store(db)
    with _LOCK:
        room = _require_room(store, room_id)
        _require_member(room, user_id)
        room["participants"].pop(user_id)  # membership guaranteed by _require_member
        if not room["participants"]:
            store.delete_room(room_id)
            return {"status": "ok", "left": True}
        if room["leader_id"] == user_id:
            promoted_id, promoted = next(iter(room["participants"].items()))
            promoted["role"] = ParticipantRole.LEADER.value
            room["leader_id"] = promoted_id
        store.save_room(room)
    return {"status": "ok", "left": True}


@router.post("/rooms/{room_id}/start")
def start_multiperson_session(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    store = _get_store(db)
    with _LOCK:
        room = _require_room(store, room_id)
        _require_member(room, user_id)
        if room["state"] != SessionState.WAITING.value:
            raise HTTPException(400, "Cannot start: session is not waiting")
        _require_leader(room, user_id, "start the session")
        room["state"] = SessionState.RUNNING.value
        store.save_room(room)
    return {"status": "ok", "state": room["state"]}


@router.post("/rooms/{room_id}/pause")
def pause_multiperson_session(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    store = _get_store(db)
    with _LOCK:
        room = _require_room(store, room_id)
        _require_member(room, user_id)
        _require_leader(room, user_id, "pause the session")
        room["state"] = SessionState.PAUSED.value
        store.save_room(room)
    return {"status": "ok", "state": room["state"]}


@router.post("/rooms/{room_id}/end")
def end_multiperson_session(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    store = _get_store(db)
    with _LOCK:
        room = _require_room(store, room_id)
        _require_member(room, user_id)
        _require_leader(room, user_id, "end the session")
        room["state"] = SessionState.ENDED.value
        store.save_room(room)
    return {"status": "ok", "state": room["state"]}


@router.put("/rooms/{room_id}/sync-mode")
def set_sync_mode(
    room_id: str,
    sync_mode: str = Query(...),
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    try:
        new_mode = SyncMode(sync_mode)
    except ValueError as exc:
        raise HTTPException(400, "Invalid sync mode") from exc
    store = _get_store(db)
    with _LOCK:
        room = _require_room(store, room_id)
        _require_member(room, user_id)
        _require_leader(room, user_id, "change sync mode")
        room["sync_mode"] = new_mode.value
        store.save_room(room)
    return {"status": "ok", "sync_mode": room["sync_mode"]}


@router.post("/rooms/{room_id}/biometrics")
def update_participant_biometrics(
    room_id: str,
    request: BiometricsUpdateRequest,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Store the caller's readings in their own slot; they need the biometric choice."""
    require_biometric_choice(user_id)
    store = _get_store(db)
    with _LOCK:
        room = _require_room(store, room_id)
        _require_member(room, user_id)
        participant = room["participants"][user_id]  # membership guaranteed above
        biometrics = {k: v for k, v in request.model_dump().items() if v is not None}
        participant["biometrics"] = biometrics if biometrics else None
        store.save_room(room)
    return {"status": "ok"}


@router.get("/rooms/{room_id}")
def get_room_info(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    store = _get_store(db)
    with _LOCK:
        room = _require_room(store, room_id)
        # Only a room member may read it — the envelope carries the join code
        # (the room's access credential) and every participant's biometrics. A
        # non-member is refused identically to a missing room.
        _require_member(room, user_id)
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
def get_group_coherence(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    store = _get_store(db)
    with _LOCK:
        room = _require_room(store, room_id)
        # The group's aggregate biometric coherence is member-only, consistent
        # with the room read; a non-member is refused as a missing room.
        _require_member(room, user_id)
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
