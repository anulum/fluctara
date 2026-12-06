# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-Loop Ocular Pupillometry & EOG API
"""Ocular pupillometry and periocular EOG routes under ``/api/v1/closedloop/ocular``.

Exposes hardware reference profiles alongside ``PUR-BIOMETRIC``-gated endpoints
for blink-conditioned infrared pupillometry (computing the bounded tonic
pupil-dilation index, which is confounded by ambient luminance) and periocular
VEOG/HEOG blink, blink-masked saccade, and 1-second saccade-active bin fraction
extraction. Zero eye or scene video frames are ever accepted or persisted.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice

router = APIRouter(prefix="/ocular")

# Pure-Python request schema defaults kept in lock-step with
# fluctara.devices.ocular.{pupil_lsl,eog_extractor} (pinned by unit tests) so
# importing this router never triggers the heavy device/SciPy stack.
_MIN_PHYSIOLOGICAL_PUPIL_MM = 0.8
_MAX_PHYSIOLOGICAL_PUPIL_MM = 10.0
_DEFAULT_MIN_CONFIDENCE = 0.6
_DEFAULT_MAX_BLINK_INTERP_MS = 250.0
_DEFAULT_BLINK_THRESHOLD_UV = 100.0
_DEFAULT_SACCADE_VELOCITY_UV_S = 600.0
_DEFAULT_BLINK_MASK_HALF_WINDOW_S = 0.20


class PupilSampleInput(BaseModel):
    """One ephemeral numerical eye-tracking and pupillometry sample."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    timestamp_s: float = Field(..., ge=0.0)
    gaze_azimuth_deg: float = Field(..., ge=-90.0, le=90.0)
    gaze_elevation_deg: float = Field(..., ge=-90.0, le=90.0)
    pupil_diameter_mm: float = Field(..., ge=0.0, le=20.0)
    confidence: float = Field(1.0, ge=0.0, le=1.0)


class PupillometryRequest(BaseModel):
    """Request body for blink-conditioned pupillometry and tonic dilation indexing."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    samples: list[PupilSampleInput] = Field(..., min_length=4, max_length=65_536)
    baseline_pupil_mm: float = Field(
        4.0, ge=_MIN_PHYSIOLOGICAL_PUPIL_MM, le=_MAX_PHYSIOLOGICAL_PUPIL_MM
    )
    min_confidence: float = Field(_DEFAULT_MIN_CONFIDENCE, gt=0.0, le=1.0)
    max_blink_interp_ms: float = Field(_DEFAULT_MAX_BLINK_INTERP_MS, ge=0.0, le=2000.0)


class EogRequest(BaseModel):
    """Request body for periocular VEOG/HEOG blink and blink-masked saccade extraction."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    veog_uv: list[float] = Field(..., min_length=8, max_length=65_536)
    heog_uv: list[float] | None = Field(default=None, min_length=8, max_length=65_536)
    sampling_rate_hz: float = Field(..., gt=0.0, le=10_000.0)
    blink_threshold_uv: float = Field(_DEFAULT_BLINK_THRESHOLD_UV, gt=0.0, le=5000.0)
    saccade_velocity_uv_s: float = Field(_DEFAULT_SACCADE_VELOCITY_UV_S, gt=0.0, le=50_000.0)
    blink_mask_half_window_s: float = Field(_DEFAULT_BLINK_MASK_HALF_WINDOW_S, gt=0.0, le=2.0)


@router.get("/profiles")
def ocular_profiles() -> dict[str, Any]:
    """Return open ocular/pupillometry hardware reference profiles (numerical only)."""
    from fluctara.devices.ocular.pupil_lsl import OCULAR_DEVICE_PROFILES

    return {
        "profiles": [asdict(profile) for profile in OCULAR_DEVICE_PROFILES],
    }


@router.post("/pupillometry")
def analyse_pupillometry_route(
    req: PupillometryRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Condition pupillometry samples against blink drops and compute tonic dilation index."""
    require_biometric_choice(user_id)
    from fluctara.devices.ocular.pupil_lsl import PupilGazeSample, analyse_pupillometry

    parsed = [
        PupilGazeSample(
            timestamp_s=item.timestamp_s,
            gaze_azimuth_deg=item.gaze_azimuth_deg,
            gaze_elevation_deg=item.gaze_elevation_deg,
            pupil_diameter_mm=item.pupil_diameter_mm,
            confidence=item.confidence,
        )
        for item in req.samples
    ]
    try:
        result = analyse_pupillometry(
            parsed,
            baseline_pupil_mm=req.baseline_pupil_mm,
            min_confidence=req.min_confidence,
            max_blink_interp_ms=req.max_blink_interp_ms,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid pupillometry sample sequence or insufficient valid samples.",
        ) from exc
    return asdict(result)


@router.post("/eog")
def extract_eog_route(
    req: EogRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Extract blink rate, blink-masked saccade rate, and 1-second activity fraction from EOG."""
    require_biometric_choice(user_id)
    from fluctara.devices.ocular.eog_extractor import extract_eog_events

    try:
        summary = extract_eog_events(
            req.veog_uv,
            req.heog_uv,
            sampling_rate_hz=req.sampling_rate_hz,
            blink_threshold_uv=req.blink_threshold_uv,
            saccade_velocity_uv_s=req.saccade_velocity_uv_s,
            blink_mask_half_window_s=req.blink_mask_half_window_s,
        )
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail="Invalid periocular EOG waveforms or parameters.",
        ) from exc
    return asdict(summary)
