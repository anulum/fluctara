# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Monitor Compatibility
"""Standalone-compatible continuous monitoring routes."""

from __future__ import annotations

from typing import Any, NoReturn

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.intelligence.continuous_monitor_compat import (
    get_continuous_monitor_compat_service,
)

router = APIRouter(prefix="/api/v2/monitor", tags=["Continuous Monitor"])


class MonitorSessionRequest(BaseModel):
    sources: list[str]
    ccw_session_id: str | None = None


class BiometricSampleRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    session_id: str | None = None
    source: str = "manual"
    hrv_sdnn: float | None = None
    hrv_rmssd: float | None = None
    heart_rate: float | None = None
    stress_level: float | None = None
    coherence: float | None = None
    respiratory_rate: float | None = None


class BaselineRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    avg_hrv_sdnn: float = 50.0
    avg_hrv_rmssd: float = 40.0
    avg_heart_rate: float = 70.0
    avg_stress: float = 35.0
    hrv_std: float = 15.0
    hr_std: float = 10.0


class CalculateBaselineRequest(BaseModel):
    samples: list[dict[str, Any]] = Field(default_factory=list)


def _raise_monitor_error(exc: ValueError) -> NoReturn:
    message = str(exc)
    if message.startswith("Session not found"):
        raise HTTPException(status_code=404, detail=message) from None
    raise HTTPException(status_code=400, detail=message) from None


@router.get("/status")
def get_monitor_status() -> dict[str, Any]:
    return get_continuous_monitor_compat_service().status()


@router.post("/session/start")
def start_monitor_session(
    request: MonitorSessionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    try:
        return get_continuous_monitor_compat_service().start_session(
            user_id,
            request.sources,
            request.ccw_session_id,
        )
    except ValueError as exc:
        _raise_monitor_error(exc)


@router.post("/session/{session_id}/sample")
def add_biometric_sample(
    session_id: str,
    request: BiometricSampleRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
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
    except ValueError as exc:
        _raise_monitor_error(exc)


@router.get("/session/{session_id}/state")
def get_monitor_session_state(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    try:
        return get_continuous_monitor_compat_service().get_session_state(session_id, owner=user_id)
    except ValueError as exc:
        _raise_monitor_error(exc)


@router.post("/session/{session_id}/stop")
def stop_monitor_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    try:
        return get_continuous_monitor_compat_service().stop_session(session_id, owner=user_id)
    except ValueError as exc:
        _raise_monitor_error(exc)


@router.post("/baseline")
def set_baseline(
    request: BaselineRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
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
    # A user's monitoring baseline is private; serve the token user's own.
    del path_user_id
    return get_continuous_monitor_compat_service().get_baseline(user_id)


@router.post("/baseline/calculate")
def calculate_baseline(
    request: CalculateBaselineRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    return get_continuous_monitor_compat_service().calculate_baseline_from_history(
        user_id,
        request.samples,
    )


@router.post("/session/{session_id}/alert/{alert_id}/acknowledge")
def acknowledge_alert(
    session_id: str,
    alert_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    try:
        return get_continuous_monitor_compat_service().acknowledge_alert(
            session_id, alert_id, owner=user_id
        )
    except ValueError as exc:
        _raise_monitor_error(exc)
