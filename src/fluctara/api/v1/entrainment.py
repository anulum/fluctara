# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Entrainment
"""FastAPI routes for the entrainment protocol engine."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v1/entrainment", tags=["entrainment"])

# Owner-namespaced entrainment sessions: user_id -> session_id -> engine. Keyed
# by the authenticated caller so one account cannot read (snapshot/target),
# advance (tick), pause/resume or stop+delete another account's live
# entrainment session. The session_id is client-chosen (default "default"), so
# before this the flat store let any caller reach another account's session by
# guessing the id — and every caller who omitted a session_id shared the one
# "default" engine. A session_id belonging to another user is indistinguishable
# from a missing one within the caller's own namespace.
_sessions: dict[str, dict[str, Any]] = {}


def _get_or_create_engine(user_id: str, session_id: str, protocol_id: str = "instant_calm") -> Any:
    bucket = _sessions.setdefault(user_id, {})
    if session_id in bucket:
        eng = bucket[session_id]
        if eng.protocol_id == protocol_id:
            return eng
    try:
        from fluctara.entrainment.engine import EntrainmentEngine

        eng = EntrainmentEngine(protocol_id)
        bucket[session_id] = eng
    except RuntimeError:
        return None
    return eng


def _get_engine(user_id: str, session_id: str) -> Any:
    return _sessions.get(user_id, {}).get(session_id)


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
def start_session(req: StartRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    try:
        eng = _get_or_create_engine(user_id, req.session_id, req.protocol_id)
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
def tick_session(req: SessionTickRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    eng = _get_engine(user_id, req.session_id)
    if eng is None:
        raise HTTPException(404, "No active session") from None
    eng.tick(req.dt_s)
    return {"session_id": req.session_id, "state": eng.state, "progress": eng.progress}


@router.get("/snapshot/{session_id}")
def get_snapshot(session_id: str = "default", user_id: str = Depends(get_current_user_id)) -> Any:
    eng = _get_engine(user_id, session_id)
    if eng is None:
        raise HTTPException(404, "No active session") from None
    snap = eng.snapshot()
    if snap is None:
        return {"session_id": session_id, "state": eng.state, "snapshot": None}
    return {"session_id": session_id, "state": eng.state, "snapshot": snap}


@router.get("/target/{session_id}")
def current_target(session_id: str = "default", user_id: str = Depends(get_current_user_id)) -> Any:
    eng = _get_engine(user_id, session_id)
    if eng is None:
        raise HTTPException(404, "No active session") from None
    target = eng.current_target()
    return {"session_id": session_id, "state": eng.state, "target": target}


@router.post("/pause/{session_id}")
def pause_session(session_id: str = "default", user_id: str = Depends(get_current_user_id)) -> Any:
    eng = _get_engine(user_id, session_id)
    if eng is None:
        raise HTTPException(404, "No active session") from None
    eng.pause()
    return {"session_id": session_id, "state": eng.state}


@router.post("/resume/{session_id}")
def resume_session(session_id: str = "default", user_id: str = Depends(get_current_user_id)) -> Any:
    eng = _get_engine(user_id, session_id)
    if eng is None:
        raise HTTPException(404, "No active session") from None
    eng.resume()
    return {"session_id": session_id, "state": eng.state}


@router.post("/stop/{session_id}")
def stop_session(session_id: str = "default", user_id: str = Depends(get_current_user_id)) -> Any:
    eng = _get_engine(user_id, session_id)
    if eng is None:
        raise HTTPException(404, "No active session") from None
    eng.stop()
    del _sessions[user_id][session_id]
    return {"session_id": session_id, "state": "stopped"}
