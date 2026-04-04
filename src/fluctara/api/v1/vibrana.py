# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Vibrana
"""REST endpoints for the VIBRANA sacred geometry engine."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, Response
from pydantic import BaseModel, Field

from fluctara.vibrana.engine import GeometryPattern, VIBRANAEngine, VIBRANAMode

router = APIRouter(prefix="/api/v1/vibrana", tags=["vibrana"])

_engine: VIBRANAEngine | None = None


def _get_engine() -> VIBRANAEngine:
    global _engine
    if _engine is None:
        _engine = VIBRANAEngine()
    return _engine


class ConfigureRequest(BaseModel):
    mode: str | None = None
    pattern: str | None = None


class VibranaAudioRequest(BaseModel):
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16


class SyncRequest(BaseModel):
    audio_freq: float = Field(10.0, ge=0.1, le=100.0)
    coherence: float = Field(0.0, ge=0.0, le=1.0)


@router.get("/modes")
def list_modes() -> Any:
    return {"modes": [m.value for m in VIBRANAMode]}


@router.get("/patterns")
def list_patterns() -> Any:
    return {"patterns": [p.value for p in GeometryPattern]}


@router.post("/configure")
def configure(req: ConfigureRequest) -> Any:
    engine = _get_engine()
    state = engine.configure(req.mode, req.pattern)
    return asdict(state)


@router.post("/session/start")
def start_session() -> Any:
    engine = _get_engine()
    state = engine.start_session()
    return asdict(state)


@router.post("/session/stop")
def stop_session() -> Any:
    engine = _get_engine()
    return engine.stop_session()


@router.post("/sync")
def sync_entrainment(req: SyncRequest) -> Any:
    engine = _get_engine()
    return engine.sync_with_entrainment(req.audio_freq, req.coherence)


@router.get("/geometry")
def get_geometry(pattern: str | None = None) -> Any:
    engine = _get_engine()
    return engine.calculate_geometry(pattern)


@router.get("/state")
def get_state() -> Any:
    engine = _get_engine()
    return asdict(engine.state)


@router.post("/audio")
def generate_vibrana_audio(req: VibranaAudioRequest) -> Response:
    from fluctara.audio.engine import stereo_to_wav_bytes

    engine = _get_engine()
    left, right = engine.generate_audio(req.duration_s, req.sample_rate)
    wav = stereo_to_wav_bytes(left, right, req.sample_rate, req.bit_depth)
    return Response(content=wav, media_type="audio/wav")
