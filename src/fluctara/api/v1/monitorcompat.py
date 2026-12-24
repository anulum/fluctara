# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Monitor Compatibility
"""Standalone-compatible continuous monitoring routes.

Request values are finite and inside physiological ranges (heart rate 20–300 bpm, SDNN and
RMSSD 0–1000 ms, stress and coherence 0–100, breathing 0–80 per minute); anything else is
refused with 422, so a baseline or sample cannot carry an undefined value into alert
thresholds. A request beyond a session or sample limit, or a sample for a completed session,
is refused with 409.

Heart rate, heart-rate variability, stress, coherence and breathing readings are biometric, so
starting a session, adding a sample and setting or calculating a baseline need the explicit
``PUR-BIOMETRIC`` choice and otherwise answer 403 ``privacy_choice_required``. Withdrawing the
choice drops the caller's sessions, samples and baseline
(:func:`fluctara.intelligence.continuous_monitor_compat.forget_monitor_readings`).
"""

from __future__ import annotations

from typing import Annotated, Any, Literal, NoReturn

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.intelligence.continuous_monitor_compat import (
    MonitorLimitError,
    SessionNotFoundError,
    get_continuous_monitor_compat_service,
)

SourceName = Literal["apple_watch", "garmin", "whoop", "eeg", "manual"]
HeartRate = Annotated[float, Field(ge=20.0, le=300.0)]
HeartRateVariability = Annotated[float, Field(ge=0.0, le=1000.0)]
Percentage = Annotated[float, Field(ge=0.0, le=100.0)]
BreathingRate = Annotated[float, Field(ge=0.0, le=80.0)]
#: Most historical samples one baseline calculation reads.
MAX_BASELINE_HISTORY = 10_000

router = APIRouter(prefix="/api/v2/monitor", tags=["Continuous Monitor"])


class MonitorSessionRequest(BaseModel):
    """Data sources and the optional linked CCW session of a new monitoring session."""

    sources: list[SourceName] = Field(min_length=1, max_length=5)
    ccw_session_id: str | None = Field(None, max_length=128)


class BiometricSampleRequest(BaseModel):
    """One biometric reading; absent values are derived where possible."""

    model_config = ConfigDict(allow_inf_nan=False)
    session_id: str | None = Field(None, max_length=128)
    source: SourceName = "manual"
    hrv_sdnn: HeartRateVariability | None = None
    hrv_rmssd: HeartRateVariability | None = None
    heart_rate: HeartRate | None = None
    stress_level: Percentage | None = None
    coherence: Percentage | None = None
    respiratory_rate: BreathingRate | None = None


class BaselineRequest(BaseModel):
    """A user's resting reference values."""

    model_config = ConfigDict(allow_inf_nan=False)
    avg_hrv_sdnn: HeartRateVariability = 50.0
    avg_hrv_rmssd: HeartRateVariability = 40.0
    avg_heart_rate: HeartRate = 70.0
    avg_stress: Percentage = 35.0
    hrv_std: HeartRateVariability = 15.0
    hr_std: Annotated[float, Field(ge=0.0, le=300.0)] = 10.0


class HistoricalSample(BaseModel):
    """One historical reading used to calculate a baseline; other fields are ignored."""

    model_config = ConfigDict(allow_inf_nan=False, extra="ignore")
    hrv_sdnn: HeartRateVariability | None = None
    heart_rate: HeartRate | None = None
    stress_level: Percentage | None = None


class CalculateBaselineRequest(BaseModel):
    """Historical readings from which to calculate a baseline."""

    samples: list[HistoricalSample] = Field(default_factory=list, max_length=MAX_BASELINE_HISTORY)


def _raise_monitor_error(exc: MonitorLimitError | SessionNotFoundError) -> NoReturn:
    """Map a limit to 409 and a session the caller does not own or that does not exist to 404."""
    status = 409 if isinstance(exc, MonitorLimitError) else 404
    raise HTTPException(status_code=status, detail=str(exc)) from None


def _require_biometric_choice(user_id: str) -> None:
    """Refuse monitoring readings without the explicit biometric choice.

    Monitoring sessions, samples and baselines hold heart-rate, heart-rate-variability,
    stress, coherence and breathing values (see :func:`require_biometric_choice`).
    """
    require_biometric_choice(user_id)


@router.get("/status")
def get_monitor_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return the caller's counts and the available monitoring features."""
    return get_continuous_monitor_compat_service().status(owner=user_id)


@router.post("/session/start")
def start_monitor_session(
    request: MonitorSessionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Start a monitoring session for the caller."""
    _require_biometric_choice(user_id)
    try:
        return get_continuous_monitor_compat_service().start_session(
            user_id,
            request.sources,
            request.ccw_session_id,
        )
    except (MonitorLimitError, SessionNotFoundError) as exc:
        _raise_monitor_error(exc)


@router.post("/session/{session_id}/sample")
def add_biometric_sample(
    session_id: str,
    request: BiometricSampleRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Add a reading to the caller's active session and return the alerts it raised."""
    _require_biometric_choice(user_id)
    try:
        return get_continuous_monitor_compat_service().add_sample(
            session_id,
            {
                "source": request.source,
                "hrv_sdnn": request.hrv_sdnn,
                "hrv_rmssd": request.hrv_rmssd,
                "heart_rate": request.heart_rate,
                "stress_level": request.stress_level,
                "coherence": request.coherence,
                "respiratory_rate": request.respiratory_rate,
            },
            owner=user_id,
        )
    except (MonitorLimitError, SessionNotFoundError) as exc:
        _raise_monitor_error(exc)


@router.get("/session/{session_id}/state")
def get_monitor_session_state(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's session with current metrics, trends and recent alerts."""
    try:
        return get_continuous_monitor_compat_service().get_session_state(session_id, owner=user_id)
    except (MonitorLimitError, SessionNotFoundError) as exc:
        _raise_monitor_error(exc)


@router.post("/session/{session_id}/stop")
def stop_monitor_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Complete the caller's session and return its summary."""
    try:
        return get_continuous_monitor_compat_service().stop_session(session_id, owner=user_id)
    except (MonitorLimitError, SessionNotFoundError) as exc:
        _raise_monitor_error(exc)


@router.post("/baseline")
def set_baseline(
    request: BaselineRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Store the caller's baseline and apply it to their sessions."""
    _require_biometric_choice(user_id)
    return get_continuous_monitor_compat_service().set_baseline(
        user_id,
        {
            "avg_hrv_sdnn": request.avg_hrv_sdnn,
            "avg_hrv_rmssd": request.avg_hrv_rmssd,
            "avg_heart_rate": request.avg_heart_rate,
            "avg_stress": request.avg_stress,
            "hrv_std": request.hrv_std,
            "hr_std": request.hr_std,
        },
    )


@router.get("/baseline/{path_user_id}")
def get_baseline(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return the caller's baseline; the path user is ignored."""
    # A user's monitoring baseline is private; serve the token user's own.
    del path_user_id
    return get_continuous_monitor_compat_service().get_baseline(user_id)


@router.post("/baseline/calculate")
def calculate_baseline(
    request: CalculateBaselineRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Calculate and store the caller's baseline from historical readings."""
    _require_biometric_choice(user_id)
    return get_continuous_monitor_compat_service().calculate_baseline_from_history(
        user_id,
        [sample.model_dump() for sample in request.samples],
    )


@router.post("/session/{session_id}/alert/{alert_id}/acknowledge")
def acknowledge_alert(
    session_id: str,
    alert_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Acknowledge an alert of the caller's session."""
    try:
        return get_continuous_monitor_compat_service().acknowledge_alert(
            session_id, alert_id, owner=user_id
        )
    except (MonitorLimitError, SessionNotFoundError) as exc:
        _raise_monitor_error(exc)
