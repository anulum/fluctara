# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cymatics Standalone Compatibility (Batch E Phase 3)
"""Standalone-compatible /api/v3/cymatics/* routes.

Mirrors the contract surface of CCW Standalone
`add_cymatics_endpoints.py` — cymatics pattern generation, frequency
info, presets catalogue, media types, and colour schemes.

**Caveats (lead first):**
- Closed-form stub only — there is NO real Chladni / Faraday wave
  simulation, NO real PIL image rendering. The /generate endpoints
  return a 1×1 transparent PNG placeholder; the /generate/image
  endpoint returns the same as `image/png`. Pattern info is
  derived from frequency via simple closed-form formulae (mode
  numbers, brainwave-band classification).
- The static preset and media catalogues mirror the standalone
  shapes but are kept short.
- The fluctara `/api/v1/cymatics/*` router (chladni / faraday /
  lissajous) uses a real CymaticsGenerator — this compat shim does
  NOT call it.
- Tests verify SHAPE only — they do NOT verify physical wave
  behaviour or image fidelity.

**Contract-locked American spellings:** the `/colors` URL path,
the `color_scheme` request/response field, the `_COLOR_SCHEMES`
catalogue key, and the `"color"` preset metadata key all use
American spelling because they MUST match the standalone
contract exactly. Internal helpers and prose comments use
British (`colour`).
"""

from __future__ import annotations

import base64
from enum import StrEnum
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v3/cymatics", tags=["cymatics"])


# -----------------------------------------------------------------------------
# Enums — match standalone cymatics_visualizer
# -----------------------------------------------------------------------------


class CymaticMedium(StrEnum):
    CHLADNI_PLATE = "chladni"
    WATER = "water"
    MEMBRANE = "membrane"
    SAND = "sand"
    THREE_D = "3d"


class ColorScheme(StrEnum):
    CLASSIC = "classic"
    WATER = "water"
    GOLDEN = "golden"
    THERMAL = "thermal"
    CHAKRA = "chakra"
    SCPN = "scpn"


# -----------------------------------------------------------------------------
# Static catalogues
# -----------------------------------------------------------------------------

# 1×1 transparent PNG (smallest valid PNG, 67 bytes)
_TRANSPARENT_PNG = bytes.fromhex(
    "89504e470d0a1a0a0000000d49484452000000010000000108060000001f15c4"
    "890000000d49444154789c6300010000000500010d0a2db40000000049454e44"
    "ae426082"
)
_TRANSPARENT_PNG_B64 = base64.b64encode(_TRANSPARENT_PNG).decode()


_PRESETS: dict[str, dict[str, Any]] = {
    "delta_deep": {"freq": 2.5, "color": "scpn", "category": "brainwave"},
    "theta_meditate": {"freq": 6.0, "color": "scpn", "category": "brainwave"},
    "alpha_relax": {"freq": 10.0, "color": "scpn", "category": "brainwave"},
    "beta_focus": {"freq": 18.0, "color": "scpn", "category": "brainwave"},
    "gamma_insight": {"freq": 40.0, "color": "scpn", "category": "brainwave"},
    "solfeggio_528": {"freq": 528.0, "color": "golden", "category": "solfeggio"},
    "solfeggio_396": {"freq": 396.0, "color": "golden", "category": "solfeggio"},
    "root_chakra": {"freq": 256.0, "color": "chakra", "category": "chakra"},
    "heart_chakra": {"freq": 341.3, "color": "chakra", "category": "chakra"},
    "third_eye": {"freq": 426.7, "color": "chakra", "category": "chakra"},
    "schumann": {"freq": 7.83, "color": "water", "category": "special"},
}

_MEDIA_TYPES: list[dict[str, str]] = [
    {
        "id": "chladni",
        "name": "Chladni Plate",
        "description": "Metal plate with sand showing nodal patterns",
        "best_for": "All frequencies, classic cymatics",
    },
    {
        "id": "water",
        "name": "Water Surface",
        "description": "Faraday waves on water surface",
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
        "description": "Fine sand on vibrating surface",
        "best_for": "Complex patterns, sacred geometry",
    },
    {
        "id": "3d",
        "name": "3D Standing Waves",
        "description": "Three-dimensional wave simulation",
        "best_for": "Immersive visualisation, WebXR",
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
    """Closed-form cymatic property derivation — NOT a real model."""
    # Chladni mode estimates: m, n based on frequency band
    m = max(1, int(frequency_hz**0.25) % 12 + 1)
    n = max(1, int(frequency_hz**0.3) % 12 + 1)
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


def _parse_medium(value: str) -> str:
    try:
        return CymaticMedium(value).value
    except ValueError:
        return CymaticMedium.CHLADNI_PLATE.value


def _parse_color(value: str) -> str:
    try:
        return ColorScheme(value).value
    except ValueError:
        return ColorScheme.CLASSIC.value


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


class CymaticsGenerateRequest(BaseModel):
    frequency_hz: float = Field(..., ge=0.5, le=20000)
    medium: str = "chladni"
    color_scheme: str = "classic"
    resolution: int = Field(512, ge=64, le=2048)


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------


@router.get("/status")
def cymatics_status() -> dict[str, Any]:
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
    medium = _parse_medium(request.medium)
    color = _parse_color(request.color_scheme)
    return {
        "success": True,
        "frequency_hz": request.frequency_hz,
        "medium": medium,
        "color_scheme": color,
        "resolution": request.resolution,
        "image_base64": _TRANSPARENT_PNG_B64,
        "image_format": "png",
        "pattern_info": _frequency_info(request.frequency_hz),
    }


@router.get("/generate/image")
def generate_cymatics_image(
    frequency_hz: float = Query(..., ge=0.5, le=20000),
    medium: str = Query("chladni"),
    color_scheme: str = Query("classic"),
    resolution: int = Query(512, ge=64, le=2048),
) -> Response:
    _parse_medium(medium)
    _parse_color(color_scheme)
    return Response(content=_TRANSPARENT_PNG, media_type="image/png")


@router.get("/presets")
def list_presets() -> dict[str, Any]:
    presets = [
        {
            "name": name,
            "frequency_hz": data["freq"],
            "color_scheme": data["color"],
            "category": data["category"],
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
    preset = _PRESETS.get(preset_name)
    if preset is None:
        raise HTTPException(404, f"Preset not found: {preset_name}")
    return {
        "name": preset_name,
        "frequency_hz": preset["freq"],
        "color_scheme": preset["color"],
        "pattern_info": _frequency_info(preset["freq"]),
    }


@router.get("/presets/{preset_name}/image")
def get_preset_image(
    preset_name: str,
    medium: str = Query("chladni"),
    resolution: int = Query(512, ge=64, le=2048),
) -> Response:
    if preset_name not in _PRESETS:
        raise HTTPException(404, f"Preset not found: {preset_name}")
    _parse_medium(medium)
    return Response(content=_TRANSPARENT_PNG, media_type="image/png")


@router.get("/frequency/{frequency_hz}")
def frequency_info(frequency_hz: float) -> dict[str, Any]:
    if frequency_hz < 0.5 or frequency_hz > 20000:
        raise HTTPException(400, "Frequency must be between 0.5 and 20000 Hz")
    return {
        "frequency_hz": frequency_hz,
        **_frequency_info(frequency_hz),
    }


@router.get("/media")
def list_media_types() -> dict[str, Any]:
    return {"media_types": list(_MEDIA_TYPES)}


@router.get("/colors")
def list_color_schemes() -> dict[str, Any]:
    return {"color_schemes": list(_COLOR_SCHEMES)}
