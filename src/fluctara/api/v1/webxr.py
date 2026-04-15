# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WebXR API

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v1/webxr", tags=["webxr"])

_environments: dict[str, dict[str, Any]] = {
    "metatron_cave": {
        "id": "metatron_cave",
        "name": "Metatron Cave",
        "type": "immersive_vr",
        "spatial_audio": True,
    },
    "sacred_geometry_lab": {
        "id": "sacred_geometry_lab",
        "name": "Sacred Geometry Lab",
        "type": "augmented_reality",
        "spatial_audio": True,
    },
}

_sessions: dict[str, dict[str, Any]] = {}
_rooms: dict[str, dict[str, Any]] = {}


class XRMappingRequest(BaseModel):
    radius: float = Field(2.0, ge=0.5, le=10.0)
    pattern: str = "metatron"


class SessionCreate(BaseModel):
    session_type: str = "immersive_vr"


class RoomCreate(BaseModel):
    room_name: str


class RoomAction(BaseModel):
    session_id: str


# --- Mapping (Rust-backed) ---


@router.post("/mapping")
async def get_xr_mapping(req: XRMappingRequest) -> Any:
    """Get 3D spatial mapping for immersive geometry."""
    try:
        from fluctara_engine import py_map_metatron_xr

        nodes = py_map_metatron_xr(req.radius)
        return {"pattern": req.pattern, "nodes": nodes}
    except ImportError:
        return {"error": "Rust engine not available"}


@router.get("/status")
async def get_xr_status() -> Any:
    return {"webxr_supported": True, "spatial_audio": "HRTF"}


# --- Environments ---


@router.get("/environments")
async def list_environments() -> Any:
    return {"environments": list(_environments.values())}


@router.get("/environments/{env_id}")
async def get_environment(env_id: str) -> Any:
    if env_id not in _environments:
        raise HTTPException(404, "Environment not found")
    return _environments[env_id]


# --- Visualizations ---


@router.get("/visualizations")
async def list_visualizations() -> Any:
    return {"visualizations": ["metatron_cube", "flower_of_life", "sri_yantra"]}


# --- Sessions ---


@router.post("/sessions")
async def create_session(req: SessionCreate | None = None) -> Any:
    sid = uuid.uuid4().hex[:12]
    session = {
        "session_id": sid,
        "session_type": req.session_type if req else "immersive_vr",
        "status": "active",
        "audio_sources": [],
    }
    _sessions[sid] = session
    return session


@router.get("/sessions")
async def list_sessions() -> Any:
    return {"sessions": list(_sessions.values())}


@router.get("/sessions/{session_id}")
async def get_session(session_id: str) -> Any:
    if session_id not in _sessions:
        raise HTTPException(404, "Session not found")
    return _sessions[session_id]


@router.get("/sessions/{session_id}/audio-sources")
async def get_audio_sources(session_id: str) -> Any:
    if session_id not in _sessions:
        raise HTTPException(404, "Session not found")
    return {"audio_sources": _sessions[session_id].get("audio_sources", [])}


@router.post("/sessions/{session_id}/end")
async def end_session(session_id: str) -> Any:
    if session_id not in _sessions:
        raise HTTPException(404, "Session not found")
    _sessions[session_id]["status"] = "ended"
    return {"status": "ended", "session_id": session_id}


# --- Rooms ---


@router.post("/rooms")
async def create_room(req: RoomCreate) -> Any:
    rid = uuid.uuid4().hex[:12]
    room = {"room_id": rid, "room_name": req.room_name, "participants": []}
    _rooms[rid] = room
    return room


@router.get("/rooms")
async def list_rooms() -> Any:
    return {"rooms": list(_rooms.values())}


@router.get("/rooms/{room_id}/state")
async def get_room_state(room_id: str) -> Any:
    if room_id not in _rooms:
        raise HTTPException(404, "Room not found")
    return _rooms[room_id]


@router.post("/rooms/{room_id}/join")
async def join_room(room_id: str, req: RoomAction) -> Any:
    if room_id not in _rooms:
        raise HTTPException(404, "Room not found")
    _rooms[room_id]["participants"].append(req.session_id)
    return {"joined": True, "room_id": room_id}


@router.post("/rooms/{room_id}/leave")
async def leave_room(room_id: str, req: RoomAction) -> Any:
    if room_id not in _rooms:
        raise HTTPException(404, "Room not found")
    participants = _rooms[room_id]["participants"]
    if req.session_id in participants:
        participants.remove(req.session_id)
    return {"left": True, "room_id": room_id}
