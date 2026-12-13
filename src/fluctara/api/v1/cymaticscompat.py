# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Standalone cymatic images and selection metadata
"""Serve standalone-compatible mathematical stills under /api/v3/cymatics.

Use the shared field generators and study palettes. Legacy frequency labels,
wavelengths and mode estimates are display heuristics. The colour field and
route spellings follow the standalone wire contract.
"""

from __future__ import annotations

import base64
from enum import StrEnum
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

from fluctara.cymatics.catalogue import FrequencyPreset, cymatics_catalogue
from fluctara.cymatics.compat_png import plate_modes, render_png
from fluctara.cymatics.studies import ColourScheme as ColorScheme

router = APIRouter(prefix="/api/v3/cymatics", tags=["cymatics"])


# -----------------------------------------------------------------------------
# Enums — match standalone cymatics_visualizer
# -----------------------------------------------------------------------------


class CymaticMedium(StrEnum):
    """Legacy media names for the five mathematical still styles."""

    CHLADNI_PLATE = "chladni"
    WATER = "water"
    MEMBRANE = "membrane"
    SAND = "sand"
    THREE_D = "3d"


_PRESETS = {item.id: item for item in cymatics_catalogue().presets}

_MEDIA_TYPES: list[dict[str, str]] = [
    {
        "id": "chladni",
        "name": "Chladni Plate",
        "description": "Plate modes with bright nodal lines",
        "best_for": "All frequencies, classic cymatics",
    },
    {
        "id": "water",
        "name": "Water Surface",
        "description": "Bessel rings with a threefold angular pattern",
        "best_for": "Low to mid frequencies, organic patterns",
    },
    {
        "id": "membrane",
        "name": "Membrane (Tonoscope)",
        "description": "Flexible membrane as used by Hans Jenny",
        "best_for": "Voice frequencies, circular patterns",
    },
    {
        "id": "sand",
        "name": "Sand Mandala",
        "description": "Sand-inspired mandala with radial symmetry",
        "best_for": "Complex patterns, sacred geometry",
    },
    {
        "id": "3d",
        "name": "3D Standing Waves",
        "description": "Shaded relief of a standing wave",
        "best_for": "Viewing plate gradients",
    },
]

_COLOR_SCHEMES: list[dict[str, str]] = [
    {
        "id": "classic",
        "name": "Classic",
        "description": "Black background with white nodal lines",
    },
    {
        "id": "water",
        "name": "Water",
        "description": "Blue-cyan water tones",
    },
    {
        "id": "golden",
        "name": "Golden",
        "description": "Golden ratio inspired warm tones",
    },
    {
        "id": "thermal",
        "name": "Thermal",
        "description": "Heat map style (blue to red)",
    },
    {
        "id": "chakra",
        "name": "Chakra",
        "description": "Rainbow spectrum for chakra frequencies",
    },
    {
        "id": "scpn",
        "name": "SCPN",
        "description": "SCPN layer-inspired purple-blue-green",
    },
]


# -----------------------------------------------------------------------------
# Helpers
# -----------------------------------------------------------------------------


def _classify_brainwave(frequency_hz: float) -> str:
    """Label a validated frequency using the standalone band boundaries."""
    if frequency_hz < 4.0:
        return "delta"
    if frequency_hz < 8.0:
        return "theta"
    if frequency_hz < 14.0:
        return "alpha"
    if frequency_hz < 30.0:
        return "beta"
    if frequency_hz < 100.0:
        return "gamma"
    return "audible"


def _frequency_info(frequency_hz: float) -> dict[str, Any]:
    """Report heuristic mode numbers, wavelength and a frequency label."""
    m, n = plate_modes(frequency_hz)
    # Faraday wavelength approx (water surface, c ≈ 1500 mm/s)
    faraday_wavelength_mm = round(1500.0 / max(0.5, frequency_hz), 3)
    # Symmetry order — heuristic
    symmetry_order = max(2, m + n)
    # Complexity index
    complexity_index = min(10, int(frequency_hz**0.2) + 1)
    return {
        "chladni_modes": {"m": m, "n": n},
        "faraday_wavelength_mm": faraday_wavelength_mm,
        "symmetry_order": symmetry_order,
        "complexity_index": complexity_index,
        "brainwave_band": _classify_brainwave(frequency_hz),
    }


def _preset(preset_name: str) -> FrequencyPreset:
    """Resolve a catalogue name or report a missing standalone selection."""
    preset = _PRESETS.get(preset_name)
    if preset is None:
        raise HTTPException(404, f"Preset not found: {preset_name}")
    return preset


def _parse_medium(value: str) -> str:
    """Use the classic plate when the supplied medium is unknown."""
    try:
        return CymaticMedium(value).value
    except ValueError:
        return CymaticMedium.CHLADNI_PLATE.value


def _parse_color(value: str) -> ColorScheme:
    """Resolve a palette with the standalone greyscale fallback."""
    try:
        return ColorScheme(value)
    except ValueError:
        return ColorScheme.CLASSIC


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


class CymaticsGenerateRequest(BaseModel):
    """Select the drive, display medium, palette and square resolution."""

    frequency_hz: float = Field(..., ge=0.5, le=20000)
    medium: str = "chladni"
    color_scheme: str = "classic"
    resolution: int = Field(512, ge=64, le=2048)


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------


@router.get("/status")
def cymatics_status() -> dict[str, Any]:
    """Report supported choices and the size of the shared preset catalogue."""
    return {
        "status": "operational",
        "engine": "Cymatics Visualiser",
        "version": "1.0.0",
        "pil_available": False,
        "supported_media": [m.value for m in CymaticMedium],
        "supported_colors": [c.value for c in ColorScheme],
        "preset_count": len(_PRESETS),
    }


@router.post("/generate")
def generate_cymatics(request: CymaticsGenerateRequest) -> dict[str, Any]:
    """Return an indexed PNG encoded as base64 with the resolved selection."""
    medium = _parse_medium(request.medium)
    color = _parse_color(request.color_scheme)
    return {
        "success": True,
        "frequency_hz": request.frequency_hz,
        "medium": medium,
        "color_scheme": color,
        "resolution": request.resolution,
        "image_base64": base64.b64encode(
            render_png(request.frequency_hz, medium, color, request.resolution)
        ).decode("ascii"),
        "image_format": "png",
        "pattern_info": _frequency_info(request.frequency_hz),
    }


_PNG_RESPONSES: dict[int | str, dict[str, Any]] = {
    200: {"content": {"image/png": {"schema": {"type": "string", "format": "binary"}}}}
}


@router.get("/generate/image", response_class=Response, responses=_PNG_RESPONSES)
def generate_cymatics_image(
    frequency_hz: float = Query(..., ge=0.5, le=20000),
    medium: str = Query("chladni"),
    color_scheme: str = Query("classic"),
    resolution: int = Query(512, ge=64, le=2048),
) -> Response:
    """Render a downloadable still using the same defaults as JSON generation."""
    png = render_png(frequency_hz, _parse_medium(medium), _parse_color(color_scheme), resolution)
    return Response(content=png, media_type="image/png")


@router.get("/presets")
def list_presets() -> dict[str, Any]:
    """List the shared frequencies and palettes under their standalone keys."""
    presets = [
        {
            "name": name,
            "frequency_hz": data.frequency_hz,
            "color_scheme": data.colour_scheme,
            "category": data.category,
        }
        for name, data in _PRESETS.items()
    ]
    return {
        "total": len(presets),
        "presets": presets,
        "categories": ["brainwave", "solfeggio", "chakra", "special"],
    }


@router.get("/presets/{preset_name}")
def get_preset(preset_name: str) -> dict[str, Any]:
    """Return a named frequency with its display palette and mode estimates."""
    preset = _preset(preset_name)
    return {
        "name": preset_name,
        "frequency_hz": preset.frequency_hz,
        "color_scheme": preset.colour_scheme,
        "pattern_info": _frequency_info(preset.frequency_hz),
    }


@router.get("/presets/{preset_name}/image", response_class=Response, responses=_PNG_RESPONSES)
def get_preset_image(
    preset_name: str,
    medium: str = Query("chladni"),
    resolution: int = Query(512, ge=64, le=2048),
) -> Response:
    """Render a preset with its assigned palette and the requested medium."""
    preset = _preset(preset_name)
    png = render_png(preset.frequency_hz, _parse_medium(medium), preset.colour_scheme, resolution)
    return Response(content=png, media_type="image/png")


@router.get("/frequency/{frequency_hz}")
def frequency_info(frequency_hz: float) -> dict[str, Any]:
    """Return display estimates or HTTP 400 for out-of-range and non-finite input."""
    if not 0.5 <= frequency_hz <= 20000:
        raise HTTPException(400, "Frequency must be between 0.5 and 20000 Hz")
    return {
        "frequency_hz": frequency_hz,
        **_frequency_info(frequency_hz),
    }


@router.get("/media")
def list_media_types() -> dict[str, Any]:
    """Describe the available mathematical representations of each medium."""
    return {"media_types": list(_MEDIA_TYPES)}


@router.get("/colors")
def list_color_schemes() -> dict[str, Any]:
    """Describe the colour schemes available on both generation routes."""
    return {"color_schemes": list(_COLOR_SCHEMES)}
