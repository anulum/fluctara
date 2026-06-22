# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — XR Immersive Compatibility (Phase 27)
"""Standalone-compatible /api/v3/xr/* routes for XR immersive sessions.

Thin in-memory layer over the existing FLUCTARA immersive substrate. Routes
match the standalone exact contract.
"""

from __future__ import annotations

import time
import uuid
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v3/xr", tags=["xr"])

_LOCK = RLock()
_sessions: dict[str, dict[str, Any]] = {}
_rooms: dict[str, dict[str, Any]] = {}
_eye_records: dict[str, list[dict[str, Any]]] = {}

_ENVIRONMENTS = [
    {"env_id": "forest_glade", "name": "Forest Glade", "theme": "nature"},
    {"env_id": "ocean_horizon", "name": "Ocean Horizon", "theme": "water"},
    {"env_id": "mountain_peak", "name": "Mountain Peak", "theme": "elevation"},
    {"env_id": "cosmic_drift", "name": "Cosmic Drift", "theme": "space"},
    {"env_id": "temple_garden", "name": "Temple Garden", "theme": "sacred"},
]


class XRSessionStartRequest(BaseModel):
    environment: str = "forest_glade"
    duration_minutes: int = Field(20, ge=5, le=120)


class SpatialAudioRequest(BaseModel):
    azimuth: float = Field(0.0, ge=-180.0, le=180.0)
    elevation: float = Field(0.0, ge=-90.0, le=90.0)
    distance: float = Field(1.0, ge=0.1, le=100.0)


class AudioSourceRequest(BaseModel):
    source_type: str = Field("ambient")
    frequency_hz: float = Field(220.0, gt=0.0)
    amplitude: float = Field(0.5, ge=0.0, le=1.0)


class SocialRoomCreateRequest(BaseModel):
    name: str
    max_participants: int = Field(8, ge=1, le=64)


class EyeTrackingRecordRequest(BaseModel):
    session_id: str
    fixations: list[dict[str, Any]] = Field(default_factory=list)


@router.get("/status")
def xr_status() -> dict[str, Any]:
    with _LOCK:
        return {
            "service": "XR Immersive",
            "phase": 27,
            "available": True,
            "active_sessions": len(_sessions),
            "active_rooms": len(_rooms),
            "environment_count": len(_ENVIRONMENTS),
        }


@router.get("/environments")
def list_environments() -> dict[str, Any]:
    return {"environments": _ENVIRONMENTS}


@router.get("/environments/{env_id}")
def get_environment(env_id: str) -> dict[str, Any]:
    for env in _ENVIRONMENTS:
        if env["env_id"] == env_id:
            return env
    raise HTTPException(404, "Environment not found")


@router.post("/session/start")
def start_xr_session(
    request: XRSessionStartRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    if not any(env["env_id"] == request.environment for env in _ENVIRONMENTS):
        raise HTTPException(400, f"Unknown environment: {request.environment}")
    session_id = f"xrs_{uuid.uuid4().hex[:10]}"
    with _LOCK:
        _sessions[session_id] = {
            "session_id": session_id,
            "user_id": user_id,
            "environment": request.environment,
            "duration_minutes": request.duration_minutes,
            "started_at": time.time(),
            "ended_at": None,
            "spatial_position": {"azimuth": 0.0, "elevation": 0.0, "distance": 1.0},
            "audio_sources": [],
        }
    return _sessions[session_id]


@router.post("/session/{session_id}/end")
def end_xr_session(session_id: str) -> dict[str, Any]:
    with _LOCK:
        session = _sessions.get(session_id)
        if session is None:
            raise HTTPException(404, "Session not found")
        session["ended_at"] = time.time()
        session["duration_seconds"] = session["ended_at"] - session["started_at"]
    return session


@router.post("/session/{session_id}/spatial-audio")
def configure_spatial_audio(session_id: str, request: SpatialAudioRequest) -> dict[str, Any]:
    with _LOCK:
        session = _sessions.get(session_id)
        if session is None:
            raise HTTPException(404, "Session not found")
        session["spatial_position"] = {
            "azimuth": request.azimuth,
            "elevation": request.elevation,
            "distance": request.distance,
        }
    return {"session_id": session_id, "spatial_position": session["spatial_position"]}


@router.post("/session/{session_id}/audio-source")
def add_audio_source(session_id: str, request: AudioSourceRequest) -> dict[str, Any]:
    with _LOCK:
        session = _sessions.get(session_id)
        if session is None:
            raise HTTPException(404, "Session not found")
        source = request.model_dump()
        source["source_id"] = f"src_{uuid.uuid4().hex[:8]}"
        session["audio_sources"].append(source)
    return source


@router.post("/social/room/create")
def create_social_room(
    request: SocialRoomCreateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    room_id = f"room_{uuid.uuid4().hex[:10]}"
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


@router.post("/social/room/{room_id}/join")
def join_social_room(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    with _LOCK:
        room = _rooms.get(room_id)
        if room is None:
            raise HTTPException(404, "Room not found")
        if len(room["participants"]) >= room["max_participants"]:
            raise HTTPException(409, "Room full")
        if user_id not in room["participants"]:
            room["participants"].append(user_id)
    return room


@router.post("/eye-tracking/record")
def record_eye_tracking(request: EyeTrackingRecordRequest) -> dict[str, Any]:
    with _LOCK:
        if request.session_id not in _sessions:
            raise HTTPException(404, "Session not found")
        records = _eye_records.setdefault(request.session_id, [])
        for fixation in request.fixations:
            records.append({"timestamp": time.time(), **fixation})
    return {"recorded": len(request.fixations), "total": len(_eye_records[request.session_id])}


@router.get("/eye-tracking/{session_id}/analysis")
def analyze_eye_tracking(session_id: str) -> dict[str, Any]:
    with _LOCK:
        records = _eye_records.get(session_id, [])
    if not records:
        return {"session_id": session_id, "fixation_count": 0, "average_duration_ms": 0.0}
    durations = [float(r.get("duration_ms", 200.0)) for r in records]
    return {
        "session_id": session_id,
        "fixation_count": len(records),
        "average_duration_ms": round(sum(durations) / len(durations), 2),
        "total_duration_ms": round(sum(durations), 2),
    }
