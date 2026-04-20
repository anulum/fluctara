# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGP
"""Cosmic Geometry Protocol API — score, temporal forecast, transits,
realtime ephemeris.

Space-weather alerts, group sessions, educational content, knowledge
base, brain coach, and CGM reports used to live in this file; each
is now a standalone module with a single responsibility (see
`spaceweatheralerts.py`, `groupsessions.py`, `educational.py`,
`knowledgebase.py`, `braincoach.py`, `cgmreports.py`).
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime
from typing import Any

from fastapi import APIRouter

# --- CGP ---
cgp_router = APIRouter(prefix="/api/v1/cgp", tags=["cgp"])


@cgp_router.get("/score")
async def cgp_score() -> Any:
    from fluctara.cosmic.cgp import calculate_cgp

    return asdict(calculate_cgp())


@cgp_router.get("/temporal")
async def cgp_temporal(hours: int = 24, step: int = 1) -> list[dict[str, Any]]:
    from fluctara.cosmic.cgp import calculate_temporal_cgp

    scores = calculate_temporal_cgp(datetime.utcnow(), hours, step)
    return [asdict(s) for s in scores]


@cgp_router.get("/transits")
async def cgp_transits() -> list[dict[str, Any]]:
    from fluctara.cosmic.cgp import interpret_transits

    return [asdict(t) for t in interpret_transits()]


def _moon_phase_name(angle_deg: float) -> str:
    """Classify a 0–360° sun-moon angle into one of eight phase buckets."""
    if angle_deg < 0:
        angle_deg = (angle_deg % 360 + 360) % 360
    if angle_deg < 22.5 or angle_deg >= 337.5:
        return "new_moon"
    if angle_deg < 67.5:
        return "waxing_crescent"
    if angle_deg < 112.5:
        return "first_quarter"
    if angle_deg < 157.5:
        return "waxing_gibbous"
    if angle_deg < 202.5:
        return "full_moon"
    if angle_deg < 247.5:
        return "waning_gibbous"
    if angle_deg < 292.5:
        return "last_quarter"
    return "waning_crescent"


@cgp_router.get("/realtime/status")
async def cgp_realtime_status() -> dict[str, Any]:
    """Provider status — flags which ephemeris layer is active.

    Fluctara ships a native low-precision ephemeris in
    `fluctara.cosmic.astrology`. A high-precision Skyfield path is
    possible but optional; the status endpoint reports which is in
    use so the UI can show a precision hint.
    """
    import importlib.util

    skyfield = importlib.util.find_spec("skyfield") is not None
    return {
        "provider": "fluctara.cosmic.astrology",
        "method": "skyfield" if skyfield else "native_low_precision",
        "skyfield_available": skyfield,
        "last_update": datetime.utcnow().isoformat() + "Z",
    }


@cgp_router.get("/realtime/positions")
async def cgp_realtime_positions() -> dict[str, Any]:
    """Live ecliptic longitudes for every tracked planet."""
    from fluctara.cosmic.astrology import all_positions

    now = datetime.utcnow()
    positions = all_positions(now)
    return {
        "status": "ok",
        "timestamp": now.isoformat() + "Z",
        "positions": {
            planet.value: {
                "longitude": round(pos.longitude, 4),
                "sign": pos.sign.value,
                "degree_in_sign": round(pos.degree_in_sign, 4),
                "retrograde": pos.retrograde,
                "speed": round(pos.speed, 4),
            }
            for planet, pos in positions.items()
        },
    }


@cgp_router.get("/realtime/lunar")
async def cgp_realtime_lunar() -> dict[str, Any]:
    """Moon phase, illumination, angular distance from the sun.

    Illumination follows the standard formula
    `0.5 * (1 − cos(phase_angle))` which is a good approximation for
    the visible fraction of the lunar disc from Earth.
    """
    import math

    from fluctara.cosmic.astrology import Planet, all_positions

    now = datetime.utcnow()
    positions = all_positions(now)
    sun_lon = positions[Planet.SUN].longitude
    moon_lon = positions[Planet.MOON].longitude
    phase_angle = (moon_lon - sun_lon) % 360
    illumination = 0.5 * (1 - math.cos(math.radians(phase_angle)))
    return {
        "status": "ok",
        "timestamp": now.isoformat() + "Z",
        "lunar": {
            "sun_longitude": round(sun_lon, 4),
            "moon_longitude": round(moon_lon, 4),
            "phase_angle_deg": round(phase_angle, 4),
            "illumination": round(illumination, 4),
            "phase_name": _moon_phase_name(phase_angle),
            "sign": positions[Planet.MOON].sign.value,
            "retrograde": positions[Planet.MOON].retrograde,
        },
    }


@cgp_router.get("/realtime/aspects")
async def cgp_realtime_aspects(include_minor: bool = True) -> dict[str, Any]:
    """Every active aspect between tracked planets (within orb)."""
    from fluctara.cosmic.astrology import all_positions, detect_aspects

    now = datetime.utcnow()
    positions = all_positions(now)
    aspects = detect_aspects(positions, include_minor=include_minor)
    return {
        "status": "ok",
        "timestamp": now.isoformat() + "Z",
        "current_aspects": [
            {
                "planet1": a.planet1.value,
                "planet2": a.planet2.value,
                "aspect_type": a.aspect_type,
                "orb": a.orb,
                "applying": a.applying,
                "strength": a.strength,
            }
            for a in aspects
        ],
    }


@cgp_router.get("/realtime/complete")
async def cgp_realtime_complete() -> dict[str, Any]:
    """Bundle positions + lunar + aspects + score in one payload."""
    import math

    from fluctara.cosmic.astrology import Planet, all_positions, detect_aspects
    from fluctara.cosmic.cgp import calculate_cgp

    now = datetime.utcnow()
    positions = all_positions(now)
    aspects = detect_aspects(positions)
    sun_lon = positions[Planet.SUN].longitude
    moon_lon = positions[Planet.MOON].longitude
    phase_angle = (moon_lon - sun_lon) % 360
    illumination = 0.5 * (1 - math.cos(math.radians(phase_angle)))
    score = calculate_cgp()
    return {
        "status": "ok",
        "timestamp": now.isoformat() + "Z",
        "positions": {
            planet.value: {
                "longitude": round(pos.longitude, 4),
                "sign": pos.sign.value,
                "degree_in_sign": round(pos.degree_in_sign, 4),
                "retrograde": pos.retrograde,
                "speed": round(pos.speed, 4),
            }
            for planet, pos in positions.items()
        },
        "lunar": {
            "phase_angle_deg": round(phase_angle, 4),
            "illumination": round(illumination, 4),
            "phase_name": _moon_phase_name(phase_angle),
        },
        "current_aspects": [
            {
                "planet1": a.planet1.value,
                "planet2": a.planet2.value,
                "aspect_type": a.aspect_type,
                "orb": a.orb,
                "applying": a.applying,
                "strength": a.strength,
            }
            for a in aspects
        ],
        "score": asdict(score),
    }
