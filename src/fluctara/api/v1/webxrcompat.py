# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WebXR Compatibility
"""Standalone-compatible /api/v3/webxr/* routes for WebXR sessions and rooms.

Thin in-memory layer that records pose, hand, eye, and biometric streams
for visualization. The compat layer matches the standalone exact contract;
WebSocket streaming is left to the existing FLUCTARA WS infrastructure.

Authorisation (lead first)
--------------------------
Every ``/api/v3/webxr/*`` route sits behind the global authentication
middleware, so ``request.state.user_id`` is always populated. A **WebXR session
is a private, single-user resource**: the account that creates it owns it (the
``user_id`` is stamped on the session record), and only that account may start,
stop, read, delete it, record its pose / hand / eye / biometric streams, or read
its visualisation. Those streams include biometrics (heart rate, HRV) and gaze,
so cross-user access would be a disclosure and a tamper vector. Ownership is
checked directly against the inline ``user_id`` via :func:`_owned_session`; a
session the caller does not own — like one that does not exist — returns an
indistinguishable 404, so the surface never confirms another user's session or
discloses its owner or biometric counters.

Rooms are, by contrast, an **intentionally shared** primitive: any authenticated
account may create a room and any account holding the opaque ``room_id`` may
join, leave, or read it (that is the feature). ``/environments`` and ``/status``
are static reference / aggregate data.

Gaze and heart readings are biometric, so ``/eye`` and ``/biometrics`` need the
explicit ``PUR-BIOMETRIC`` choice and otherwise answer 403
``privacy_choice_required``. Both count the sample and keep no value, so a
withdrawal has nothing to delete here; pose and hand samples are motion, not
readings, and stay open.
"""

from __future__ import annotations

import time
import uuid
from threading import RLock
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id, require_operator
from fluctara.api.v1.privacy import require_biometric_choice

router = APIRouter(prefix="/api/v3/webxr", tags=["webxr"])

_LOCK = RLock()
_sessions: dict[str, dict[str, Any]] = {}
_rooms: dict[str, dict[str, Any]] = {}

_ENVIRONMENTS = [
    {"env_id": "calm_room", "name": "Calm Room", "type": "static"},
    {"env_id": "infinite_horizon", "name": "Infinite Horizon", "type": "skybox"},
    {"env_id": "geometric_temple", "name": "Geometric Temple", "type": "sacred"},
    {"env_id": "particle_cosmos", "name": "Particle Cosmos", "type": "dynamic"},
    {"env_id": "audio_responsive_field", "name": "Audio-Responsive Field", "type": "reactive"},
]


def _reject_bool_float(value: Any) -> Any:
    """Refuse JSON booleans before float parsing."""
    if isinstance(value, bool):
        raise ValueError("Boolean value is not a valid number")
    return value


def _reject_bool_int(value: Any) -> Any:
    """Refuse JSON booleans before integer parsing."""
    if isinstance(value, bool):
        raise ValueError("Boolean value is not a valid integer")
    return value


_NonBoolFloat = Annotated[float, BeforeValidator(_reject_bool_float)]
_NonBoolInt = Annotated[int, BeforeValidator(_reject_bool_int)]


class WebXRSessionCreateRequest(BaseModel):
    """Request payload for creating an owned WebXR session."""

    environment: str = "calm_room"
    mode: str = Field("immersive_vr", pattern="^(immersive_vr|immersive_ar|inline)$")


class PoseSample(BaseModel):
    """Finite 6-DoF head pose sample (position and quaternion orientation)."""

    model_config = ConfigDict(allow_inf_nan=False)
    position: list[_NonBoolFloat] = Field(..., min_length=3, max_length=3)
    orientation: list[_NonBoolFloat] = Field(..., min_length=4, max_length=4)
    timestamp: _NonBoolFloat | None = None


class HandSample(BaseModel):
    """Finite hand-tracking joint coordinates for one hand."""

    model_config = ConfigDict(allow_inf_nan=False)
    hand: str = Field(..., pattern="^(left|right)$")
    joints: list[list[_NonBoolFloat]] = Field(default_factory=list)
    timestamp: _NonBoolFloat | None = None


class EyeSample(BaseModel):
    """Finite gaze origin and direction vector sample."""

    model_config = ConfigDict(allow_inf_nan=False)
    gaze_origin: list[_NonBoolFloat] = Field(..., min_length=3, max_length=3)
    gaze_direction: list[_NonBoolFloat] = Field(..., min_length=3, max_length=3)
    timestamp: _NonBoolFloat | None = None


class BiometricSample(BaseModel):
    """Finite physiological telemetry sample recorded during a WebXR session."""

    model_config = ConfigDict(allow_inf_nan=False)
    hrv_rmssd: _NonBoolFloat | None = None
    heart_rate: _NonBoolFloat | None = None
    coherence: _NonBoolFloat | None = None
    timestamp: _NonBoolFloat | None = None


class WebXRRoomCreateRequest(BaseModel):
    """Request payload for creating a shared WebXR room."""

    name: str
    max_participants: _NonBoolInt = Field(8, ge=1, le=64)


class WebXRRoomJoinRequest(BaseModel):
    """Request payload for joining a shared WebXR room by identifier."""

    room_id: str


class WebXRRoomLeaveRequest(BaseModel):
    """Request payload for leaving a shared WebXR room by identifier."""

    room_id: str


def _owned_session(session_id: str, user_id: str) -> dict[str, Any]:
    """Return the caller's session or raise an indistinguishable 404.

    A missing session and another user's session yield the same 404, so the
    surface never confirms the existence of a session the caller does not own.
    Must be called with ``_LOCK`` held.
    """
    session = _sessions.get(session_id)
    if session is None or session["user_id"] != user_id:
        raise HTTPException(404, "Session not found")
    return session


def _open_session(session_id: str, user_id: str) -> dict[str, Any]:
    """Return the owner's session for a start or sample while the caller holds the lock.

    Parameters
    ----------
    session_id : str
        Session named by the request path.
    user_id : str
        Account identified by the authenticated token.

    Returns
    -------
    dict[str, Any]
        Live session record to update before releasing the lock.

    Raises
    ------
    HTTPException
        A missing or foreign session returns 404. A stopped session returns 409.
    """
    session = _owned_session(session_id, user_id)
    if session["stopped_at"] is not None:
        raise HTTPException(
            409, "This WebXR session has stopped. Create a new session to continue."
        )
    return session


def _new_session(user_id: str, environment: str, mode: str) -> dict[str, Any]:
    session_id = f"wxs_{uuid.uuid4().hex[:10]}"
    return {
        "session_id": session_id,
        "user_id": user_id,
        "environment": environment,
        "mode": mode,
        "created_at": time.time(),
        "started_at": None,
        "stopped_at": None,
        "pose_samples": 0,
        "hand_samples": 0,
        "eye_samples": 0,
        "biometric_samples": 0,
    }


@router.get("/status")
def webxr_status(_operator: str = Depends(require_operator)) -> dict[str, Any]:
    """Report how many sessions and rooms run across the platform; operators only.

    Availability is answered for everyone by the public ``/health`` route.
    """
    with _LOCK:
        return {
            "service": "WebXR",
            "phase": 42,
            "available": True,
            "active_sessions": sum(1 for s in _sessions.values() if s["stopped_at"] is None),
            "environments": len(_ENVIRONMENTS),
            "active_rooms": len(_rooms),
        }


@router.get("/environments")
def list_environments() -> dict[str, Any]:
    """Return the static catalogue of supported WebXR environments."""
    return {"environments": _ENVIRONMENTS}


@router.post("/session/create")
def create_webxr_session(
    request: WebXRSessionCreateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Create a caller-owned WebXR session in a known environment."""
    if not any(env["env_id"] == request.environment for env in _ENVIRONMENTS):
        raise HTTPException(400, "Unknown environment")
    session = _new_session(user_id, request.environment, request.mode)
    with _LOCK:
        _sessions[session["session_id"]] = session
        return dict(session)


@router.post("/session/{session_id}/start")
def start_webxr_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Start once and return the original start time on retries before stop."""
    with _LOCK:
        session = _open_session(session_id, user_id)
        if session["started_at"] is None:
            session["started_at"] = time.time()
        return dict(session)


@router.post("/session/{session_id}/stop")
def stop_webxr_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Stop once, preserving the first stop time and any recorded duration on retries."""
    with _LOCK:
        session = _owned_session(session_id, user_id)
        if session["stopped_at"] is not None:
            return dict(session)
        session["stopped_at"] = time.time()
        if session["started_at"] is not None:
            session["duration_seconds"] = session["stopped_at"] - session["started_at"]
        return dict(session)


@router.get("/session/{session_id}")
def get_webxr_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return a lock-consistent snapshot of one caller-owned WebXR session."""
    with _LOCK:
        return dict(_owned_session(session_id, user_id))


@router.delete("/session/{session_id}")
def delete_webxr_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Delete a caller-owned WebXR session."""
    with _LOCK:
        _owned_session(session_id, user_id)
        _sessions.pop(session_id, None)
    return {"deleted": True, "session_id": session_id}


@router.post("/session/{session_id}/pose")
def record_pose(
    session_id: str,
    sample: PoseSample,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Count a finite pose sample on the caller's WebXR session."""
    with _LOCK:
        session = _open_session(session_id, user_id)
        total = int(session["pose_samples"]) + 1
        session["pose_samples"] = total
    return {"recorded": True, "total_pose_samples": total}


@router.post("/session/{session_id}/hand")
def record_hand(
    session_id: str,
    sample: HandSample,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Count a finite hand-tracking sample on the caller's WebXR session."""
    with _LOCK:
        session = _open_session(session_id, user_id)
        total = int(session["hand_samples"]) + 1
        session["hand_samples"] = total
    return {"recorded": True, "hand": sample.hand, "total_hand_samples": total}


@router.post("/session/{session_id}/eye")
def record_eye(
    session_id: str,
    sample: EyeSample,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Count a gaze sample of the caller's session; needs the biometric choice."""
    require_biometric_choice(user_id)
    with _LOCK:
        session = _open_session(session_id, user_id)
        total = int(session["eye_samples"]) + 1
        session["eye_samples"] = total
    return {"recorded": True, "total_eye_samples": total}


@router.post("/session/{session_id}/biometrics")
def record_biometrics(
    session_id: str,
    sample: BiometricSample,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Count a heart sample of the caller's session; needs the biometric choice."""
    require_biometric_choice(user_id)
    with _LOCK:
        session = _open_session(session_id, user_id)
        total = int(session["biometric_samples"]) + 1
        session["biometric_samples"] = total
    return {
        "recorded": True,
        "total_biometric_samples": total,
    }


@router.get("/session/{session_id}/visualization")
def get_session_visualization(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return environment and sample counters for a caller-owned WebXR session."""
    with _LOCK:
        session = _owned_session(session_id, user_id)
        return {
            "session_id": session_id,
            "environment": session["environment"],
            "pose_samples": session["pose_samples"],
            "hand_samples": session["hand_samples"],
            "eye_samples": session["eye_samples"],
            "biometric_samples": session["biometric_samples"],
        }


def _room_snapshot(room: dict[str, Any]) -> dict[str, Any]:
    """Return a shallow snapshot of ``room`` with a copied participant list."""
    return {**room, "participants": list(room["participants"])}


@router.post("/room/create")
def create_webxr_room(
    request: WebXRRoomCreateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Create a shared WebXR room hosted by the authenticated caller."""
    room_id = f"wxr_{uuid.uuid4().hex[:10]}"
    with _LOCK:
        room = {
            "room_id": room_id,
            "name": request.name,
            "host_user_id": user_id,
            "max_participants": request.max_participants,
            "participants": [user_id],
            "created_at": time.time(),
        }
        _rooms[room_id] = room
        return _room_snapshot(room)


@router.post("/room/join")
def join_webxr_room(
    request: WebXRRoomJoinRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Idempotently join a shared WebXR room, refusing new callers when full."""
    with _LOCK:
        room = _rooms.get(request.room_id)
        if room is None:
            raise HTTPException(404, "Room not found")
        if user_id not in room["participants"]:
            if len(room["participants"]) >= room["max_participants"]:
                raise HTTPException(409, "Room full")
            room["participants"].append(user_id)
        return _room_snapshot(room)


@router.post("/room/leave")
def leave_webxr_room(
    request: WebXRRoomLeaveRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Remove the authenticated caller from a shared WebXR room if present."""
    with _LOCK:
        room = _rooms.get(request.room_id)
        if room is None:
            raise HTTPException(404, "Room not found")
        if user_id in room["participants"]:
            room["participants"].remove(user_id)
        return _room_snapshot(room)


@router.get("/room/{room_id}")
def get_webxr_room(room_id: str) -> dict[str, Any]:
    """Return a lock-consistent snapshot of a shared WebXR room by identifier."""
    with _LOCK:
        room = _rooms.get(room_id)
        if room is None:
            raise HTTPException(404, "Room not found")
        return _room_snapshot(room)


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s WebXR sessions, hosted rooms, and memberships in other rooms."""
    removed = 0
    with _LOCK:
        owned_sessions = [sid for sid, sess in _sessions.items() if sess.get("user_id") == user_id]
        for sid in owned_sessions:
            del _sessions[sid]
            removed += 1
        hosted_rooms = [rid for rid, room in _rooms.items() if room.get("host_user_id") == user_id]
        for rid in hosted_rooms:
            del _rooms[rid]
            removed += 1
        for room in _rooms.values():
            if user_id in room["participants"]:
                room["participants"].remove(user_id)
                removed += 1
    return removed
