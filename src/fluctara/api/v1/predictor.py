# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Predictor Compatibility
"""CCW Standalone predictor compatibility routes backed by ARSIS."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from fluctara.api.v1.arsis import (
    EffectivenessRequest,
    PreferencesRequest,
    RecommendationRequest,
    SessionRecordRequest,
    _lazy_service,
)
from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v2/predictor", tags=["predictor"])


@router.get("/status")
def get_predictor_status() -> dict[str, Any]:
    return _lazy_service().status()


@router.post("/recommend")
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


@router.post("/session/record")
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


@router.post("/effectiveness/record")
def record_effectiveness(
    request: EffectivenessRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    return _lazy_service().record_effectiveness(
        user_id=user_id,
        goal_or_protocol=request.goal_or_protocol,
        score=request.score,
    )


@router.put("/preferences")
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


@router.get("/user/{path_user_id}/stats")
def get_user_stats(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    # The path segment is ignored; a caller only ever reads their own stats.
    del path_user_id
    return _lazy_service().get_user_stats(user_id)


@router.get("/goals")
def get_available_goals() -> dict[str, Any]:
    return _lazy_service().get_available_goals()


@router.get("/protocols")
def get_available_protocols() -> dict[str, Any]:
    return _lazy_service().get_available_protocols()
