# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WebXR Compatibility (Phase 42)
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
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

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


class WebXRSessionCreateRequest(BaseModel):
    environment: str = "calm_room"
    mode: str = Field("immersive_vr", pattern="^(immersive_vr|immersive_ar|inline)$")


class PoseSample(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    position: list[float] = Field(..., min_length=3, max_length=3)
    orientation: list[float] = Field(..., min_length=4, max_length=4)
    timestamp: float | None = None


class HandSample(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    hand: str = Field(..., pattern="^(left|right)$")
    joints: list[list[float]] = Field(default_factory=list)
    timestamp: float | None = None


class EyeSample(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    gaze_origin: list[float] = Field(..., min_length=3, max_length=3)
    gaze_direction: list[float] = Field(..., min_length=3, max_length=3)
    timestamp: float | None = None


class BiometricSample(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    hrv_rmssd: float | None = None
    heart_rate: float | None = None
    coherence: float | None = None
    timestamp: float | None = None


class WebXRRoomCreateRequest(BaseModel):
    name: str
    max_participants: int = Field(8, ge=1, le=64)


class WebXRRoomJoinRequest(BaseModel):
    room_id: str


class WebXRRoomLeaveRequest(BaseModel):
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
    return {"environments": _ENVIRONMENTS}


@router.post("/session/create")
def create_webxr_session(
    request: WebXRSessionCreateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    if not any(env["env_id"] == request.environment for env in _ENVIRONMENTS):
        raise HTTPException(400, f"Unknown environment: {request.environment}")
    session = _new_session(user_id, request.environment, request.mode)
    with _LOCK:
        _sessions[session["session_id"]] = session
    return session


@router.post("/session/{session_id}/start")
def start_webxr_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        session = _owned_session(session_id, user_id)
        session["started_at"] = time.time()
    return session


@router.post("/session/{session_id}/stop")
def stop_webxr_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        session = _owned_session(session_id, user_id)
        session["stopped_at"] = time.time()
        if session["started_at"] is not None:
            session["duration_seconds"] = session["stopped_at"] - session["started_at"]
    return session


@router.get("/session/{session_id}")
def get_webxr_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        session = _owned_session(session_id, user_id)
    return session


@router.delete("/session/{session_id}")
def delete_webxr_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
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
    with _LOCK:
        session = _owned_session(session_id, user_id)
        session["pose_samples"] = int(session["pose_samples"]) + 1
    return {"recorded": True, "total_pose_samples": session["pose_samples"]}


@router.post("/session/{session_id}/hand")
def record_hand(
    session_id: str,
    sample: HandSample,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        session = _owned_session(session_id, user_id)
        session["hand_samples"] = int(session["hand_samples"]) + 1
    return {"recorded": True, "hand": sample.hand, "total_hand_samples": session["hand_samples"]}


@router.post("/session/{session_id}/eye")
def record_eye(
    session_id: str,
    sample: EyeSample,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Count a gaze sample of the caller's session; needs the biometric choice."""
    require_biometric_choice(user_id)
    with _LOCK:
        session = _owned_session(session_id, user_id)
        session["eye_samples"] = int(session["eye_samples"]) + 1
    return {"recorded": True, "total_eye_samples": session["eye_samples"]}


@router.post("/session/{session_id}/biometrics")
def record_biometrics(
    session_id: str,
    sample: BiometricSample,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Count a heart sample of the caller's session; needs the biometric choice."""
    require_biometric_choice(user_id)
    with _LOCK:
        session = _owned_session(session_id, user_id)
        session["biometric_samples"] = int(session["biometric_samples"]) + 1
    return {
        "recorded": True,
        "total_biometric_samples": session["biometric_samples"],
    }


@router.get("/session/{session_id}/visualization")
def get_session_visualization(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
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


@router.post("/room/create")
def create_webxr_room(
    request: WebXRRoomCreateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    room_id = f"wxr_{uuid.uuid4().hex[:10]}"
    with _LOCK:
        _rooms[room_id] = {
            "room_id": room_id,
            "name": request.name,
            "host_user_id": user_id,
            "max_participants": request.max_participants,
            "participants": [user_id],
            "created_at": time.time(),
        }
    return _rooms[room_id]


@router.post("/room/join")
def join_webxr_room(
    request: WebXRRoomJoinRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        room = _rooms.get(request.room_id)
        if room is None:
            raise HTTPException(404, "Room not found")
        if len(room["participants"]) >= room["max_participants"]:
            raise HTTPException(409, "Room full")
        if user_id not in room["participants"]:
            room["participants"].append(user_id)
    return room


@router.post("/room/leave")
def leave_webxr_room(
    request: WebXRRoomLeaveRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        room = _rooms.get(request.room_id)
        if room is None:
            raise HTTPException(404, "Room not found")
        if user_id in room["participants"]:
            room["participants"].remove(user_id)
    return room


@router.get("/room/{room_id}")
def get_webxr_room(room_id: str) -> dict[str, Any]:
    with _LOCK:
        room = _rooms.get(room_id)
    if room is None:
        raise HTTPException(404, "Room not found")
    return room
