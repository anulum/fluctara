# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGP Enhanced Standalone Compatibility (Batch E Phase 3)
"""Standalone-compatible /api/v2/cgp-enhanced/* routes.

Mirrors the contract surface of CCW Standalone
`cgp_transit_interpretations.py` — transit interpretation by
planet+aspect, retrograde info, daily forecasts, CCW session
recommendations, and reference catalogues.

**Caveats (lead first):**
- Closed-form stub only — there is NO real ephemeris computation, NO
  real astrological transit modelling. The planetary catalogues are
  short representative tables; the "interpretation" returns a
  generic envelope built from aspect+planet keywords.
- This is a contract shim for the CCW astrology recommender surface;
  it has NO scientific or predictive validity beyond contract shape.
- Tests verify SHAPE only — they do NOT verify astrological
  correctness.
"""

from __future__ import annotations

from copy import deepcopy
from enum import StrEnum
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, JsonValue

from fluctara.cosmic.tradition import TRADITION_DISCLAIMER

router = APIRouter(prefix="/api/v2/cgp-enhanced", tags=["cgp-enhanced"])


# -----------------------------------------------------------------------------
# Enums — match standalone cgp_transit_interpretations.py
# -----------------------------------------------------------------------------


class Planet(StrEnum):
    """Traditional planetary and luminary bodies supported by the CGP shim."""

    SUN = "sun"
    MOON = "moon"
    MERCURY = "mercury"
    VENUS = "venus"
    MARS = "mars"
    JUPITER = "jupiter"
    SATURN = "saturn"
    URANUS = "uranus"
    NEPTUNE = "neptune"
    PLUTO = "pluto"


class TransitAspect(StrEnum):
    """Major and quincunx angular aspects supported by transit readings."""

    CONJUNCTION = "conjunction"
    SEXTILE = "sextile"
    SQUARE = "square"
    TRINE = "trine"
    OPPOSITION = "opposition"
    QUINCUNX = "quincunx"


class CCWRecommendation(StrEnum):
    """Traditional session recommendation presets mapped from transit aspects."""

    DEEP_MEDITATION = "deep_meditation"
    ENERGIZING = "energizing"
    BALANCING = "balancing"
    CREATIVITY = "creativity"
    HEALING = "healing"
    FOCUS = "focus"
    EMOTIONAL_RELEASE = "emotional_release"
    SPIRITUAL_CONNECTION = "spiritual_connection"
    GROUNDING = "grounding"
    TRANSFORMATION = "transformation"


# -----------------------------------------------------------------------------
# Static catalogues — concise representative tables
# -----------------------------------------------------------------------------

_ASPECT_PROPERTIES: dict[str, dict[str, Any]] = {
    "conjunction": {
        "angle": 0,
        "orb": 8,
        "nature": "intensifying",
        "keywords": ["merging", "beginning", "intensity", "new cycle"],
    },
    "sextile": {
        "angle": 60,
        "orb": 6,
        "nature": "harmonious",
        "keywords": ["opportunity", "cooperation", "skill"],
    },
    "square": {
        "angle": 90,
        "orb": 8,
        "nature": "challenging",
        "keywords": ["tension", "action", "challenge"],
    },
    "trine": {
        "angle": 120,
        "orb": 8,
        "nature": "harmonious",
        "keywords": ["ease", "flow", "talent"],
    },
    "opposition": {
        "angle": 180,
        "orb": 8,
        "nature": "polarising",
        "keywords": ["awareness", "balance", "polarity"],
    },
    "quincunx": {
        "angle": 150,
        "orb": 3,
        "nature": "adjusting",
        "keywords": ["adjustment", "health", "adaptation"],
    },
}

_PLANET_MEANINGS: dict[str, dict[str, Any]] = {
    "sun": {
        "keywords": ["identity", "vitality", "purpose"],
        "domain": "core self",
        "transit_speed": "fast",
        "transit_duration_days": 1,
    },
    "moon": {
        "keywords": ["emotions", "needs", "instincts"],
        "domain": "inner emotional state",
        "transit_speed": "very_fast",
        "transit_duration_days": 0.25,
    },
    "mercury": {
        "keywords": ["communication", "thought"],
        "domain": "mind",
        "transit_speed": "fast",
        "transit_duration_days": 2,
    },
    "venus": {
        "keywords": ["love", "values", "beauty"],
        "domain": "relationships",
        "transit_speed": "fast",
        "transit_duration_days": 3,
    },
    "mars": {
        "keywords": ["action", "drive", "courage"],
        "domain": "willpower",
        "transit_speed": "moderate",
        "transit_duration_days": 7,
    },
    "jupiter": {
        "keywords": ["expansion", "wisdom"],
        "domain": "growth",
        "transit_speed": "slow",
        "transit_duration_days": 365,
    },
    "saturn": {
        "keywords": ["structure", "discipline"],
        "domain": "boundaries",
        "transit_speed": "very_slow",
        "transit_duration_days": 730,
    },
    "uranus": {
        "keywords": ["change", "innovation"],
        "domain": "awakening",
        "transit_speed": "very_slow",
        "transit_duration_days": 2557,
    },
    "neptune": {
        "keywords": ["dreams", "spirituality"],
        "domain": "mysticism",
        "transit_speed": "very_slow",
        "transit_duration_days": 5113,
    },
    "pluto": {
        "keywords": ["transformation", "power"],
        "domain": "regeneration",
        "transit_speed": "very_slow",
        "transit_duration_days": 7670,
    },
}

_RETROGRADE_INFO: dict[str, dict[str, Any]] = {
    "mercury": {
        "frequency_per_year": 3,
        "duration_days": 21,
        "common_themes": ["communication delays", "review old projects"],
    },
    "venus": {
        "frequency_per_year": 0.6,
        "duration_days": 42,
        "common_themes": ["relationship review", "value re-evaluation"],
    },
    "mars": {
        "frequency_per_year": 0.5,
        "duration_days": 75,
        "common_themes": ["energy redirection", "anger management"],
    },
    "jupiter": {
        "frequency_per_year": 1,
        "duration_days": 120,
        "common_themes": ["inner growth", "philosophical reflection"],
    },
    "saturn": {
        "frequency_per_year": 1,
        "duration_days": 140,
        "common_themes": ["restructure responsibilities"],
    },
    "uranus": {
        "frequency_per_year": 1,
        "duration_days": 155,
        "common_themes": ["inner awakening"],
    },
    "neptune": {
        "frequency_per_year": 1,
        "duration_days": 160,
        "common_themes": ["spiritual reflection"],
    },
    "pluto": {
        "frequency_per_year": 1,
        "duration_days": 165,
        "common_themes": ["deep inner transformation"],
    },
}

_CCW_TRANSIT_FREQUENCIES: dict[str, dict[str, Any]] = {
    "deep_meditation": {"hz": 4.5, "preset": "theta_deep"},
    "energizing": {"hz": 18.0, "preset": "beta_active"},
    "balancing": {"hz": 10.0, "preset": "alpha_calm"},
    "creativity": {"hz": 8.0, "preset": "alpha_creative"},
    "healing": {"hz": 7.83, "preset": "schumann"},
    "focus": {"hz": 14.0, "preset": "beta_focus"},
    "emotional_release": {"hz": 6.0, "preset": "theta_release"},
    "spiritual_connection": {"hz": 4.0, "preset": "theta_spiritual"},
    "grounding": {"hz": 2.5, "preset": "delta_grounding"},
    "transformation": {"hz": 5.0, "preset": "theta_transform"},
}


def _aspect_to_recommendation(aspect: TransitAspect) -> CCWRecommendation:
    """Map a validated transit aspect to its traditional session recommendation."""
    mapping = {
        TransitAspect.CONJUNCTION: CCWRecommendation.DEEP_MEDITATION,
        TransitAspect.SEXTILE: CCWRecommendation.CREATIVITY,
        TransitAspect.SQUARE: CCWRecommendation.GROUNDING,
        TransitAspect.TRINE: CCWRecommendation.BALANCING,
        TransitAspect.OPPOSITION: CCWRecommendation.EMOTIONAL_RELEASE,
        TransitAspect.QUINCUNX: CCWRecommendation.HEALING,
    }
    return mapping[aspect]


def _parse_planet(value: str) -> Planet:
    """Trim and resolve a case-insensitive planet identifier, or raise HTTP 400."""
    try:
        return Planet(value.strip().lower())
    except ValueError as exc:
        raise HTTPException(400, f"Invalid parameter: {value}") from exc


def _parse_aspect(value: str) -> TransitAspect:
    """Trim and resolve a case-insensitive transit aspect, or raise HTTP 400."""
    try:
        return TransitAspect(value.strip().lower())
    except ValueError as exc:
        raise HTTPException(400, f"Invalid parameter: {value}") from exc


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


class DailyForecastRequest(BaseModel):
    """Payload for traditional daily transit and retrograde forecast generation."""

    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)

    transits: list[dict[str, JsonValue]] = Field(default_factory=list)
    current_retrogrades: list[str] | None = None


# -----------------------------------------------------------------------------
# Routes
# -----------------------------------------------------------------------------


@router.get("/status")
def get_cgp_enhanced_status() -> dict[str, Any]:
    """Return the catalogues this surface serves and what its readings are."""
    return {
        "service": "cgp_enhanced_interpretations",
        "disclaimer": TRADITION_DISCLAIMER,
        "planets_supported": [p.value for p in Planet],
        "aspects_supported": [a.value for a in TransitAspect],
        "ccw_recommendations": [r.value for r in CCWRecommendation],
    }


@router.get("/interpret/{transit_planet}/{natal_planet}/{aspect}")
def get_transit_interpretation(
    transit_planet: str, natal_planet: str, aspect: str
) -> dict[str, Any]:
    """Return the traditional reading of one transit aspect, with its keywords."""
    t_planet = _parse_planet(transit_planet)
    n_planet = _parse_planet(natal_planet)
    asp = _parse_aspect(aspect)
    aspect_props = _ASPECT_PROPERTIES[asp.value]
    t_meaning = _PLANET_MEANINGS[t_planet.value]
    n_meaning = _PLANET_MEANINGS[n_planet.value]
    return {
        "transit_planet": t_planet.value,
        "natal_planet": n_planet.value,
        "aspect": asp.value,
        "aspect_nature": aspect_props["nature"],
        "summary": (
            f"{t_planet.value.title()} {asp.value} natal "
            f"{n_planet.value.title()} — "
            f"{aspect_props['nature']} influence on "
            f"{n_meaning['domain']}."
        ),
        "keywords": (list(aspect_props["keywords"]) + list(t_meaning["keywords"][:2])),
        "ccw_recommendation": _aspect_to_recommendation(asp).value,
        "disclaimer": TRADITION_DISCLAIMER,
    }


@router.get("/retrograde/{planet}")
def get_retrograde_info(planet: str) -> dict[str, Any]:
    """Return the traditional retrograde reading of one planet; 404 when there is none."""
    p = _parse_planet(planet)
    info = _RETROGRADE_INFO.get(p.value)
    if info is None:
        raise HTTPException(404, f"No retrograde info for {p.value}")
    return {"planet": p.value, **deepcopy(info), "disclaimer": TRADITION_DISCLAIMER}


@router.get("/retrogrades")
def get_all_retrograde_info() -> dict[str, Any]:
    """Return every planet's traditional retrograde reading."""
    return {
        "retrogrades": deepcopy(_RETROGRADE_INFO),
        "disclaimer": TRADITION_DISCLAIMER,
    }


@router.post("/daily-forecast")
def generate_daily_forecast(request: DailyForecastRequest) -> dict[str, Any]:
    """Summarise the transits the caller supplied and the practice they suggest by tradition."""
    valid_retrogrades: list[str] = []
    if request.current_retrogrades is not None:
        valid_retrogrades = list(
            dict.fromkeys(
                cleaned
                for raw in request.current_retrogrades
                if (cleaned := raw.strip().lower()) in _RETROGRADE_INFO
            )
        )
    transit_count = len(request.transits)
    return {
        "transit_count": transit_count,
        "current_retrogrades": valid_retrogrades,
        "summary": (
            f"{transit_count} active transits with {len(valid_retrogrades)} retrograde planets."
        ),
        "primary_recommendation": (
            CCWRecommendation.GROUNDING.value
            if valid_retrogrades
            else CCWRecommendation.BALANCING.value
        ),
        "session_count_recommended": min(transit_count + 1, 5),
        "disclaimer": TRADITION_DISCLAIMER,
    }


@router.get("/ccw-session/{transit_planet}/{natal_planet}/{aspect}")
def get_ccw_session_for_transit(
    transit_planet: str, natal_planet: str, aspect: str
) -> dict[str, Any]:
    """Return the session this aspect suggests by tradition, with its entrainment frequency."""
    t_planet = _parse_planet(transit_planet)
    n_planet = _parse_planet(natal_planet)
    asp = _parse_aspect(aspect)
    rec = _aspect_to_recommendation(asp)
    freq = _CCW_TRANSIT_FREQUENCIES[rec.value]
    return {
        "transit_planet": t_planet.value,
        "natal_planet": n_planet.value,
        "aspect": asp.value,
        "recommendation": rec.value,
        "frequency_hz": freq["hz"],
        "preset": freq["preset"],
        "duration_minutes": 30,
        "session_intent": (
            f"Align with {asp.value} energy between {t_planet.value} and {n_planet.value}."
        ),
        "disclaimer": TRADITION_DISCLAIMER,
    }


@router.get("/ccw-frequencies")
def get_all_ccw_frequencies() -> dict[str, Any]:
    """Return the entrainment frequency and preset offered for each recommendation."""
    return deepcopy(_CCW_TRANSIT_FREQUENCIES)


@router.get("/aspect-properties")
def get_aspect_properties() -> dict[str, Any]:
    """Return the traditional nature and keywords of each aspect."""
    return deepcopy(_ASPECT_PROPERTIES)


@router.get("/planet-meanings")
def get_planet_meanings() -> dict[str, Any]:
    """Return the traditional domain and keywords of each planet."""
    return deepcopy(_PLANET_MEANINGS)
