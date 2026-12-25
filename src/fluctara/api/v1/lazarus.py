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

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.coherencehealing.persistence import PersistedHealingSessions
from fluctara.coherencehealing.simulator import (
    CoherenceHealingSimulator,
    UnknownHealingTargetError,
    shared_engine,
    with_provenance,
)
from fluctara.db.deps import Session, get_db

router = APIRouter(prefix="/api/v1/lazarus", tags=["lazarus"])


def _get_engine() -> CoherenceHealingSimulator:
    """Return the healing engine shared with the other transport (see ``shared_engine``)."""
    return shared_engine()


def _persisted(db: Session = Depends(get_db)) -> PersistedHealingSessions:
    """Pair the shared simulator with the database session for this request."""
    return PersistedHealingSessions(_get_engine(), db)


class CreateSessionRequest(BaseModel):
    """Choose a simulator target from GET /targets or omit it for stress_reduction."""

    model_config = ConfigDict(extra="forbid")
    target: str = "stress_reduction"


class UpdateRequest(BaseModel):
    """Advance by dt seconds, omitting biometric_coherence for a sensor-free step."""

    dt: float = Field(0.01, ge=0.001, le=1.0)
    biometric_coherence: float = Field(0.0, ge=0.0, le=1.0)


@router.post("/sessions/start")
def start_session(
    req: CreateSessionRequest,
    user_id: str = Depends(get_current_user_id),
    svc: PersistedHealingSessions = Depends(_persisted),
) -> Any:
    """Start the selected simulation for this account, replacing its previous run."""
    try:
        session = svc.start(req.target, user_id)
    except UnknownHealingTargetError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from None
    return {
        "session_id": session.session_id,
        "target": session.target.value,
        "phi": session.phi,
    }


@router.post("/sessions/update")
def update_session(
    req: UpdateRequest,
    user_id: str = Depends(get_current_user_id),
    svc: PersistedHealingSessions = Depends(_persisted),
) -> Any:
    """Advance the caller's simulation; a sent coherence reading needs the biometric choice.

    The reading modulates the simulated state and is not kept itself.
    """
    if "biometric_coherence" in req.model_fields_set:
        require_biometric_choice(user_id)
    step = svc.update(req.dt, req.biometric_coherence, user_id)
    return with_provenance(step, manual="biometric_coherence" in req.model_fields_set)


@router.post("/sessions/stop")
def stop_session(
    user_id: str = Depends(get_current_user_id),
    svc: PersistedHealingSessions = Depends(_persisted),
) -> Any:
    """End the current simulation and return the final model values."""
    return svc.stop(user_id)


@router.get("/session")
def get_session(
    user_id: str = Depends(get_current_user_id),
    svc: PersistedHealingSessions = Depends(_persisted),
) -> Any:
    """Read the active simulation or report that the account has no active run."""
    s = svc.get(user_id)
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
    """List the simulation preset identifiers accepted by the start route."""
    from fluctara.coherencehealing.simulator import HealingTarget

    return {
        "targets": [t.value for t in HealingTarget],
        "evidence_class": "esoteric_tradition",
        "non_clinical_boundary": "Preset names are symbolic. Outputs are simulations.",
    }
