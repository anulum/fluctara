# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""FastAPI routes for the entrainment protocol engine."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v1/entrainment", tags=["entrainment"])

_sessions: dict[str, object] = {}


def _get_or_create_engine(session_id: str, protocol_id: str = "instant_calm") -> Any:
    if session_id in _sessions:
        eng = _sessions[session_id]
        if eng.protocol_id == protocol_id:
            return eng
    try:
        from fluctara.entrainment.engine import EntrainmentEngine

        eng = EntrainmentEngine(protocol_id)
        _sessions[session_id] = eng
    except RuntimeError:
        return None
    return eng


def _get_engine(session_id: str) -> Any:
    return _sessions.get(session_id)


class StartRequest(BaseModel):
    protocol_id: str = Field("instant_calm")
    session_id: str = Field("default")


class SessionTickRequest(BaseModel):
    session_id: str = Field("default")
    dt_s: float = Field(..., gt=0.0, le=3600.0)


class ClassifyRequest(BaseModel):
    hz: float = Field(..., ge=0.0, le=200.0)


@router.get("/protocols")
def list_protocols() -> Any:
    try:
        from fluctara.entrainment.engine import list_protocols as _lp

        return {"protocols": _lp()}
    except RuntimeError:
        raise HTTPException(503, "Rust engine not available") from None


@router.get("/bands")
def brainwave_bands() -> Any:
    try:
        from fluctara.entrainment.engine import brainwave_bands as _bb

        return {"bands": _bb()}
    except RuntimeError:
        raise HTTPException(503, "Rust engine not available") from None


@router.post("/classify")
def classify_frequency(req: ClassifyRequest) -> Any:
    try:
        from fluctara.entrainment.engine import classify_frequency as _cf

        band = _cf(req.hz)
        return {"hz": req.hz, "band": band}
    except RuntimeError:
        raise HTTPException(503, "Rust engine not available") from None


@router.post("/start")
def start_session(req: StartRequest) -> Any:
    try:
        eng = _get_or_create_engine(req.session_id, req.protocol_id)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(400, str(exc)) from None
    if eng is None:
        raise HTTPException(503, "Rust engine not available") from None
    eng.start()
    return {
        "session_id": req.session_id,
        "state": eng.state,
        "protocol_id": eng.protocol_id,
        "name": eng.name,
        "category": eng.category,
        "phases": eng.phase_count,
        "duration_s": eng.duration_s,
    }


@router.post("/tick")
def tick_session(req: SessionTickRequest) -> Any:
    eng = _get_engine(req.session_id)
    if eng is None:
        raise HTTPException(404, "No active session") from None
    eng.tick(req.dt_s)
    return {"session_id": req.session_id, "state": eng.state, "progress": eng.progress}


@router.get("/snapshot/{session_id}")
def get_snapshot(session_id: str = "default") -> Any:
    eng = _get_engine(session_id)
    if eng is None:
        raise HTTPException(404, "No active session") from None
    snap = eng.snapshot()
    if snap is None:
        return {"session_id": session_id, "state": eng.state, "snapshot": None}
    return {"session_id": session_id, "state": eng.state, "snapshot": snap}


@router.get("/target/{session_id}")
def current_target(session_id: str = "default") -> Any:
    eng = _get_engine(session_id)
    if eng is None:
        raise HTTPException(404, "No active session") from None
    target = eng.current_target()
    return {"session_id": session_id, "state": eng.state, "target": target}


@router.post("/pause/{session_id}")
def pause_session(session_id: str = "default") -> Any:
    eng = _get_engine(session_id)
    if eng is None:
        raise HTTPException(404, "No active session") from None
    eng.pause()
    return {"session_id": session_id, "state": eng.state}


@router.post("/resume/{session_id}")
def resume_session(session_id: str = "default") -> Any:
    eng = _get_engine(session_id)
    if eng is None:
        raise HTTPException(404, "No active session") from None
    eng.resume()
    return {"session_id": session_id, "state": eng.state}


@router.post("/stop/{session_id}")
def stop_session(session_id: str = "default") -> Any:
    eng = _get_engine(session_id)
    if eng is None:
        raise HTTPException(404, "No active session") from None
    eng.stop()
    del _sessions[session_id]
    return {"session_id": session_id, "state": "stopped"}
