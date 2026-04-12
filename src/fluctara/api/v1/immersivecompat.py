# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Immersive Compatibility Routes
"""Standalone-compatible Phase 38 immersive experience routes."""

from __future__ import annotations

from io import BytesIO
from typing import Any

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from fluctara.immersive.compat import get_immersive_compat_service

router = APIRouter(prefix="/api/v3/immersive", tags=["immersive"])


class SpatialAudioRequest(BaseModel):
    duration_minutes: float = Field(10, ge=1, le=60)
    journey_type: str = Field("orbit", pattern="^(orbit|spiral|random_walk|figure_eight|vertical)$")
    base_frequency: float = Field(200, ge=50, le=500)


class ColoredNoiseRequest(BaseModel):
    duration_minutes: float = Field(30, ge=1, le=120)
    noise_color: str = Field("pink", pattern="^(white|pink|brown|blue|violet|grey)$")
    volume: float = Field(0.3, ge=0.1, le=1.0)


_ASMR_PATTERN = "^(tapping|scratching|water|rain|whisper|nature|fire)$"


class ASMRRequest(BaseModel):
    duration_minutes: float = Field(15, ge=5, le=60)
    trigger_type: str = Field("rain", pattern=_ASMR_PATTERN)
    intensity: float = Field(0.5, ge=0.1, le=1.0)


class ImmersiveJourneyRequest(BaseModel):
    duration_minutes: float = Field(20, ge=10, le=60)
    theme: str = Field("forest", pattern="^(forest|ocean|space|temple|cave|mountain)$")
    intensity: float = Field(0.6, ge=0.3, le=1.0)


def _wav_response(wav_bytes: bytes, filename: str) -> StreamingResponse:
    return StreamingResponse(
        BytesIO(wav_bytes),
        media_type="audio/wav",
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


@router.get("/status")
def immersive_status() -> dict[str, Any]:
    return get_immersive_compat_service().status()


@router.post("/spatial-audio")
def generate_spatial_audio(request: SpatialAudioRequest) -> StreamingResponse:
    wav = get_immersive_compat_service().generate_spatial_audio(
        request.duration_minutes, request.journey_type, request.base_frequency
    )
    return _wav_response(wav, f"spatial_{request.journey_type}_{request.duration_minutes}min.wav")


@router.post("/colored-noise")
def generate_colored_noise(request: ColoredNoiseRequest) -> StreamingResponse:
    wav = get_immersive_compat_service().generate_colored_noise(
        request.duration_minutes, request.noise_color, request.volume
    )
    return _wav_response(wav, f"{request.noise_color}_noise_{request.duration_minutes}min.wav")


@router.post("/asmr")
def generate_asmr(request: ASMRRequest) -> StreamingResponse:
    wav = get_immersive_compat_service().generate_asmr(
        request.duration_minutes, request.trigger_type, request.intensity
    )
    return _wav_response(wav, f"asmr_{request.trigger_type}_{request.duration_minutes}min.wav")


@router.post("/journey")
def generate_immersive_journey(request: ImmersiveJourneyRequest) -> StreamingResponse:
    wav = get_immersive_compat_service().generate_journey(
        request.duration_minutes, request.theme, request.intensity
    )
    return _wav_response(wav, f"journey_{request.theme}_{request.duration_minutes}min.wav")


@router.get("/bone-conduction/optimize")
def optimize_for_bone_conduction(
    base_frequency: float = Query(200, ge=50, le=500),
) -> dict[str, Any]:
    return get_immersive_compat_service().bone_conduction_optimize(base_frequency)
