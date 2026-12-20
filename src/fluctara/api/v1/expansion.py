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

Persistence
-----------
Expansion sessions are ORM-backed (``GenericStore``, engine ``"expansion"``):
every route resolves a request-scoped ``ExpansionSuite`` behind
``Depends(get_db)``, so a person's clinical run survives restarts. The former
module-global in-memory suite is gone.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, JsonValue
from sqlalchemy.orm import Session

from fluctara.api.v1.deps import ListLimit, get_current_user_id
from fluctara.db.deps import get_db
from fluctara.expansion.suite import ExpansionProtocol, ExpansionSuite

router = APIRouter(prefix="/api/v1/expansion", tags=["expansion"])


def _suite(db: Session = Depends(get_db)) -> ExpansionSuite:
    """Request-scoped ORM-backed clinical expansion suite."""
    return ExpansionSuite(db=db)


class SessionStartRequest(BaseModel):
    """Select a catalogue protocol and optional settings with finite JSON numbers."""

    model_config = ConfigDict(allow_inf_nan=False)
    protocol: ExpansionProtocol
    config: dict[str, JsonValue] | None = None


class ScoreRequest(BaseModel):
    """Report a numeric score from zero to ten inclusive. Fractions are accepted."""

    score: float = Field(strict=True, ge=0, le=10, allow_inf_nan=False)


@router.get("/protocols")
def list_protocols(suite: ExpansionSuite = Depends(_suite)) -> Any:
    """List the shared catalogue with protocol IDs, frequency bands and durations."""
    return {"protocols": suite.get_protocols()}


@router.get("/protocols/{protocol_id}")
def get_protocol(protocol_id: str, suite: ExpansionSuite = Depends(_suite)) -> Any:
    """Read one catalogue entry or return 404 for an unknown protocol ID."""
    p = suite.get_protocol(protocol_id)
    if not p:
        raise HTTPException(404, "Protocol not found")
    return p


@router.post("/protocols/{protocol_id}/params")
def audio_params(
    protocol_id: str,
    intensity: Annotated[float, Query(ge=0, le=1, allow_inf_nan=False)] = 0.5,
    suite: ExpansionSuite = Depends(_suite),
) -> Any:
    """Interpolate within the protocol band at intensity 0 to 1. Unknown IDs return an error."""
    return suite.generate_audio_params(protocol_id, intensity)


@router.post("/sessions/start")
def start_session(
    req: SessionStartRequest,
    user_id: str = Depends(get_current_user_id),
    suite: ExpansionSuite = Depends(_suite),
) -> Any:
    """Save a new session for the authenticated account with empty score histories."""
    s = suite.start_session(req.protocol.value, req.config, user_id=user_id)
    return asdict(s)


@router.post("/sessions/{session_id}/pain")
def record_pain(
    session_id: str,
    req: ScoreRequest,
    user_id: str = Depends(get_current_user_id),
    suite: ExpansionSuite = Depends(_suite),
) -> Any:
    """Append a pain score to an owned session and return its pain history."""
    r = suite.record_pain_score(session_id, req.score, user_id=user_id)
    if not r:
        raise HTTPException(404, "Session not found")
    return r


@router.post("/sessions/{session_id}/anxiety")
def record_anxiety(
    session_id: str,
    req: ScoreRequest,
    user_id: str = Depends(get_current_user_id),
    suite: ExpansionSuite = Depends(_suite),
) -> Any:
    """Append an anxiety score to an owned session and return its anxiety history."""
    r = suite.record_anxiety_score(session_id, req.score, user_id=user_id)
    if not r:
        raise HTTPException(404, "Session not found")
    return r


@router.post("/sessions/{session_id}/stop")
def stop_session(
    session_id: str,
    notes: str = "",
    user_id: str = Depends(get_current_user_id),
    suite: ExpansionSuite = Depends(_suite),
) -> Any:
    """Save the end time and outcome notes. Repeating this request replaces both."""
    s = suite.stop_session(session_id, notes, user_id=user_id)
    if not s:
        raise HTTPException(404, "Session not found")
    return asdict(s)


@router.get("/sessions/{session_id}")
def get_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    suite: ExpansionSuite = Depends(_suite),
) -> Any:
    """Read a saved session. Missing and foreign session IDs both return 404."""
    s = suite.get_session(session_id, user_id=user_id)
    if not s:
        raise HTTPException(404, "Session not found")
    return s


@router.get("/sessions")
def list_sessions(
    limit: ListLimit = 20,
    user_id: str = Depends(get_current_user_id),
    suite: ExpansionSuite = Depends(_suite),
) -> Any:
    """Return the caller's expansion sessions, up to ``limit`` (1–200)."""
    return {"sessions": suite.list_sessions(limit, user_id=user_id)}
