# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Effectiveness
"""Effectiveness compatibility routes exposed under a logical module name.

A baseline holds heart-rate, HRV, stress, coherence and EEG band values, and a calculation
reads the session's measurements, so ``POST /baseline`` and ``POST /calculate`` need the
explicit ``PUR-BIOMETRIC`` choice and otherwise answer 403 ``privacy_choice_required``.
Withdrawing the choice drops the caller's baseline and scores
(:func:`fluctara.api.v1.effectiveness_compat.forget_effectiveness`).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.effectiveness_compat import (
    BaselineRequest,
    EffectivenessCalculateRequest,
    StoredBaseline,
    _get_effectiveness_service,
)
from fluctara.api.v1.privacy import require_biometric_choice

router = APIRouter(prefix="/api/v2/effectiveness", tags=["Objective Effectiveness"])


@router.get("/metrics")
def list_effectiveness_metrics() -> dict[str, Any]:
    """Return the static catalogue of objective-effectiveness metric definitions."""
    return {"metrics": _get_effectiveness_service().get_metric_definitions()}


@router.get("/levels")
def list_effectiveness_levels() -> dict[str, Any]:
    """Return the ordered score bands and metadata for effectiveness levels."""
    return {"levels": _get_effectiveness_service().get_effectiveness_levels()}


@router.get("/goals")
def list_session_goals() -> dict[str, Any]:
    """Return the selectable session goals used for metric weighting."""
    return {"goals": _get_effectiveness_service().get_goal_options()}


@router.post("/baseline")
def set_user_baseline(
    request: BaselineRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Store the caller's biometric baseline; needs the biometric choice."""
    require_biometric_choice(user_id)
    baseline = StoredBaseline(
        heart_rate_avg=request.heart_rate_avg,
        heart_rate_std=request.heart_rate_std,
        hrv_rmssd=request.hrv_rmssd,
        hrv_sdnn=request.hrv_sdnn,
        stress_index=request.stress_index,
        coherence_ratio=request.coherence_ratio,
        alpha_power=request.alpha_power,
        theta_power=request.theta_power,
        beta_power=request.beta_power,
        gamma_power=request.gamma_power,
        dominant_band=request.dominant_band,
    )
    _get_effectiveness_service().set_baseline(user_id, baseline)
    return {"success": True, "user_id": user_id, "baseline": baseline.to_dict()}


@router.get("/baseline/{path_user_id}")
def get_user_baseline(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's stored biometric baseline, ignoring the path user segment."""
    # The path segment is ignored; a caller only ever reads their own baseline.
    del path_user_id
    baseline = _get_effectiveness_service().get_baseline(user_id)
    if baseline is None:
        return {"user_id": user_id, "has_baseline": False, "baseline": None}
    return {"user_id": user_id, "has_baseline": True, "baseline": baseline.to_dict()}


@router.post("/calculate")
def calculate_effectiveness(
    request: EffectivenessCalculateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Score a session from its measurements; needs the biometric choice."""
    require_biometric_choice(user_id)
    score = _get_effectiveness_service().calculate_session_effectiveness(
        session_id=request.session_id,
        user_id=user_id,
        measurements=request.measurements,
        session_data=request.session_data,
        goal=request.goal,
    )
    return score.to_dict()


@router.get("/session/{session_id}")
def get_session_effectiveness(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's stored effectiveness score for ``session_id``."""
    # A caller only ever reads a score under their own (owner, session_id) key; a
    # foreign session_id is simply absent from their keyspace and 404s the same
    # as a missing one (no ownership oracle).
    score = _get_effectiveness_service().get_session_score(user_id, session_id)
    if score is None:
        raise HTTPException(status_code=404, detail="Session score not found")
    return score.to_dict()


@router.get("/statistics/{path_user_id}")
def get_effectiveness_statistics(
    path_user_id: str,
    limit: int = Query(default=10, ge=1, le=100),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return aggregate session effectiveness statistics and trend for the caller."""
    # The path segment is ignored; a caller only ever reads their own statistics.
    del path_user_id
    return _get_effectiveness_service().get_user_statistics(user_id, limit)
