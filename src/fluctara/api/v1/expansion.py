# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for clinical expansion protocols (pain, PTSD, addiction, etc.)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.db.deps import Session, get_db
from fluctara.expansion.engine import ExpansionEngine
from fluctara.expansion.orm_engine import ORMExpansionEngine

router = APIRouter(prefix="/api/v1/expansion", tags=["expansion"])


_inmem: ExpansionEngine | None = None


def _get_inmem() -> ExpansionEngine:
    global _inmem
    if _inmem is None:
        _inmem = ExpansionEngine()
    return _inmem


def _engine(db: Session = Depends(get_db)) -> ORMExpansionEngine:
    return ORMExpansionEngine(db=db)

    return _engine


class SessionStartRequest(BaseModel):
    protocol: str
    config: dict[str, Any] | None = None


class ScoreRequest(BaseModel):
    score: float = Field(..., ge=0, le=10)


@router.get("/protocols")
def list_protocols() -> Any:
    return {"protocols": _get_inmem().get_protocols()}


@router.get("/protocols/{protocol_id}")
def get_protocol(protocol_id: str) -> Any:
    p = _get_inmem().get_protocol(protocol_id)
    if not p:
        raise HTTPException(404, "Protocol not found")
    return p


@router.post("/protocols/{protocol_id}/params")
def audio_params(protocol_id: str, intensity: float = 0.5) -> Any:
    return _get_inmem().generate_audio_params(protocol_id, intensity)


@router.post("/sessions/start")
def start_session(req: SessionStartRequest) -> Any:
    s = _get_inmem().start_session(req.protocol, req.config)
    return asdict(s)


@router.post("/sessions/{session_id}/pain")
def record_pain(session_id: str, req: ScoreRequest) -> Any:
    r = _get_inmem().record_pain_score(session_id, req.score)
    if not r:
        raise HTTPException(404, "Session not found")
    return r


@router.post("/sessions/{session_id}/anxiety")
def record_anxiety(session_id: str, req: ScoreRequest) -> Any:
    r = _get_inmem().record_anxiety_score(session_id, req.score)
    if not r:
        raise HTTPException(404, "Session not found")
    return r


@router.post("/sessions/{session_id}/stop")
def stop_session(session_id: str, notes: str = "") -> Any:
    s = _get_inmem().stop_session(session_id, notes)
    if not s:
        raise HTTPException(404, "Session not found")
    return asdict(s)


@router.get("/sessions/{session_id}")
def get_session(session_id: str) -> Any:
    s = _get_inmem().get_session(session_id)
    if not s:
        raise HTTPException(404, "Session not found")
    return s


@router.get("/sessions")
def list_sessions(limit: int = 20) -> Any:
    return {"sessions": _get_inmem().list_sessions(limit)}
