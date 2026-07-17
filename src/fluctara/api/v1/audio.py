# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audio
"""FastAPI routes for audio generation.

All endpoints return WAV audio as binary response.
"""

from __future__ import annotations

import io
import os
import zipfile
from typing import Any, Literal

import numpy as np
from fastapi import APIRouter, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

router = APIRouter(prefix="/api/v1/audio", tags=["audio"])


class BinauralRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    carrier_hz: float = Field(400.0, ge=20.0, le=20000.0)
    beat_hz: float = Field(10.0, ge=0.1, le=100.0)
    amplitude: float = Field(0.8, ge=0.0, le=1.0)
    phase_offset: float = Field(0.0)
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16


class MonauralRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    carrier_hz: float = Field(200.0, ge=20.0, le=20000.0)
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


class ChaosRequest(BaseModel):
    attractor_type: str = Field("lorenz")
    dt: float = Field(0.01, ge=0.0001, le=1.0)
    initial_state: tuple[float, float, float] | None = None
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16


class BinauralChaosRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    carrier_hz: float = Field(400.0, ge=20.0, le=20000.0)
    beat_hz: float = Field(10.0, ge=0.1, le=100.0)
    amplitude: float = Field(0.8, ge=0.0, le=1.0)
    phase_offset: float = Field(0.0)
    chaos_type: str = "lorenz"
    chaos_intensity: float = Field(0.5, ge=0.0, le=1.0)
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16


class GenerativeRequest(BaseModel):
    # The ONNX model is resolved server-side from FLUCTARA_GENERATIVE_MODEL_PATH —
    # never taken from the request — so a client cannot make the server load an
    # arbitrary file. Extra fields (e.g. a client-supplied model_path) are rejected.
    model_config = ConfigDict(extra="forbid")
    latent_dim: int = Field(128, ge=1, le=4096)
    carrier_hz: float = Field(400.0, ge=20.0, le=20000.0)
    beat_hz: float = Field(10.0, ge=0.1, le=100.0)
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16


class IsochronicChaosRequest(BaseModel):
    carrier_hz: float = Field(340.0, ge=20.0, le=20000.0)
    pulse_hz: float = Field(40.0, ge=0.1, le=100.0)
    amplitude: float = Field(0.6, ge=0.0, le=1.0)
    duty_cycle: float = Field(0.5, ge=0.0, le=1.0)
    edge_samples: int = Field(220, ge=0, le=4410)
    chaos_type: str = "lorenz"
    chaos_intensity: float = Field(0.5, ge=0.0, le=1.0)
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16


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
        from fluctara.audio.synthesizer import AudioSynthesizer

        return AudioSynthesizer(sample_rate)
    except RuntimeError as e:
        raise HTTPException(status_code=503, detail=str(e)) from e


def _rust_unavailable(exc: RuntimeError) -> HTTPException:
    return HTTPException(status_code=503, detail=str(exc))


def _wav_response(wav_bytes: bytes) -> Response:
    return Response(content=wav_bytes, media_type="audio/wav")


@router.post("/binaural", summary="Generate a binaural beat")
async def generate_binaural(req: BinauralRequest) -> Response:
    """Render a binaural beat as a stereo WAV: each ear gets a pure carrier offset
    by ``beat_hz``, so the beat is perceived in the brainstem (needs headphones)."""
    from fluctara.audio.synthesizer import BinauralParams, stereo_to_wav_bytes

    engine = _lazy_engine(req.sample_rate)
    params = BinauralParams(
        carrier_hz=req.carrier_hz,
        beat_hz=req.beat_hz,
        amplitude=req.amplitude,
        phase_offset=req.phase_offset,
    )
    left, right = engine.binaural(params, req.duration_s)
    return _wav_response(stereo_to_wav_bytes(left, right, req.sample_rate, req.bit_depth))


@router.post("/monaural", summary="Generate a monaural beat")
async def generate_monaural(req: MonauralRequest) -> Response:
    """Render a monaural beat as a WAV: both carriers are summed into one channel,
    so the beat envelope is physically present and audible without headphones."""
    from fluctara.audio.synthesizer import MonauralParams, stereo_to_wav_bytes

    engine = _lazy_engine(req.sample_rate)
    params = MonauralParams(
        carrier_hz=req.carrier_hz,
        beat_hz=req.beat_hz,
        amplitude=req.amplitude,
        phase_offset=req.phase_offset,
    )
    mono = engine.monaural(params, req.duration_s)
    return _wav_response(stereo_to_wav_bytes(mono, mono, req.sample_rate, req.bit_depth))


@router.post("/isochronic", summary="Generate an isochronic tone")
async def generate_isochronic(req: IsochronicRequest) -> Response:
    """Render an isochronic tone as a WAV: a single carrier pulsed on/off at
    ``pulse_hz`` with raised-cosine edges (no headphones required)."""
    from fluctara.audio.synthesizer import IsochronicParams, stereo_to_wav_bytes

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


@router.post("/noise", summary="Generate shaped noise")
async def generate_noise(req: NoiseRequest) -> Response:
    """Render a coloured-noise bed as a WAV (white, pink, brown, blue or violet)."""
    from fluctara.audio.synthesizer import NoiseParams, stereo_to_wav_bytes

    engine = _lazy_engine(req.sample_rate)
    params = NoiseParams(color=req.color, amplitude=req.amplitude, seed=req.seed)
    mono = engine.noise(params, req.duration_s)
    return _wav_response(stereo_to_wav_bytes(mono, mono, req.sample_rate, req.bit_depth))


@router.post("/mix", summary="Mix carriers into one stereo track")
async def generate_mix(req: MixRequest) -> Response:
    """Sum several carriers into a single stereo WAV with a raised-cosine session
    envelope (fade in/out over ``ramp_seconds``)."""
    from fluctara.audio.synthesizer import MixerParams, stereo_to_wav_bytes

    engine = _lazy_engine(req.sample_rate)
    params = MixerParams(
        carriers=req.carriers,
        master_amplitude=req.master_amplitude,
        ramp_seconds=req.ramp_seconds,
    )
    left, right = engine.mix(params, req.duration_s)
    return _wav_response(stereo_to_wav_bytes(left, right, req.sample_rate, req.bit_depth))


@router.post("/chaos", summary="Generate a strange-attractor modulation")
async def generate_chaos(req: ChaosRequest) -> Response:
    """Render the normalised modulation signal of a chaotic attractor (Lorenz,
    Rössler, Chen, …) as a WAV — the driver for the chaos-modulated beats."""
    from fluctara.audio.synthesizer import ChaosParams, stereo_to_wav_bytes

    engine = _lazy_engine(req.sample_rate)
    params = ChaosParams(
        attractor_type=req.attractor_type, dt=req.dt, initial_state=req.initial_state
    )
    try:
        mono = engine.generate_chaos(params, req.duration_s)
    except RuntimeError as exc:
        raise _rust_unavailable(exc) from exc
    return _wav_response(stereo_to_wav_bytes(mono, mono, req.sample_rate, req.bit_depth))


@router.post("/binaural/chaos", summary="Generate a chaos-modulated binaural beat")
async def generate_binaural_chaos(req: BinauralChaosRequest) -> Response:
    """A binaural beat whose amplitude is modulated by a chaotic attractor
    (``chaos_intensity`` controls depth)."""
    from fluctara.audio.synthesizer import BinauralParams, ChaosParams, stereo_to_wav_bytes

    engine = _lazy_engine(req.sample_rate)
    p = BinauralParams(
        carrier_hz=req.carrier_hz,
        beat_hz=req.beat_hz,
        amplitude=req.amplitude,
        phase_offset=req.phase_offset,
    )
    c = ChaosParams(attractor_type=req.chaos_type)
    try:
        left, right = engine.binaural_chaos(p, c, req.chaos_intensity, req.duration_s)
    except RuntimeError as exc:
        raise _rust_unavailable(exc) from exc
    return _wav_response(stereo_to_wav_bytes(left, right, req.sample_rate, req.bit_depth))


@router.post("/isochronic/chaos", summary="Generate a chaos-modulated isochronic tone")
async def generate_isochronic_chaos(req: IsochronicChaosRequest) -> Response:
    """An isochronic tone whose amplitude is modulated by a chaotic attractor."""
    from fluctara.audio.synthesizer import ChaosParams, IsochronicParams, stereo_to_wav_bytes

    engine = _lazy_engine(req.sample_rate)
    p = IsochronicParams(
        carrier_hz=req.carrier_hz,
        pulse_hz=req.pulse_hz,
        amplitude=req.amplitude,
        duty_cycle=req.duty_cycle,
        edge_samples=req.edge_samples,
    )
    c = ChaosParams(attractor_type=req.chaos_type)
    try:
        mono = engine.isochronic_chaos(p, c, req.chaos_intensity, req.duration_s)
    except RuntimeError as exc:
        raise _rust_unavailable(exc) from exc
    return _wav_response(stereo_to_wav_bytes(mono, mono, req.sample_rate, req.bit_depth))


@router.post("/multichannel", summary="Generate per-carrier stems as a WAV zip")
async def generate_multichannel(req: MixRequest) -> Response:
    """Render each carrier to its own WAV stem and return them as a zip archive
    (for independent panning/mixing in a DAW)."""
    from fluctara.audio.synthesizer import MixerParams, mono_to_wav_bytes

    engine = _lazy_engine(req.sample_rate)
    params = MixerParams(
        carriers=req.carriers, master_amplitude=req.master_amplitude, ramp_seconds=req.ramp_seconds
    )
    channel_map = engine.mix_multichannel(params, req.duration_s)

    zip_buf = io.BytesIO()
    with zipfile.ZipFile(zip_buf, "w") as zf:
        for ch_id, data in channel_map.items():
            wav = mono_to_wav_bytes(data, req.sample_rate, req.bit_depth)
            zf.writestr(f"{ch_id}.wav", wav)

    return Response(
        content=zip_buf.getvalue(),
        media_type="application/zip",
        headers={"Content-Disposition": "attachment; filename=multichannel.zip"},
    )


@router.post("/generative", summary="Generate an AI soundscape")
async def generate_ai_soundscape(req: GenerativeRequest) -> Response:
    """Render an ONNX-model-driven generative soundscape conditioned on a carrier
    and beat. The model file is resolved server-side from
    ``FLUCTARA_GENERATIVE_MODEL_PATH`` (never from the request); when it is unset
    the endpoint returns silence rather than loading any file, and when the Rust
    extension is missing it reports 503."""
    from fluctara.audio.synthesizer import GenerativeParams, mono_to_wav_bytes

    model_path = os.environ.get("FLUCTARA_GENERATIVE_MODEL_PATH", "").strip()
    if not model_path:
        n_samples = max(1, int(req.duration_s * req.sample_rate))
        silence = np.zeros(n_samples, dtype=np.float32)
        return _wav_response(mono_to_wav_bytes(silence, req.sample_rate, req.bit_depth))

    engine = _lazy_engine(req.sample_rate)
    params = GenerativeParams(model_path=model_path, latent_dim=req.latent_dim)
    try:
        mono = engine.ai_soundscape(params, req.carrier_hz, req.beat_hz, req.duration_s)
    except RuntimeError as exc:
        raise _rust_unavailable(exc) from exc
    return _wav_response(mono_to_wav_bytes(mono, req.sample_rate, req.bit_depth))
