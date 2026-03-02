# Fluctara Engine
# Copyright (c) 2023-2026 Miroslav Sotek. All rights reserved.
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for WebXR/VR sessions, environments, rooms, tracking."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from fluctara.webxr.engine import WebXREngine

router = APIRouter(prefix="/api/v1/webxr", tags=["webxr"])

_engine: WebXREngine | None = None


def _lazy() -> WebXREngine:
    global _engine
    if _engine is None:
        _engine = WebXREngine()
    return _engine


class CreateSessionRequest(BaseModel):
    session_type: str = "immersive_vr"
    environment: str = "void_meditation"
    visualization: str = "waveform"
    hand_tracking: bool = False
    eye_tracking: bool = False
    spatial_audio: bool = True
    max_users: int = 1


class CreateRoomRequest(BaseModel):
    room_name: str


class RoomActionRequest(BaseModel):
    session_id: str


class TrackingRequest(BaseModel):
    data: dict


class AudioSourceUpdateRequest(BaseModel):
    updates: dict


@router.get("/environments")
def list_environments():
    return {"environments": _lazy().list_environments()}


@router.get("/environments/{env_id}")
def get_environment(env_id: str):
    e = _lazy().get_environment(env_id)
    if not e:
        raise HTTPException(404, "Environment not found")
    return e


@router.get("/visualizations")
def list_visualizations():
    return {"visualizations": _lazy().list_visualizations()}


@router.post("/sessions")
def create_session(req: CreateSessionRequest):
    s = _lazy().create_session(req.model_dump())
    return asdict(s)


@router.get("/sessions")
def list_sessions(limit: int = 20):
    return {"sessions": _lazy().list_sessions(limit)}


@router.get("/sessions/{session_id}")
def get_session(session_id: str):
    s = _lazy().get_session(session_id)
    if not s:
        raise HTTPException(404, "Session not found")
    return s


@router.post("/sessions/{session_id}/end")
def end_session(session_id: str):
    s = _lazy().end_session(session_id)
    if not s:
        raise HTTPException(404, "Session not found")
    return asdict(s)


@router.post("/rooms")
def create_room(req: CreateRoomRequest):
    return _lazy().create_room(req.room_name)


@router.get("/rooms")
def list_rooms():
    return {"rooms": _lazy().list_rooms()}


@router.post("/rooms/{room_id}/join")
def join_room(room_id: str, req: RoomActionRequest):
    r = _lazy().join_room(room_id, req.session_id)
    if r is None:
        raise HTTPException(404, "Room not found")
    return r


@router.post("/rooms/{room_id}/leave")
def leave_room(room_id: str, req: RoomActionRequest):
    r = _lazy().leave_room(room_id, req.session_id)
    if r is None:
        raise HTTPException(404, "Room not found")
    return r


@router.get("/rooms/{room_id}/state")
def room_state(room_id: str):
    s = _lazy().get_room_state(room_id)
    if s is None:
        raise HTTPException(404, "Room not found")
    return s


@router.post("/sessions/{session_id}/hand-tracking")
def update_hand(session_id: str, req: TrackingRequest):
    r = _lazy().update_hand_tracking(session_id, req.data)
    if not r:
        raise HTTPException(404, "Session not found")
    return r


@router.post("/sessions/{session_id}/eye-tracking")
def update_eye(session_id: str, req: TrackingRequest):
    r = _lazy().update_eye_tracking(session_id, req.data)
    if not r:
        raise HTTPException(404, "Session not found")
    return r


@router.post("/sessions/{session_id}/biometrics")
def update_biometrics(session_id: str, req: TrackingRequest):
    r = _lazy().update_biometrics(session_id, req.data)
    if not r:
        raise HTTPException(404, "Session not found")
    return r


@router.get("/sessions/{session_id}/audio-sources")
def get_audio_sources(session_id: str):
    s = _lazy().get_audio_sources(session_id)
    if s is None:
        raise HTTPException(404, "Session not found")
    return {"sources": s}


@router.patch("/sessions/{session_id}/audio-sources/{source_id}")
def update_audio_source(session_id: str, source_id: str, req: AudioSourceUpdateRequest):
    r = _lazy().update_audio_source(session_id, source_id, req.updates)
    if not r:
        raise HTTPException(404, "Session or source not found")
    return r
