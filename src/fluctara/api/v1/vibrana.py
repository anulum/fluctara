# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Vibrana
"""REST endpoints for the VIBRANA sacred geometry surface.

VIBRANA is the public brand: the `/api/v1/vibrana` URL prefix, tags and
payload shapes are a frozen external contract. The implementation lives
in the content-named `fluctara.sacredgeometry` package
(`SacredGeometryVisualizer`) — P2 rename 2026-07-13.

``POST /audio`` is a queued audio generator: it requires an ``Idempotency-Key``,
reserves one ``audio_generations`` unit and renders block by block from its own
request (:mod:`fluctara.sacredgeometry.vibrana_audio`), independent of the shared
engine state.
"""

from __future__ import annotations

import math
from dataclasses import asdict
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.audio_accounting import AudioResourceRoute
from fluctara.api.v1.audio_render_queue import RenderedStreamResponse, estimated_output_bytes
from fluctara.audio.block_render import frame_count
from fluctara.sacredgeometry.visualizer import (
    MODE_COLORS,
    MODE_FREQUENCIES,
    PHI,
    THIRTEEN_FOLD_ANGLE,
    GeometryPattern,
    SacredGeometryMode,
    SacredGeometryVisualizer,
)

router = APIRouter(prefix="/api/v1/vibrana", tags=["vibrana"])

_engine: SacredGeometryVisualizer | None = None


def _get_engine() -> SacredGeometryVisualizer:
    global _engine
    if _engine is None:
        _engine = SacredGeometryVisualizer()
    return _engine


class ConfigureRequest(BaseModel):
    mode: str | None = None
    pattern: str | None = None


class VibranaAudioRequest(BaseModel):
    """Parameters of a VIBRANA render; the render depends on nothing else."""

    model_config = ConfigDict(allow_inf_nan=False)
    duration_s: float = Field(5.0, ge=0.1, le=3600.0)
    sample_rate: int = Field(44100, ge=8000, le=192000)
    bit_depth: Literal[16, 24, 32] = 16
    mode: Literal["theurgic", "healing", "meditation", "cosmic", "focus", "creativity"] = (
        "meditation"
    )
    field_strength: float = Field(0.5, ge=0.0, le=1.0)


class SyncRequest(BaseModel):
    audio_freq: float = Field(10.0, ge=0.1, le=100.0)
    coherence: float = Field(0.0, ge=0.0, le=1.0)


class PetalActivationRequest(BaseModel):
    petals: list[int] = Field(default_factory=list)
    intensity: float = Field(1.0, ge=0.0, le=1.0)


class GeometryCalculationRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    pattern: str
    scale: float = Field(1.0, gt=0.0)
    time_offset: float = Field(0.0)


@router.get("/modes")
def list_modes() -> Any:
    return {"modes": [m.value for m in SacredGeometryMode]}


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


def _vibrana_wav_bytes(req: VibranaAudioRequest) -> int:
    """Return the exact WAV size of a VIBRANA render."""
    return 44 + frame_count(req.duration_s, req.sample_rate) * 2 * (req.bit_depth // 8)


@estimated_output_bytes(_vibrana_wav_bytes)
def generate_vibrana_audio(req: VibranaAudioRequest) -> RenderedStreamResponse:
    """Render the stereo sound of the requested VIBRANA mode."""
    from fluctara.sacredgeometry.vibrana_audio import render_vibrana

    stream = render_vibrana(
        mode=SacredGeometryMode(req.mode),
        field_strength=req.field_strength,
        duration_seconds=req.duration_s,
        sample_rate=req.sample_rate,
        bit_depth=req.bit_depth,
    )
    return RenderedStreamResponse(
        stream.iter_bytes(),
        media_type="audio/wav",
        content_length=stream.content_length,
        headers={
            "Content-Disposition": f"attachment; filename=vibrana_{req.mode}_{req.duration_s}s.wav"
        },
    )


router.add_api_route(
    "/audio",
    generate_vibrana_audio,
    methods=["POST"],
    route_class_override=AudioResourceRoute,
)


@router.get("/status")
def vibrana_status() -> dict[str, Any]:
    """Standalone-compatible status route."""
    engine = _get_engine()
    return {
        "service": "VIBRANA Sacred Geometry Engine",
        "version": "1.0.0",
        "is_active": engine.state.is_active,
        "current_mode": engine.state.mode.value,
        "available_modes": [m.value for m in SacredGeometryMode],
        "available_patterns": [p.value for p in GeometryPattern],
    }


@router.post("/petals/activate")
def activate_petals(request: PetalActivationRequest) -> dict[str, Any]:
    """Activate specific petals in the 13-fold pattern."""
    engine = _get_engine()
    activated = engine.activate_petals(request.petals)
    return {
        "activated_petals": activated,
        "intensity": request.intensity,
        "count": len(activated),
    }


@router.post("/geometry/calculate")
def calculate_geometry_post(request: GeometryCalculationRequest) -> dict[str, Any]:
    """Calculate sacred geometry coordinates for a pattern."""
    try:
        GeometryPattern(request.pattern)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid pattern: {request.pattern}") from exc
    engine = _get_engine()
    result = engine.calculate_geometry(request.pattern)
    result["scale"] = request.scale
    result["time_offset"] = request.time_offset
    return result


@router.get("/constants")
def vibrana_constants() -> dict[str, float]:
    """Sacred geometry constants used by the VIBRANA engine."""
    return {
        "phi": PHI,
        "phi_inverse": 1.0 / PHI,
        "thirteen_fold_angle_radians": THIRTEEN_FOLD_ANGLE,
        "thirteen_fold_angle_degrees": math.degrees(THIRTEEN_FOLD_ANGLE),
        "schumann_resonance_hz": 7.83,
        "solfeggio_528_hz": 528.0,
        "om_frequency_hz": 136.1,
    }


@router.get("/colors/{mode}")
def vibrana_colors(mode: str) -> dict[str, Any]:
    """Colour scheme for a specific VIBRANA mode."""
    try:
        vibrana_mode = SacredGeometryMode(mode)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"Invalid mode: {mode}") from exc
    return {
        "mode": mode,
        "colors": MODE_COLORS[vibrana_mode],
        "frequency": MODE_FREQUENCIES[vibrana_mode],
    }
