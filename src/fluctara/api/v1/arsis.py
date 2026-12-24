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
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.platform.account_time import account_time_zone

if TYPE_CHECKING:
    from fluctara.intelligence.arsis import ARSISService

router = APIRouter(tags=["arsis"])


def _lazy_service() -> ARSISService:
    from fluctara.intelligence.arsis import get_arsis_service

    return get_arsis_service()


class BiometricContext(BaseModel):
    """Caller-supplied context; omitted fields remain unknown, not measured defaults.

    Attributes
    ----------
    model_config
        Pydantic validation settings for the request.
    hrv_rmssd : float | None
        Caller-supplied RMSSD in ms; None means absent.
    hrv_sdnn : float | None
        Caller-supplied SDNN in ms; None means absent.
    heart_rate : float | None
        Caller-supplied heart rate in BPM; None means absent.
    stress_level : float | None
        Caller-supplied 0–100 stress context; None means absent.
    recovery_score : float | None
        Caller-supplied 0–100 recovery context; None means absent.
    sleep_quality : float | None
        Caller-supplied 0–100 sleep-quality context; None means absent.
    body_battery : float | None
        Caller-supplied 0–100 battery context; None means absent.
    """

    model_config = ConfigDict(allow_inf_nan=False)
    hrv_rmssd: float | None = Field(None, description="HRV RMSSD in ms")
    hrv_sdnn: float | None = Field(None, description="HRV SDNN in ms")
    heart_rate: float | None = Field(None, description="Heart rate in BPM")
    stress_level: float | None = Field(None, ge=0, le=100, description="Stress level 0-100")
    recovery_score: float | None = Field(None, ge=0, le=100, description="Recovery score 0-100")
    sleep_quality: float | None = Field(None, ge=0, le=100, description="Sleep quality 0-100")
    body_battery: float | None = Field(None, ge=0, le=100, description="Body battery 0-100")


class RecommendationRequest(BaseModel):
    """Select editorial suggestions from optional context and a requested goal.

    Attributes
    ----------
    biometrics : BiometricContext | None
        Optional caller-supplied BiometricContext; no device qualification is inferred.
    requested_goal : str | None
        Existing goal or alias to prioritise; unknown names fall through to editorial
        selection.
    num_recommendations : int
        Requested count, validated from 1 to 10.
    """

    biometrics: BiometricContext | None = Field(None, description="Current biometric state")
    requested_goal: str | None = Field(None, description="Specific goal to optimise for")
    num_recommendations: int = Field(default=3, ge=1, le=10, description="Recommendation count")


class SessionRecordRequest(BaseModel):
    """Report session metadata without an EVS or HRV measurement.

    Attributes
    ----------
    model_config
        Pydantic validation settings for the request.
    goal : str
        Declared editorial goal; no clinical benefit is promised.
    protocol : str
        Caller-reported protocol label, retained without asserting actual delivery.
    duration_minutes : int
        Declared duration in minutes, not proof of completed playback.
    frequency_hz : float
        Declared frequency in Hz, not an observed delivered frequency.
    completed : bool
        Reported completion flag; it does not imply a physiological outcome.
    """

    model_config = ConfigDict(allow_inf_nan=False)
    goal: str = Field(..., description="Session goal")
    protocol: str = Field(..., description="Protocol used")
    duration_minutes: int = Field(..., ge=1, description="Session duration")
    frequency_hz: float = Field(..., gt=0, description="Primary frequency")
    completed: bool = Field(default=True, description="Whether the session completed")


class EffectivenessRequest(BaseModel):
    """Supply a subjective user rating from zero to one.

    Attributes
    ----------
    goal_or_protocol : str
        Goal alias or protocol key whose source-specific score series is updated.
    score : float
        Finite subjective user rating on 0–1; HTTP clients cannot select its source.
    """

    goal_or_protocol: str = Field(..., description="Goal or protocol name")
    score: float = Field(..., ge=0, le=1, description="Subjective user rating 0-1")


class PreferencesRequest(BaseModel):
    """Store editorial goal and scheduling preferences for the authenticated owner.

    Attributes
    ----------
    model_config
        Pydantic validation settings for the request.
    preferred_goals : list[str] | None
        Ordered goal aliases. None leaves the list unchanged; supplied unknown aliases are
        removed.
    circadian_preferences : dict[str, Any] | None
        Scheduling keys such as morning_goal. Updates merge into stored preferences.
    sensitivity_profile : dict[str, float] | None
        Caller-defined scalar preferences, stored by key without physiological
        interpretation.
    """

    model_config = ConfigDict(allow_inf_nan=False)
    preferred_goals: list[str] | None = Field(None, description="Preferred goals")
    circadian_preferences: dict[str, Any] | None = Field(None, description="Circadian preferences")
    sensitivity_profile: dict[str, float] | None = Field(None, description="Sensitivity profile")


@router.get("/api/v1/arsis/status")
@router.get("/api/v2/arsis/status", include_in_schema=False)
def get_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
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


@router.post("/api/v1/arsis/recommendations")
@router.post("/api/v2/arsis/recommendations", include_in_schema=False)
def get_recommendations(
    request: RecommendationRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return editorial ranks and null clinical predictions for the caller.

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
        unknown. A context that supplies any value (heart, HRV, stress, recovery, sleep or
        body battery) needs the explicit ``PUR-BIOMETRIC`` choice; an empty one needs none.
        Time-of-day choices use the account's time zone (UTC until one is set), named in
        ``time_zone`` with the ``local_time`` used.
    """
    biometrics = request.biometrics.model_dump() if request.biometrics else None
    if biometrics is not None and any(value is not None for value in biometrics.values()):
        require_biometric_choice(user_id)
    return _lazy_service().get_recommendations(
        user_id=user_id,
        biometrics=biometrics,
        requested_goal=request.requested_goal,
        num_recommendations=request.num_recommendations,
        time_zone=account_time_zone(user_id),
    )


@router.post("/api/v1/arsis/session/record")
@router.post("/api/v2/arsis/session/record", include_in_schema=False)
def record_session(
    request: SessionRecordRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Persist the caller's metadata without creating a clinical outcome.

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


@router.post("/api/v1/arsis/effectiveness")
@router.post("/api/v2/arsis/effectiveness", include_in_schema=False)
def record_effectiveness(
    request: EffectivenessRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Record the caller's subjective rating; clients cannot choose measurement provenance.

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


@router.get("/api/v1/arsis/preferences")
@router.get("/api/v2/arsis/preferences", include_in_schema=False)
def get_preferences(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Read the authenticated owner's preferences without recording an update.

    Parameters
    ----------
    user_id : str
        Owner obtained from the authenticated session, never supplied request data.

    Returns
    -------
    dict[str, Any]
        Independent goal, scheduling and scalar-preference snapshot. An account
        without saved preferences has empty collections rather than invented values.
    """
    return _lazy_service().get_preferences(user_id)


@router.post("/api/v1/arsis/preferences")
@router.post("/api/v2/arsis/preferences", include_in_schema=False)
def update_preferences(
    request: PreferencesRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Store the authenticated caller's editorial preferences.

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


@router.get("/api/v1/arsis/user/{path_user_id}/stats")
@router.get("/api/v2/arsis/user/{path_user_id}/stats", include_in_schema=False)
def get_user_stats(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    # The path segment is ignored; a caller only ever reads their own stats.
    """Return caller-owned metadata counts and separate score-source summaries.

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


@router.get("/api/v1/arsis/goals")
@router.get("/api/v2/arsis/goals", include_in_schema=False)
def get_available_goals() -> dict[str, Any]:
    """List goal labels without predicted clinical benefits.

    Returns
    -------
    dict[str, Any]
        goals list with stable ids, names and editorial descriptions, without
        clinical-benefit promises.
    """
    return _lazy_service().get_available_goals()


@router.get("/api/v1/arsis/protocols")
@router.get("/api/v2/arsis/protocols", include_in_schema=False)
def get_available_protocols() -> dict[str, Any]:
    """List declared frequencies and editorial protocol metadata.

    Returns
    -------
    dict[str, Any]
        protocols list with declared Hz/minute controls and editorial tags; no actual
        delivery is asserted.
    """
    return _lazy_service().get_available_protocols()
