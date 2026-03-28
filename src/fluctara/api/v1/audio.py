# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""FastAPI routes for audio generation.

All endpoints return WAV audio as binary response.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v1/audio", tags=["audio"])


class BinauralRequest(BaseModel):
    carrier_hz: float = Field(400.0, ge=20.0, le=20000.0)
    beat_hz: float = Field(10.0, ge=0.1, le=100.0)
    amplitude: float = Field(0.8, ge=0.0, le=1.0)
    phase_offset: float = Field(0.0)
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16


class IsochronicRequest(BaseModel):
    carrier_hz: float = Field(340.0, ge=20.0, le=20000.0)
    pulse_hz: float = Field(40.0, ge=0.1, le=100.0)
    amplitude: float = Field(0.6, ge=0.0, le=1.0)
    duty_cycle: float = Field(0.5, ge=0.0, le=1.0)
    edge_samples: int = Field(220, ge=0, le=4410)
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16


class NoiseRequest(BaseModel):
    color: Literal["white", "pink", "brown", "blue", "violet"] = "pink"
    amplitude: float = Field(0.3, ge=0.0, le=1.0)
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16
    seed: int = Field(42, ge=0)


class MixRequest(BaseModel):
    carriers: list[dict[str, Any]] = Field(default_factory=list)
    master_amplitude: float = Field(0.85, ge=0.0, le=1.0)
    ramp_seconds: float = Field(2.0, ge=0.0, le=30.0)
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16


def _lazy_engine(sample_rate: int) -> Any:
    """Lazy import to avoid startup crash when Rust module is not built."""
    try:
        from fluctara.audio.engine import AudioEngine

        return AudioEngine(sample_rate)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


def _wav_response(wav_bytes: bytes) -> Response:
    return Response(content=wav_bytes, media_type="audio/wav")


@router.post("/binaural")
async def generate_binaural(req: BinauralRequest) -> Response:
    from fluctara.audio.engine import BinauralParams, stereo_to_wav_bytes

    engine = _lazy_engine(req.sample_rate)
    params = BinauralParams(
        carrier_hz=req.carrier_hz,
        beat_hz=req.beat_hz,
        amplitude=req.amplitude,
        phase_offset=req.phase_offset,
    )
    left, right = engine.binaural(params, req.duration_s)
    return _wav_response(stereo_to_wav_bytes(left, right, req.sample_rate, req.bit_depth))


@router.post("/isochronic")
async def generate_isochronic(req: IsochronicRequest) -> Response:
    from fluctara.audio.engine import IsochronicParams, stereo_to_wav_bytes

    engine = _lazy_engine(req.sample_rate)
    params = IsochronicParams(
        carrier_hz=req.carrier_hz,
        pulse_hz=req.pulse_hz,
        amplitude=req.amplitude,
        duty_cycle=req.duty_cycle,
        edge_samples=req.edge_samples,
    )
    mono = engine.isochronic(params, req.duration_s)
    return _wav_response(stereo_to_wav_bytes(mono, mono, req.sample_rate, req.bit_depth))


@router.post("/noise")
async def generate_noise(req: NoiseRequest) -> Response:
    from fluctara.audio.engine import NoiseParams, stereo_to_wav_bytes

    engine = _lazy_engine(req.sample_rate)
    params = NoiseParams(color=req.color, amplitude=req.amplitude, seed=req.seed)
    mono = engine.noise(params, req.duration_s)
    return _wav_response(stereo_to_wav_bytes(mono, mono, req.sample_rate, req.bit_depth))


@router.post("/mix")
async def generate_mix(req: MixRequest) -> Response:
    from fluctara.audio.engine import MixerParams, stereo_to_wav_bytes

    engine = _lazy_engine(req.sample_rate)
    params = MixerParams(
        carriers=req.carriers,
        master_amplitude=req.master_amplitude,
        ramp_seconds=req.ramp_seconds,
    )
    left, right = engine.mix(params, req.duration_s)
    return _wav_response(stereo_to_wav_bytes(left, right, req.sample_rate, req.bit_depth))
