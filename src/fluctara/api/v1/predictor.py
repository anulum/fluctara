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
from fluctara.api.v1.privacy import require_biometric_choice

router = APIRouter(prefix="/api/v2/predictor", tags=["predictor"])


@router.get("/status")
def get_predictor_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Report ARSIS availability and the caller's loaded profile counts.

    Parameters
    ----------
    user_id : str
        Account from the authenticated request.

    Returns
    -------
    dict[str, Any]
        Service readiness, catalogue sizes and the caller's cached profile and session counts.
    """
    return _lazy_service().status(owner=user_id)


@router.post("/recommend")
def get_recommendations(
    request: RecommendationRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the same editorial ranks and unknown predictions as the ARSIS API.

    Parameters
    ----------
    request : RecommendationRequest
        Optional context, requested goal and validated suggestion count.
    user_id : str
        Authenticated account selected by the dependency; request/path data cannot replace
        it.

    Returns
    -------
    dict[str, Any]
        Ranked editorial controls and reasons. confidence_kind is editorial_rank;
        readiness_score and expected_effectiveness are None. Missing context remains
        unknown. A supplied biometric context needs the biometric choice.
    """
    if request.biometrics is not None:
        require_biometric_choice(user_id)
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
    """Record caller-owned session metadata without fabricating clinical outcomes.

    Parameters
    ----------
    request : SessionRecordRequest
        Reported goal/protocol, positive duration in minutes and frequency in Hz, plus
        completion flag.
    user_id : str
        Authenticated account selected by the dependency; request/path data cannot replace
        it.

    Returns
    -------
    dict[str, Any]
        Recorded metadata with generated session_id and observation_source=session_metadata.
        The clinical outcome store is untouched.
    """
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
    """Record a subjective caller rating through the predictor compatibility alias.

    Parameters
    ----------
    request : EffectivenessRequest
        Validated subjective rating on 0–1, with its goal/protocol key where that model
        exposes one.
    user_id : str
        Authenticated account selected by the dependency; request/path data cannot replace
        it.

    Returns
    -------
    dict[str, Any]
        Source-labelled score, original reference, count and mean for this key and source. A
        failed SQL save propagates before cache publication.
    """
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
    """Persist the caller's editorial preferences through the predictor alias.

    Parameters
    ----------
    request : PreferencesRequest
        Optional goal list, scheduling map and sensitivity preferences; omitted fields
        remain unchanged.
    user_id : str
        Authenticated account selected by the dependency; request/path data cannot replace
        it.

    Returns
    -------
    dict[str, Any]
        Updated owner preferences after durable save; None inputs preserve existing fields.
    """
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
    """Read the caller's separate score-source summaries, ignoring the path identity.

    Parameters
    ----------
    path_user_id : str
        Compatibility path segment, ignored in favour of the authenticated owner.
    user_id : str
        Authenticated account selected by the dependency; request/path data cannot replace
        it.

    Returns
    -------
    dict[str, Any]
        Metadata counts, distributions and separate user_rating/session_evs/legacy_unknown
        summaries. Empty source means are None; average_effectiveness aliases only sourced
        user ratings.
    """
    del path_user_id
    return _lazy_service().get_user_stats(user_id)


@router.get("/goals")
def get_available_goals() -> dict[str, Any]:
    """List the same editorial goal labels as ARSIS.

    Returns
    -------
    dict[str, Any]
        goals list with stable ids, names and editorial descriptions, without
        clinical-benefit promises.
    """
    return _lazy_service().get_available_goals()


@router.get("/protocols")
def get_available_protocols() -> dict[str, Any]:
    """List the same declared protocol catalogue as ARSIS.

    Returns
    -------
    dict[str, Any]
        protocols list with declared Hz/minute controls and editorial tags; no actual
        delivery is asserted.
    """
    return _lazy_service().get_available_protocols()
