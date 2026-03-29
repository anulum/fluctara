# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Webxr
"""REST endpoints for WebXR/VR sessions, environments, rooms, tracking."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from fluctara.db.deps import Session, get_db
from fluctara.webxr.engine import WebXREngine
from fluctara.webxr.orm_engine import ORMWebXREngine

router = APIRouter(prefix="/api/v1/webxr", tags=["webxr"])


_inmem: WebXREngine | None = None


def _get_inmem() -> WebXREngine:
    global _inmem
    if _inmem is None:
        _inmem = WebXREngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMWebXREngine:
    return ORMWebXREngine(db=db)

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
    data: dict[str, Any]


class AudioSourceUpdateRequest(BaseModel):
    updates: dict[str, Any]


@router.get("/environments")
def list_environments() -> Any:
    return {"environments": _get_inmem().list_environments()}


@router.get("/environments/{env_id}")
def get_environment(env_id: str) -> Any:
    e = _get_inmem().get_environment(env_id)
    if not e:
        raise HTTPException(404, "Environment not found")
    return e


@router.get("/visualizations")
def list_visualizations() -> Any:
    return {"visualizations": _get_inmem().list_visualizations()}


@router.post("/sessions")
def create_session(req: CreateSessionRequest) -> Any:
    s = _get_inmem().create_session(req.model_dump())
    return asdict(s)


@router.get("/sessions")
def list_sessions(limit: int = 20) -> Any:
    return {"sessions": _get_inmem().list_sessions(limit)}


@router.get("/sessions/{session_id}")
def get_session(session_id: str) -> Any:
    s = _get_inmem().get_session(session_id)
    if not s:
        raise HTTPException(404, "Session not found")
    return s


@router.post("/sessions/{session_id}/end")
def end_session(session_id: str) -> Any:
    s = _get_inmem().end_session(session_id)
    if not s:
        raise HTTPException(404, "Session not found")
    return asdict(s)


@router.post("/rooms")
def create_room(req: CreateRoomRequest) -> Any:
    return _get_inmem().create_room(req.room_name)


@router.get("/rooms")
def list_rooms() -> Any:
    return {"rooms": _get_inmem().list_rooms()}


@router.post("/rooms/{room_id}/join")
def join_room(room_id: str, req: RoomActionRequest) -> Any:
    r = _get_inmem().join_room(room_id, req.session_id)
    if r is None:
        raise HTTPException(404, "Room not found")
    return r


@router.post("/rooms/{room_id}/leave")
def leave_room(room_id: str, req: RoomActionRequest) -> Any:
    r = _get_inmem().leave_room(room_id, req.session_id)
    if r is None:
        raise HTTPException(404, "Room not found")
    return r


@router.get("/rooms/{room_id}/state")
def room_state(room_id: str) -> Any:
    s = _get_inmem().get_room_state(room_id)
    if s is None:
        raise HTTPException(404, "Room not found")
    return s


@router.post("/sessions/{session_id}/hand-tracking")
def update_hand(session_id: str, req: TrackingRequest) -> Any:
    r = _get_inmem().update_hand_tracking(session_id, req.data)
    if not r:
        raise HTTPException(404, "Session not found")
    return r


@router.post("/sessions/{session_id}/eye-tracking")
def update_eye(session_id: str, req: TrackingRequest) -> Any:
    r = _get_inmem().update_eye_tracking(session_id, req.data)
    if not r:
        raise HTTPException(404, "Session not found")
    return r


@router.post("/sessions/{session_id}/biometrics")
def update_biometrics(session_id: str, req: TrackingRequest) -> Any:
    r = _get_inmem().update_biometrics(session_id, req.data)
    if not r:
        raise HTTPException(404, "Session not found")
    return r


@router.get("/sessions/{session_id}/audio-sources")
def get_audio_sources(session_id: str) -> Any:
    s = _get_inmem().get_audio_sources(session_id)
    if s is None:
        raise HTTPException(404, "Session not found")
    return {"sources": s}


@router.patch("/sessions/{session_id}/audio-sources/{source_id}")
def update_audio_source(session_id: str, source_id: str, req: AudioSourceUpdateRequest) -> Any:
    r = _get_inmem().update_audio_source(session_id, source_id, req.updates)
    if not r:
        raise HTTPException(404, "Session or source not found")
    return r
