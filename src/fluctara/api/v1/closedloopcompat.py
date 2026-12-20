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

import sys
import time
from typing import Annotated, Any, Self

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, model_validator

from fluctara.api.v1.deps import ListLimit, get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.closedloop.compat import (
    BiometricSample,
    EntrainmentParameters,
    create_closedloop_compat_orchestrator,
    get_closedloop_compat_orchestrator,
)

router = APIRouter(prefix="/api/v2/closedloop", tags=["Closed Loop"])


# Leave headroom for summing all 300 samples in the compatibility buffer.
_NonnegativeReading = Annotated[float, Field(ge=0, le=sys.float_info.max / 512)]


class StartLoopRequest(BaseModel):
    """Replace the loop using the same ranges as subsequent parameter adjustments."""

    model_config = ConfigDict(allow_inf_nan=False, strict=True, extra="forbid")
    aggressiveness: float = Field(default=0.5, ge=0.1, le=1)
    initial_frequency: float = Field(
        default=10.0, ge=0.1, le=100, description="Primary frequency in Hz"
    )
    initial_amplitude: float = Field(default=0.7, ge=0.1, le=1)
    verification_enabled: bool = True


class BiometricInput(BaseModel):
    """Supply at least one non-null reading. Device and quality alone are metadata."""

    model_config = ConfigDict(
        allow_inf_nan=False, strict=True, extra="forbid", str_strip_whitespace=True
    )
    heart_rate: _NonnegativeReading | None = None
    hrv_rmssd: _NonnegativeReading | None = None
    hrv_sdnn: _NonnegativeReading | None = None
    coherence: float | None = Field(default=None, ge=0, le=1)
    respiratory_rate: _NonnegativeReading | None = None
    eeg_alpha: _NonnegativeReading | None = None
    eeg_theta: _NonnegativeReading | None = None
    eeg_gamma: _NonnegativeReading | None = None
    eeg_beta: _NonnegativeReading | None = None
    eda: _NonnegativeReading | None = None
    temperature: float | None = None
    blood_glucose: _NonnegativeReading | None = None
    source_device: str = Field(default="api", min_length=1)
    quality_score: float = Field(default=1.0, ge=0, le=1)

    @model_validator(mode="after")
    def _require_reading(self) -> Self:
        """Keep metadata-only samples out of the thirty-reading baseline."""
        readings = self.model_fields_set - {"source_device", "quality_score"}
        if not any(getattr(self, name) is not None for name in readings):
            raise ValueError("Supply at least one biometric reading")
        return self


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
    """Return the caller's loop to idle and report its final metrics."""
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
    """Read loop state, latest signature, current parameters and metrics."""
    return get_closedloop_compat_orchestrator(user_id).status_payload()


@router.get("/parameters")
def get_parameters(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Read the current entrainment settings for the caller."""
    return get_closedloop_compat_orchestrator(user_id).get_current_parameters()


@router.post("/aggressiveness/{value}")
def set_aggressiveness(
    value: float,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Set adaptation aggressiveness from 0.1 to 1.0 or return HTTP 400."""
    if not 0.1 <= value <= 1.0:
        raise HTTPException(status_code=400, detail="Value must be between 0.1 and 1.0")
    orchestrator = get_closedloop_compat_orchestrator(user_id)
    orchestrator.set_aggressiveness(value)
    return {"aggressiveness": orchestrator.aggressiveness}


@router.get("/history/adaptations")
def get_adaptation_history(
    limit: ListLimit = 20,
    user_id: str = Depends(get_current_user_id),
) -> list[dict[str, Any]]:
    """Return the caller's latest closed-loop adaptations, up to ``limit`` (1–200)."""
    return get_closedloop_compat_orchestrator(user_id).get_adaptation_history(limit)


@router.get("/history/signatures")
def get_signature_history(
    limit: ListLimit = 60,
    user_id: str = Depends(get_current_user_id),
) -> list[dict[str, Any]]:
    """Return the caller's latest closed-loop signatures, up to ``limit`` (1–200)."""
    return get_closedloop_compat_orchestrator(user_id).get_signature_history(limit)


@router.get("/rules")
def get_rules(user_id: str = Depends(get_current_user_id)) -> list[dict[str, Any]]:
    """List the adaptation rules and thresholds for this loop."""
    return get_closedloop_compat_orchestrator(user_id).get_rules()
