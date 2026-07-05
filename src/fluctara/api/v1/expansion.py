# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Expansion
"""REST endpoints for clinical expansion protocols (pain, PTSD, addiction, etc.).

Authorisation
-------------
An expansion session records a person's clinical protocol run — the pain and
anxiety scores logged during a pain-gate, PTSD-bilateral, addiction-recovery,
psychedelic-support, autism-sensory or Parkinson-gait session, plus the outcome
notes. Each session is private, owned by the authenticated user who started it
(owner bound from the bearer token), and every by-id read/mutation (score
logging, stop, fetch) and the session listing is confined to that owner: a
session belonging to another user is indistinguishable from a missing one
(constant 404, no existence oracle).

The protocol catalogue and the stateless audio-parameter calculator hold no
per-user data and are intentionally shared across callers.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.expansion.engine import ExpansionEngine

router = APIRouter(prefix="/api/v1/expansion", tags=["expansion"])


_inmem: ExpansionEngine | None = None


def _get_inmem() -> ExpansionEngine:
    global _inmem
    if _inmem is None:
        _inmem = ExpansionEngine()
    return _inmem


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
def start_session(
    req: SessionStartRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    s = _get_inmem().start_session(req.protocol, req.config, user_id=user_id)
    return asdict(s)


@router.post("/sessions/{session_id}/pain")
def record_pain(
    session_id: str,
    req: ScoreRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    r = _get_inmem().record_pain_score(session_id, req.score, user_id=user_id)
    if not r:
        raise HTTPException(404, "Session not found")
    return r


@router.post("/sessions/{session_id}/anxiety")
def record_anxiety(
    session_id: str,
    req: ScoreRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    r = _get_inmem().record_anxiety_score(session_id, req.score, user_id=user_id)
    if not r:
        raise HTTPException(404, "Session not found")
    return r


@router.post("/sessions/{session_id}/stop")
def stop_session(
    session_id: str,
    notes: str = "",
    user_id: str = Depends(get_current_user_id),
) -> Any:
    s = _get_inmem().stop_session(session_id, notes, user_id=user_id)
    if not s:
        raise HTTPException(404, "Session not found")
    return asdict(s)


@router.get("/sessions/{session_id}")
def get_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    s = _get_inmem().get_session(session_id, user_id=user_id)
    if not s:
        raise HTTPException(404, "Session not found")
    return s


@router.get("/sessions")
def list_sessions(
    limit: int = 20,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    return {"sessions": _get_inmem().list_sessions(limit, user_id=user_id)}
