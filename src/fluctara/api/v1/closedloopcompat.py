# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-Loop Compatibility
"""Standalone-compatible closed-loop routes.

Heart rate, heart-rate variability, coherence, breathing, EEG band, skin, temperature and
glucose readings are biometric, so starting a loop and ingesting a sample need the explicit
``PUR-BIOMETRIC`` choice and otherwise answer 403 ``privacy_choice_required``. Withdrawing the
choice drops the caller's loop with its baseline and signature history
(:func:`fluctara.closedloop.compat.forget_closed_loop`).
"""

from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict

from fluctara.api.v1.deps import ListLimit, get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.closedloop.compat import (
    BiometricSample,
    EntrainmentParameters,
    create_closedloop_compat_orchestrator,
    get_closedloop_compat_orchestrator,
)

router = APIRouter(prefix="/api/v2/closedloop", tags=["Closed Loop"])


class StartLoopRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    aggressiveness: float = 0.5
    initial_frequency: float = 10.0
    initial_amplitude: float = 0.7
    verification_enabled: bool = True


class BiometricInput(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    heart_rate: float | None = None
    hrv_rmssd: float | None = None
    hrv_sdnn: float | None = None
    coherence: float | None = None
    respiratory_rate: float | None = None
    eeg_alpha: float | None = None
    eeg_theta: float | None = None
    eeg_gamma: float | None = None
    eeg_beta: float | None = None
    eda: float | None = None
    temperature: float | None = None
    blood_glucose: float | None = None
    source_device: str = "api"
    quality_score: float = 1.0


def _require_biometric_choice(user_id: str) -> None:
    """Refuse a biometric loop without the explicit biometric choice.

    A loop calibrates on and adapts to the caller's readings (see
    :func:`require_biometric_choice`).
    """
    require_biometric_choice(user_id)


@router.post("/start")
def start_loop(
    request: StartLoopRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Start the caller's loop in calibration; it needs the biometric choice."""
    _require_biometric_choice(user_id)
    orchestrator = create_closedloop_compat_orchestrator(
        aggressiveness=request.aggressiveness,
        verification_enabled=request.verification_enabled,
        owner=user_id,
    )
    parameters = EntrainmentParameters(
        primary_frequency=request.initial_frequency,
        amplitude=request.initial_amplitude,
    )
    success = orchestrator.start(parameters)
    return {
        "success": success,
        "state": orchestrator.state.value,
        "message": ("Calibration phase started. Send 30 biometric samples to establish baseline."),
    }


@router.post("/stop")
def stop_loop(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    orchestrator = get_closedloop_compat_orchestrator(user_id)
    orchestrator.stop()
    return {"success": True, "metrics": orchestrator.get_metrics()}


@router.post("/ingest")
def ingest_biometric(
    data: BiometricInput,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Feed one reading to the caller's loop; it needs the biometric choice."""
    _require_biometric_choice(user_id)
    orchestrator = get_closedloop_compat_orchestrator(user_id)
    sample = BiometricSample(
        timestamp=time.time(),
        heart_rate=data.heart_rate,
        hrv_rmssd=data.hrv_rmssd,
        hrv_sdnn=data.hrv_sdnn,
        coherence=data.coherence,
        respiratory_rate=data.respiratory_rate,
        eeg_alpha=data.eeg_alpha,
        eeg_theta=data.eeg_theta,
        eeg_gamma=data.eeg_gamma,
        eeg_beta=data.eeg_beta,
        eda=data.eda,
        temperature=data.temperature,
        blood_glucose=data.blood_glucose,
        source_device=data.source_device,
        quality_score=data.quality_score,
    )
    orchestrator.ingest_biometric(sample)
    return orchestrator.status_payload()


@router.get("/status")
def get_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    return get_closedloop_compat_orchestrator(user_id).status_payload()


@router.get("/parameters")
def get_parameters(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    return get_closedloop_compat_orchestrator(user_id).get_current_parameters()


@router.post("/aggressiveness/{value}")
def set_aggressiveness(
    value: float,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    if value < 0.1 or value > 1.0:
        raise HTTPException(status_code=400, detail="Value must be between 0.1 and 1.0")
    orchestrator = get_closedloop_compat_orchestrator(user_id)
    orchestrator.set_aggressiveness(value)
    return {"aggressiveness": orchestrator.aggressiveness}


@router.get("/history/adaptations")
def get_adaptation_history(
    limit: ListLimit = 20,
    user_id: str = Depends(get_current_user_id),
) -> list[dict[str, Any]]:
    """The caller's latest closed-loop adaptations, up to ``limit`` (1–200)."""
    return get_closedloop_compat_orchestrator(user_id).get_adaptation_history(limit)


@router.get("/history/signatures")
def get_signature_history(
    limit: ListLimit = 60,
    user_id: str = Depends(get_current_user_id),
) -> list[dict[str, Any]]:
    """The caller's latest closed-loop signatures, up to ``limit`` (1–200)."""
    return get_closedloop_compat_orchestrator(user_id).get_signature_history(limit)


@router.get("/rules")
def get_rules(user_id: str = Depends(get_current_user_id)) -> list[dict[str, Any]]:
    return get_closedloop_compat_orchestrator(user_id).get_rules()
