# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ARSIS API
"""CCW Standalone-compatible ARSIS session-intelligence endpoints."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id

if TYPE_CHECKING:
    from fluctara.intelligence.arsis import ARSISService

router = APIRouter(tags=["arsis"])


def _lazy_service() -> ARSISService:
    from fluctara.intelligence.arsis import get_arsis_service

    return get_arsis_service()


class BiometricContext(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    hrv_rmssd: float | None = Field(None, description="HRV RMSSD in ms")
    hrv_sdnn: float | None = Field(None, description="HRV SDNN in ms")
    heart_rate: float | None = Field(None, description="Heart rate in BPM")
    stress_level: float | None = Field(None, ge=0, le=100, description="Stress level 0-100")
    recovery_score: float | None = Field(None, ge=0, le=100, description="Recovery score 0-100")
    sleep_quality: float | None = Field(None, ge=0, le=100, description="Sleep quality 0-100")
    body_battery: float | None = Field(None, ge=0, le=100, description="Body battery 0-100")


class RecommendationRequest(BaseModel):
    biometrics: BiometricContext | None = Field(None, description="Current biometric state")
    requested_goal: str | None = Field(None, description="Specific goal to optimise for")
    num_recommendations: int = Field(default=3, ge=1, le=10, description="Recommendation count")


class SessionRecordRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    goal: str = Field(..., description="Session goal")
    protocol: str = Field(..., description="Protocol used")
    duration_minutes: int = Field(..., ge=1, description="Session duration")
    frequency_hz: float = Field(..., gt=0, description="Primary frequency")
    completed: bool = Field(default=True, description="Whether the session completed")


class EffectivenessRequest(BaseModel):
    goal_or_protocol: str = Field(..., description="Goal or protocol name")
    score: float = Field(..., ge=0, le=1, description="Effectiveness score 0-1")


class PreferencesRequest(BaseModel):
    preferred_goals: list[str] | None = Field(None, description="Preferred goals")
    circadian_preferences: dict[str, Any] | None = Field(None, description="Circadian preferences")
    sensitivity_profile: dict[str, float] | None = Field(None, description="Sensitivity profile")


@router.get("/api/v1/arsis/status")
@router.get("/api/v2/arsis/status", include_in_schema=False)
def get_status() -> dict[str, Any]:
    return _lazy_service().status()


@router.post("/api/v1/arsis/recommendations")
@router.post("/api/v2/arsis/recommendations", include_in_schema=False)
def get_recommendations(
    request: RecommendationRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    biometrics = request.biometrics.model_dump() if request.biometrics else None
    return _lazy_service().get_recommendations(
        user_id=user_id,
        biometrics=biometrics,
        requested_goal=request.requested_goal,
        num_recommendations=request.num_recommendations,
    )


@router.post("/api/v1/arsis/session/record")
@router.post("/api/v2/arsis/session/record", include_in_schema=False)
def record_session(
    request: SessionRecordRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    return _lazy_service().record_session(
        user_id=user_id,
        goal=request.goal,
        protocol=request.protocol,
        duration_minutes=request.duration_minutes,
        frequency_hz=request.frequency_hz,
        completed=request.completed,
    )


@router.post("/api/v1/arsis/effectiveness")
@router.post("/api/v2/arsis/effectiveness", include_in_schema=False)
def record_effectiveness(
    request: EffectivenessRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    return _lazy_service().record_effectiveness(
        user_id=user_id,
        goal_or_protocol=request.goal_or_protocol,
        score=request.score,
    )


@router.post("/api/v1/arsis/preferences")
@router.post("/api/v2/arsis/preferences", include_in_schema=False)
def update_preferences(
    request: PreferencesRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    return _lazy_service().update_preferences(
        user_id=user_id,
        preferred_goals=request.preferred_goals,
        circadian_preferences=request.circadian_preferences,
        sensitivity_profile=request.sensitivity_profile,
    )


@router.get("/api/v1/arsis/user/{path_user_id}/stats")
@router.get("/api/v2/arsis/user/{path_user_id}/stats", include_in_schema=False)
def get_user_stats(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    # The path segment is ignored; a caller only ever reads their own stats.
    del path_user_id
    return _lazy_service().get_user_stats(user_id)


@router.get("/api/v1/arsis/goals")
@router.get("/api/v2/arsis/goals", include_in_schema=False)
def get_available_goals() -> dict[str, Any]:
    return _lazy_service().get_available_goals()


@router.get("/api/v1/arsis/protocols")
@router.get("/api/v2/arsis/protocols", include_in_schema=False)
def get_available_protocols() -> dict[str, Any]:
    return _lazy_service().get_available_protocols()
