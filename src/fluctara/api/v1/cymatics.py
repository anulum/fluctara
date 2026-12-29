# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cymatics
"""Authenticated bounded REST access to deterministic cymatics studies."""

from __future__ import annotations

from typing import TYPE_CHECKING, Annotated, Any

from fastapi import APIRouter, Path, Query
from pydantic import Field

from fluctara.api.v1.cymatics_cards import router as cards_router
from fluctara.api.v1.cymatics_images import router as image_router
from fluctara.api.v1.cymatics_workspace import router as workspace_router
from fluctara.cymatics.contracts import (
    ChladniRequest as GridRequest,
)
from fluctara.cymatics.contracts import (
    LissajousRequest,
    OscilloscopeRequest,
    SpectrumRequest,
)
from fluctara.first_use import made_once

if TYPE_CHECKING:
    from fluctara.cymatics.generator import CymaticsGenerator

router = APIRouter(prefix="/api/v1/cymatics", tags=["cymatics"])
router.include_router(cards_router)
router.include_router(image_router)
router.include_router(workspace_router)
_engine: CymaticsGenerator | None = None


@made_once
def _lazy() -> CymaticsGenerator:
    """Return the numerical generator, importing it only on first use.

    Returns
    -------
    CymaticsGenerator
        The cached generator for operations using the default resolution.
    """
    from fluctara.cymatics.generator import CymaticsGenerator

    global _engine
    if _engine is None:
        _engine = CymaticsGenerator()
    return _engine


class ChladniRequest(GridRequest):
    """Shared modal inputs with the established HTTP default grid width of 64."""

    resolution: int = Field(default=64, ge=8, le=256, strict=True)


@router.post("/chladni")
def generate_chladni(req: ChladniRequest) -> dict[str, Any]:
    """Return a signed modal grid; frequency remains an annotation."""
    from fluctara.cymatics.generator import CymaticsGenerator

    return CymaticsGenerator(resolution=req.resolution).chladni(req.m, req.n, req.frequency)


@router.post("/faraday")
def generate_faraday(
    frequency: Annotated[float, Query(ge=0, le=20000, allow_inf_nan=False)] = 80.0,
    amplitude: Annotated[float, Query(ge=0, le=1, allow_inf_nan=False)] = 0.8,
    viscosity: Annotated[float, Query(ge=0, le=100, allow_inf_nan=False)] = 0.1,
    resolution: Annotated[int, Query(ge=8, le=256)] = 128,
) -> dict[str, Any]:
    """Return a polar artistic J0 field with actual amplitude and dimensionless damping."""
    from fluctara.cymatics.generator import CymaticsGenerator

    return CymaticsGenerator(resolution=resolution).faraday(frequency, amplitude, viscosity)


@router.post("/lissajous")
def generate_lissajous(req: LissajousRequest) -> dict[str, Any]:
    """Return inclusive-turn points, with phase in radians on x."""
    return _lazy().lissajous(req.freq_x, req.freq_y, req.phase, req.n_points)


@router.post("/oscilloscope")
def generate_oscilloscope(req: OscilloscopeRequest) -> dict[str, Any]:
    """Generate a declared tone example at exact sample times."""
    return _lazy().oscilloscope(req.frequencies, req.amplitudes, req.duration_ms, req.sample_rate)


@router.post("/spectrum")
def generate_spectrum(req: SpectrumRequest) -> dict[str, Any]:
    """Analyse exactly one supplied signal or explicit generated-tone source."""
    return _lazy().spectrum(
        signal=req.signal, frequencies=req.frequencies, sample_rate=req.sample_rate
    )


@router.get("/scpn/{layer}")
def scpn_pattern(
    layer: Annotated[int, Path(ge=1, le=16)],
    phase: Annotated[float, Query(ge=-1e6, le=1e6, allow_inf_nan=False)] = 0.0,
) -> dict[str, Any]:
    """Return a known static modal mapping and explicitly unapplied phase annotation."""
    return _lazy().scpn_mapped_pattern(layer, phase)


@router.get("/types")
def pattern_types() -> dict[str, list[str]]:
    """List the existing five stateless mathematical/signal generation operations."""
    return {"types": ["chladni", "faraday", "lissajous", "oscilloscope", "spectrum"]}
