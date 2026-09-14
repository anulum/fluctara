# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Immersive Compatibility Routes
"""Standalone-compatible Phase 38 immersive experience routes.

The four audio routes are queued generators: they require an ``Idempotency-Key``,
reserve one ``audio_generations`` unit through the durable render queue and answer like
``/api/v1/audio`` generators (200 with the WAV, 202 while rendering, 429 at capacity).
The worker renders and seals each WAV block by block
(:mod:`fluctara.immersive.immersive_audio`). Status and bone-conduction advice are plain
JSON.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any, Literal

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.audio_accounting import AudioResourceRoute
from fluctara.api.v1.audio_render_queue import RenderedStreamResponse, estimated_output_bytes
from fluctara.api.v1.deps import get_current_user_id
from fluctara.audio.pcm_stream import PcmWavStream
from fluctara.immersive import immersive_audio as audio
from fluctara.immersive.compat import get_immersive_compat_service
from fluctara.immersive.immersive_audio import ASMRTrigger, JourneyTheme, JourneyType, NoiseColour

router = APIRouter(prefix="/api/v3/immersive", tags=["immersive"])


class _Finite(BaseModel):
    """Request fields must be finite numbers."""

    model_config = ConfigDict(allow_inf_nan=False)
    duration_minutes: float


class SpatialAudioRequest(_Finite):
    """Duration, source path and tone of a spatial audio render."""

    duration_minutes: float = Field(10, ge=1, le=60)
    journey_type: Literal["orbit", "spiral", "random_walk", "figure_eight", "vertical"] = "orbit"
    base_frequency: float = Field(200, ge=50, le=500)


class ColoredNoiseRequest(_Finite):
    """Duration, colour and peak level of a coloured noise render."""

    duration_minutes: float = Field(30, ge=1, le=120)
    noise_color: Literal["white", "pink", "brown", "blue", "violet", "grey"] = "pink"
    volume: float = Field(0.3, ge=0.1, le=1.0)


class ASMRRequest(_Finite):
    """Duration, trigger and intensity of an ASMR render."""

    duration_minutes: float = Field(15, ge=5, le=60)
    trigger_type: Literal["tapping", "scratching", "water", "rain", "whisper", "nature", "fire"] = (
        "rain"
    )
    intensity: float = Field(0.5, ge=0.1, le=1.0)


class ImmersiveJourneyRequest(_Finite):
    """Duration, theme and intensity of a themed journey."""

    duration_minutes: float = Field(20, ge=10, le=60)
    theme: Literal["forest", "ocean", "space", "temple", "cave", "mountain"] = "forest"
    intensity: float = Field(0.6, ge=0.3, le=1.0)


def _rate() -> int:
    """Return the sample rate the service renders at."""
    return get_immersive_compat_service().sample_rate


def _wav_bytes(req: _Finite) -> int:
    """Return the exact WAV size of a render lasting ``req.duration_minutes``."""
    return audio.wav_bytes(audio.frames_for_minutes(req.duration_minutes, _rate()))


def _wav_response(stream: PcmWavStream, filename: str) -> RenderedStreamResponse:
    """Return a measured WAV that a render worker seals block by block."""
    return RenderedStreamResponse(
        stream.iter_bytes(),
        media_type="audio/wav",
        content_length=stream.content_length,
        headers={"Content-Disposition": f"attachment; filename={filename}"},
    )


def _queued(path: str, endpoint: Callable[..., RenderedStreamResponse]) -> None:
    """Register ``endpoint`` as a queued, accounted POST generator at ``path``."""
    router.add_api_route(path, endpoint, methods=["POST"], route_class_override=AudioResourceRoute)


@router.get("/status")
def immersive_status() -> dict[str, Any]:
    """Report the service status and its supported choices."""
    return get_immersive_compat_service().status()


@estimated_output_bytes(_wav_bytes)
def generate_spatial_audio(
    req: SpatialAudioRequest, user_id: str = Depends(get_current_user_id)
) -> RenderedStreamResponse:
    """Stream a tone travelling between the ears."""
    stream = audio.render_spatial_audio(
        duration_minutes=req.duration_minutes,
        journey=JourneyType(req.journey_type),
        base_frequency=req.base_frequency,
        sample_rate=_rate(),
    )
    return _wav_response(stream, f"spatial_{req.journey_type}_{req.duration_minutes}min.wav")


_queued("/spatial-audio", generate_spatial_audio)


@estimated_output_bytes(_wav_bytes)
def generate_colored_noise(
    req: ColoredNoiseRequest, user_id: str = Depends(get_current_user_id)
) -> RenderedStreamResponse:
    """Stream coloured noise."""
    stream = audio.render_colored_noise(
        duration_minutes=req.duration_minutes,
        colour=NoiseColour(req.noise_color),
        volume=req.volume,
        sample_rate=_rate(),
    )
    return _wav_response(stream, f"{req.noise_color}_noise_{req.duration_minutes}min.wav")


_queued("/colored-noise", generate_colored_noise)


@estimated_output_bytes(_wav_bytes)
def generate_asmr(
    req: ASMRRequest, user_id: str = Depends(get_current_user_id)
) -> RenderedStreamResponse:
    """Stream an ASMR trigger."""
    stream = audio.render_asmr(
        duration_minutes=req.duration_minutes,
        trigger=ASMRTrigger(req.trigger_type),
        intensity=req.intensity,
        sample_rate=_rate(),
    )
    return _wav_response(stream, f"asmr_{req.trigger_type}_{req.duration_minutes}min.wav")


_queued("/asmr", generate_asmr)


@estimated_output_bytes(_wav_bytes)
def generate_immersive_journey(
    req: ImmersiveJourneyRequest, user_id: str = Depends(get_current_user_id)
) -> RenderedStreamResponse:
    """Stream a themed journey."""
    stream = audio.render_journey(
        duration_minutes=req.duration_minutes,
        theme=JourneyTheme(req.theme),
        intensity=req.intensity,
        sample_rate=_rate(),
    )
    return _wav_response(stream, f"journey_{req.theme}_{req.duration_minutes}min.wav")


_queued("/journey", generate_immersive_journey)


@router.get("/bone-conduction/optimize")
def optimize_for_bone_conduction(
    base_frequency: float = Query(200, ge=50, le=500),
) -> dict[str, Any]:
    """Return bone-conduction equalisation and amplitude advice."""
    return get_immersive_compat_service().bone_conduction_optimize(base_frequency)
