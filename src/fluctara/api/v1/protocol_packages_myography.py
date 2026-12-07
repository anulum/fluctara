# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Myography, IMU & Baropodometry API Routes
"""Myography and baropodometry routes under ``/api/v1/protocol-packages/myography``.

Exposes hardware reference profiles (marking the Movella DOT BLE payload parser
``ADAPTER_IMPLEMENTED_UNQUALIFIED`` and analysis-only sEMG and baropodometry
contracts ``NOT_INTEGRATED``) alongside ``PUR-BIOMETRIC``-gated endpoints for
surface sEMG RMS, median frequency (``MDF``) and mean frequency (``MNF``),
whose downward shift indicates muscle fatigue, an advisory masseter/temporalis
jaw-clench contamination flag that callers may use to discard concurrent
cranial EEG epochs (not wired into the closed-loop EEG controller), and plantar
baropodometry Centre-of-Pressure sway ellipse analysis. Device modules are
imported lazily inside handlers so importing this router never triggers heavy
device or scientific stacks.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice

#: Minimum permitted sEMG sampling frequency in hertz (mirrors ``semg_processor.MIN_SEMG_RATE_HZ``).
MIN_SEMG_RATE_HZ = 500.0
#: Maximum permitted sEMG sampling frequency in hertz (mirrors ``semg_processor.MAX_SEMG_RATE_HZ``).
MAX_SEMG_RATE_HZ = 4000.0
#: Default advisory jaw-clench RMS threshold in microvolts (mirrors ``semg_processor``).
DEFAULT_JAW_CLENCH_RMS_UV = 45.0

router = APIRouter(prefix="/myography")


class SemgRequest(BaseModel):
    """Request body for 500–4000 Hz surface sEMG RMS, MDF/MNF, and advisory jaw-clench flag."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    samples_uv: list[float] = Field(..., min_length=64, max_length=65_536)
    sampling_rate_hz: float = Field(..., ge=MIN_SEMG_RATE_HZ, le=MAX_SEMG_RATE_HZ)
    window_ms: float = Field(50.0, gt=0.0, le=5000.0)
    jaw_clench_rms_threshold_uv: float = Field(DEFAULT_JAW_CLENCH_RMS_UV, gt=0.0, le=5000.0)


class BaropodometryRequest(BaseModel):
    """Request body for plantar pressure insole CoP sway and 95 % ellipse analysis."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    sensor_coords_mm: list[tuple[float, float]] = Field(..., min_length=3, max_length=512)
    force_frames_n: list[list[float]] = Field(..., min_length=4, max_length=16_384)
    sampling_rate_hz: float = Field(..., gt=0.0, le=2000.0)
    min_total_force_n: float = Field(10.0, gt=0.0, le=5000.0)


@router.get("/profiles")
def myography_profiles() -> dict[str, Any]:
    """Return sEMG, Movella DOT IMU, and baropodometry reference profiles."""
    from fluctara.devices.myography.baropodometry import BAROPODOMETRY_DEVICE_PROFILES
    from fluctara.devices.myography.movella_dot import MOVELLA_DOT_PROFILE
    from fluctara.devices.myography.semg_processor import SEMG_DEVICE_PROFILES

    return {
        "semg_profiles": [asdict(profile) for profile in SEMG_DEVICE_PROFILES],
        "baropodometry_profiles": [asdict(profile) for profile in BAROPODOMETRY_DEVICE_PROFILES],
        "movella_dot_profile": asdict(MOVELLA_DOT_PROFILE),
    }


@router.post("/semg")
def analyse_semg_route(
    req: SemgRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Compute sEMG RMS envelope, MDF/MNF fatigue metrics, and advisory jaw-clench flag.

    Returns median frequency (``MDF``) and mean frequency (``MNF``), whose
    downward shift indicates muscle fatigue, plus an advisory jaw-clench
    contamination flag that callers may use to discard concurrent cranial EEG
    epochs. Not wired into the closed-loop EEG controller.
    """
    require_biometric_choice(user_id)
    from fluctara.devices.myography.semg_processor import analyse_semg

    try:
        result = analyse_semg(
            req.samples_uv,
            sampling_rate_hz=req.sampling_rate_hz,
            window_ms=req.window_ms,
            jaw_clench_rms_threshold_uv=req.jaw_clench_rms_threshold_uv,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid sEMG waveform or zero-variance input.",
        ) from exc
    return asdict(result)


@router.post("/baropodometry")
def analyse_baropodometry_route(
    req: BaropodometryRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Compute plantar Centre-of-Pressure trajectory, sway velocity, and 95 % ellipse area."""
    require_biometric_choice(user_id)
    from fluctara.devices.myography.baropodometry import analyse_baropodometry

    try:
        summary = analyse_baropodometry(
            req.sensor_coords_mm,
            req.force_frames_n,
            sampling_rate_hz=req.sampling_rate_hz,
            min_total_force_n=req.min_total_force_n,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid plantar baropodometry sensor geometry or force frames.",
        ) from exc
    return asdict(summary)
