# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cymatics
"""REST endpoints for cymatics visualization."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field

if TYPE_CHECKING:
    from fluctara.cymatics.generator import CymaticsGenerator

router = APIRouter(prefix="/api/v1/cymatics", tags=["cymatics"])

_engine: CymaticsGenerator | None = None


def _lazy() -> CymaticsGenerator:
    global _engine
    if _engine is None:
        from fluctara.cymatics.generator import CymaticsGenerator

        _engine = CymaticsGenerator()
    return _engine


class ChladniRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    m: int = Field(3, ge=1, le=20)
    n: int = Field(5, ge=1, le=20)
    frequency: float = 440.0
    resolution: int = Field(64, ge=16, le=256)


class LissajousRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    freq_x: float = 3.0
    freq_y: float = 4.0
    phase: float = 0.0
    n_points: int = 1000


class OscilloscopeRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    frequencies: list[float]
    amplitudes: list[float] | None = None
    duration_ms: float = 50.0


class SpectrumRequest(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    frequencies: list[float] | None = None
    sample_rate: int = 44100


@router.post("/chladni")
def generate_chladni(req: ChladniRequest) -> Any:
    from fluctara.cymatics.generator import CymaticsGenerator

    e = CymaticsGenerator(resolution=req.resolution)
    return e.chladni(req.m, req.n, req.frequency)


@router.post("/faraday")
def generate_faraday(frequency: float = 80.0, amplitude: float = 0.8) -> Any:
    return _lazy().faraday(frequency, amplitude)


@router.post("/lissajous")
def generate_lissajous(req: LissajousRequest) -> Any:
    return _lazy().lissajous(req.freq_x, req.freq_y, req.phase, req.n_points)


@router.post("/oscilloscope")
def generate_oscilloscope(req: OscilloscopeRequest) -> Any:
    return _lazy().oscilloscope(req.frequencies, req.amplitudes, req.duration_ms)


@router.post("/spectrum")
def generate_spectrum(req: SpectrumRequest) -> Any:
    return _lazy().spectrum(frequencies=req.frequencies, sample_rate=req.sample_rate)


@router.get("/scpn/{layer}")
def scpn_pattern(layer: int, phase: float = 0.0) -> Any:
    return _lazy().scpn_mapped_pattern(layer, phase)


@router.get("/types")
def pattern_types() -> Any:
    return {"types": ["chladni", "faraday", "lissajous", "oscilloscope", "spectrum"]}
