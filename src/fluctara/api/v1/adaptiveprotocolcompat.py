# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Adaptive Protocol Standalone Compatibility
"""Standalone-compatible adaptive protocol optimisation routes.

Exposes the adaptive protocol family — profile and insights retrieval,
protocol optimisation and custom generation, modality recommendation,
session recording, and profile export/import — used by the CCW standalone
client. The ``/api/v2/phase14`` URL prefix is retained as the client's
published API epoch; the module name describes the routed capability.

State is served through
:class:`~fluctara.intelligence.adaptive_persistence.PersistedAdaptive`
(persistence import deferred inside ``_persisted`` so importing this route
does not pull in the DB layer — contract covered by
``tests/unit/test_startup.py::test_adaptiveprotocolcompat_defers_db``), so a
user's learned profile, session history, and optimiser observations survive a
restart. Identity comes from the bearer token on every route, including
import — a body/path user_id cannot target another account.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.intelligence.adaptive import OptimizationGoal
from fluctara.intelligence.adaptive_compat import get_adaptive_service

if TYPE_CHECKING:
    from fluctara.intelligence.adaptive_persistence import PersistedAdaptive

router = APIRouter(prefix="/api/v2/phase14", tags=["phase14"])


def _persisted(db: Session = Depends(get_db)) -> PersistedAdaptive:
    """Store-backed adaptive-compat lifecycle for this request (persistence
    import deferred so importing this route does not pull in the DB layer)."""
    from fluctara.intelligence.adaptive_persistence import PersistedAdaptive

    return PersistedAdaptive(get_adaptive_service(), db)


class OptimizeRequest(BaseModel):
    protocol_name: str
    goal: str = OptimizationGoal.MAXIMIZE_ENTRAINMENT.value


class GenerateProtocolRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    target_state: str
    duration_minutes: float = Field(gt=0)
    goal: str = OptimizationGoal.MAXIMIZE_ENTRAINMENT.value


class RecordSessionRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    session_id: str
    protocol_name: str
    duration_seconds: float = Field(gt=0)
    phases_completed: int = Field(ge=0)
    total_phases: int = Field(gt=0)
    peak_entrainment: float
    average_entrainment: float
    final_entrainment: float
    peak_coherence: float
    average_coherence: float
    modality_scores: dict[str, float]
    user_rating: float | None = None
    user_comfort: float | None = None
    parameters: dict[str, Any] = Field(default_factory=dict)


def _goal(name: str) -> OptimizationGoal:
    return OptimizationGoal(name)


@router.get("/adaptive/profile/{path_user_id}")
def get_user_profile(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    svc: PersistedAdaptive = Depends(_persisted),
) -> dict[str, Any]:
    del path_user_id
    return svc.get_profile_payload(user_id)


@router.get("/adaptive/insights/{path_user_id}")
def get_user_insights(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    svc: PersistedAdaptive = Depends(_persisted),
) -> dict[str, Any]:
    del path_user_id
    return svc.get_user_insights(user_id)


@router.post("/adaptive/optimize")
def optimize_protocol(
    request: OptimizeRequest,
    user_id: str = Depends(get_current_user_id),
    svc: PersistedAdaptive = Depends(_persisted),
) -> dict[str, Any]:
    return svc.optimize_protocol(
        user_id=user_id,
        protocol_name=request.protocol_name,
        goal=_goal(request.goal),
    )


@router.post("/adaptive/generate")
def generate_custom_protocol(
    request: GenerateProtocolRequest,
    user_id: str = Depends(get_current_user_id),
    svc: PersistedAdaptive = Depends(_persisted),
) -> dict[str, Any]:
    return svc.generate_custom_protocol(
        user_id=user_id,
        target_state=request.target_state,
        duration_minutes=request.duration_minutes,
        goal=_goal(request.goal),
    )


@router.get("/adaptive/recommend/{path_user_id}")
def recommend_modalities(
    path_user_id: str,
    target_state: str = "alpha",
    max_modalities: int = 4,
    user_id: str = Depends(get_current_user_id),
    svc: PersistedAdaptive = Depends(_persisted),
) -> dict[str, Any]:
    del path_user_id
    return {
        "recommendations": svc.recommend_modalities(
            user_id=user_id,
            target_state=target_state,
            max_modalities=max_modalities,
        )
    }


@router.post("/adaptive/record-session")
def record_session(
    request: RecordSessionRequest,
    user_id: str = Depends(get_current_user_id),
    svc: PersistedAdaptive = Depends(_persisted),
) -> dict[str, Any]:
    return svc.record_session(user_id=user_id, **request.model_dump())


@router.get("/adaptive/export/{path_user_id}")
def export_profile(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
    svc: PersistedAdaptive = Depends(_persisted),
) -> dict[str, Any]:
    del path_user_id
    return svc.export_profile(user_id)


@router.post("/adaptive/import")
def import_profile(
    data: dict[str, Any],
    user_id: str = Depends(get_current_user_id),
    svc: PersistedAdaptive = Depends(_persisted),
) -> dict[str, bool]:
    # The import lands on the token identity; a payload user_id cannot select
    # the target account (previously it did — an authenticated caller could
    # overwrite any user's learned profile by naming them in the payload).
    return {"success": svc.import_profile(data, owner=user_id)}
