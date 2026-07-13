# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Lazarus
"""REST endpoints for the Lazarus healing protocol surface.

Lazarus Protocol is the public brand: the `/api/v1/lazarus` URL prefix,
tags and payload shapes are a frozen external contract. The
implementation lives in the content-named `fluctara.coherencehealing`
package (`CoherenceHealingSimulator`) — P2 rename 2026-07-13.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.coherencehealing.simulator import CoherenceHealingSimulator

router = APIRouter(prefix="/api/v1/lazarus", tags=["lazarus"])

_engine: CoherenceHealingSimulator | None = None


def _get_engine() -> CoherenceHealingSimulator:
    global _engine
    if _engine is None:
        _engine = CoherenceHealingSimulator()
    return _engine


class CreateSessionRequest(BaseModel):
    target: str = "stress_reduction"


class UpdateRequest(BaseModel):
    dt: float = Field(0.01, ge=0.001, le=1.0)
    biometric_coherence: float = Field(0.0, ge=0.0, le=1.0)


@router.post("/sessions/start")
def start_session(req: CreateSessionRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    engine = _get_engine()
    session = engine.create_session(req.target, owner=user_id)
    return {
        "session_id": session.session_id,
        "target": session.target.value,
        "phi": session.phi,
    }


@router.post("/sessions/update")
def update_session(req: UpdateRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    engine = _get_engine()
    return engine.update(req.dt, req.biometric_coherence, owner=user_id)


@router.post("/sessions/stop")
def stop_session(user_id: str = Depends(get_current_user_id)) -> Any:
    engine = _get_engine()
    return engine.end_session(owner=user_id)


@router.get("/session")
def get_session(user_id: str = Depends(get_current_user_id)) -> Any:
    engine = _get_engine()
    s = engine.session_of(user_id)
    if s is None:
        return {"active": False}
    return {
        "active": True,
        "session_id": s.session_id,
        "target": s.target.value,
        "phi": round(s.phi, 4),
        "theurgic_mode": s.theurgic_mode,
        "alpha_heal": round(s.alpha_heal, 3),
        "vibrana_strength": round(s.vibrana_strength, 3),
    }


@router.get("/targets")
def list_targets() -> Any:
    from fluctara.coherencehealing.simulator import HealingTarget

    return {"targets": [t.value for t in HealingTarget]}
