# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Phase 14 Compatibility
"""CCW Standalone Phase 14 adaptive compatibility routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from fluctara.intelligence.adaptive import OptimizationGoal
from fluctara.intelligence.adaptive_compat import get_adaptive_service

router = APIRouter(prefix="/api/v2/phase14", tags=["phase14"])


class OptimizeRequest(BaseModel):
    user_id: str
    protocol_name: str
    goal: str = OptimizationGoal.MAXIMIZE_ENTRAINMENT.value


class GenerateProtocolRequest(BaseModel):
    user_id: str
    target_state: str
    duration_minutes: float = Field(gt=0)
    goal: str = OptimizationGoal.MAXIMIZE_ENTRAINMENT.value


class RecordSessionRequest(BaseModel):
    session_id: str
    user_id: str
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


@router.get("/adaptive/profile/{user_id}")
def get_user_profile(user_id: str) -> dict[str, Any]:
    return get_adaptive_service().get_profile_payload(user_id)


@router.get("/adaptive/insights/{user_id}")
def get_user_insights(user_id: str) -> dict[str, Any]:
    return get_adaptive_service().get_user_insights(user_id)


@router.post("/adaptive/optimize")
def optimize_protocol(request: OptimizeRequest) -> dict[str, Any]:
    return get_adaptive_service().optimize_protocol(
        user_id=request.user_id,
        protocol_name=request.protocol_name,
        goal=_goal(request.goal),
    )


@router.post("/adaptive/generate")
def generate_custom_protocol(request: GenerateProtocolRequest) -> dict[str, Any]:
    return get_adaptive_service().generate_custom_protocol(
        user_id=request.user_id,
        target_state=request.target_state,
        duration_minutes=request.duration_minutes,
        goal=_goal(request.goal),
    )


@router.get("/adaptive/recommend/{user_id}")
def recommend_modalities(
    user_id: str, target_state: str = "alpha", max_modalities: int = 4
) -> dict[str, Any]:
    return {
        "recommendations": get_adaptive_service().recommend_modalities(
            user_id=user_id,
            target_state=target_state,
            max_modalities=max_modalities,
        )
    }


@router.post("/adaptive/record-session")
def record_session(request: RecordSessionRequest) -> dict[str, Any]:
    return get_adaptive_service().record_session(**request.model_dump())


@router.get("/adaptive/export/{user_id}")
def export_profile(user_id: str) -> dict[str, Any]:
    return get_adaptive_service().export_profile(user_id)


@router.post("/adaptive/import")
def import_profile(data: dict[str, Any]) -> dict[str, bool]:
    return {"success": get_adaptive_service().import_profile(data)}
