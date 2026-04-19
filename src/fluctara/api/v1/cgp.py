# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGP
"""Cosmic Geometry Protocol API — score, temporal forecast, transits,
realtime ephemeris, CCW modulation and cosmic-context aggregation.

Space-weather alerts, group sessions, educational content, knowledge
base, brain coach, and CGM reports used to live in this file; each is
now a standalone module with a single responsibility.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timedelta
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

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


# --- CCW modulation + cosmic context --------------------------------------
#
# Ports the /cgp/modulation, /cgp/ccw-modulation, /cgp/cosmic-context,
# /cgp/alignments endpoints from CCW_STANDALONE on top of
# `fluctara.cosmic.astrology.all_positions`. The CCW Babylon integration
# produced the same response shape by combining current positions +
# transit harmony + space-weather.
#
# HEURISTIC v0 — the coefficients in `cgp_modulation`,
# `cgp_ccw_modulation`, and `cgp_cosmic_context` (0.08, 0.12, 0.018,
# 1.5, etc.) are first-pass scaling factors chosen to produce a
# response in the CCW range, NOT derived from a specific published
# model. The original CCW `cgp_babylon_integration.CosmicInfluence`
# module (527 LoC) blends skyfield positions with space-weather
# K-index and Babylon world-state weightings that we have not yet
# reproduced. Calibration against CCW output is a TODO before these
# routes are relied on for any clinical decision.


def _harmony_score_from_aspects(aspects: Any) -> float:
    """Map aspect list to a 0–1 harmony ratio (balanced trines vs squares)."""
    harmonic = {"trine", "sextile", "conjunction"}
    tense = {"square", "opposition"}
    h = 0.0
    t = 0.0
    for a in aspects:
        atype = getattr(a, "aspect_type", None) or (
            a.get("aspect_type") if isinstance(a, dict) else None
        )
        strength = getattr(a, "strength", None) or (
            a.get("strength") if isinstance(a, dict) else 0.0
        )
        if atype in harmonic:
            h += float(strength or 0.0)
        elif atype in tense:
            t += float(strength or 0.0)
    total = h + t
    if total == 0:
        return 0.5
    return max(0.0, min(1.0, h / total))


def _lunar_snapshot() -> dict[str, Any]:
    import math

    from fluctara.cosmic.astrology import Planet, all_positions

    positions = all_positions(datetime.utcnow())
    sun_lon = positions[Planet.SUN].longitude
    moon_lon = positions[Planet.MOON].longitude
    phase_angle = (moon_lon - sun_lon) % 360
    illumination = 0.5 * (1 - math.cos(math.radians(phase_angle)))
    return {
        "phase_angle_deg": round(phase_angle, 4),
        "illumination": round(illumination, 4),
        "phase_name": _moon_phase_name(phase_angle),
    }


@cgp_router.get("/modulation")
async def cgp_modulation() -> dict[str, Any]:
    """Generic modulation parameters from the current cosmic snapshot.

    Returns the same response shape CCW exposed at `/cgp/modulation`:
    carrier, binaural, and lunar envelope multipliers derived from live
    positions + aspect harmony.
    """
    from fluctara.cosmic.astrology import Planet, all_positions, detect_aspects

    positions = all_positions(datetime.utcnow())
    aspects = detect_aspects(positions, include_minor=False)
    harmony = _harmony_score_from_aspects(aspects)
    lunar = _lunar_snapshot()

    # Higher harmony + higher illumination → warmer / wider carrier window
    carrier_modulation = 1.0 + 0.08 * (harmony - 0.5)
    binaural_modulation = 1.0 + 0.12 * (harmony - 0.5) * lunar["illumination"]
    lunar_envelope = 0.5 + 0.5 * lunar["illumination"]

    return {
        "status": "ok",
        "modulation": {
            "carrier_multiplier": round(carrier_modulation, 4),
            "binaural_multiplier": round(binaural_modulation, 4),
            "lunar_envelope": round(lunar_envelope, 4),
            "harmony_score": round(harmony, 4),
            "dominant_planet": positions[Planet.SUN].sign.value,
            "aspect_count": len(aspects),
        },
    }


@cgp_router.get("/ccw-modulation")
async def cgp_ccw_modulation(
    base_carrier: float = 432.0, base_binaural: float = 10.0
) -> dict[str, Any]:
    """CCW-aware modulation: apply the cosmic modulation to user-supplied
    carrier + binaural targets. Mirrors CCW's
    `get_ccw_cosmic_modulation(base_carrier, base_binaural)`.
    """
    from fluctara.cosmic.astrology import all_positions, detect_aspects

    positions = all_positions(datetime.utcnow())
    aspects = detect_aspects(positions, include_minor=False)
    harmony = _harmony_score_from_aspects(aspects)
    lunar = _lunar_snapshot()

    # Carrier tension pulls towards 432 Hz (harmonic) or 440 Hz (tense)
    carrier_hz = base_carrier * (1.0 + 0.018 * (harmony - 0.5))
    # Binaural expands with illumination under tense aspects, contracts under
    # harmonic ones. Keeps binaural in [0.5 Hz, 40 Hz].
    beat_shift = (0.5 - harmony) * lunar["illumination"] * 1.5
    binaural_hz = max(0.5, min(40.0, base_binaural + beat_shift))

    return {
        "status": "ok",
        "modulation": {
            "carrier_hz": round(carrier_hz, 3),
            "binaural_hz": round(binaural_hz, 3),
            "harmony_score": round(harmony, 4),
            "lunar_illumination": lunar["illumination"],
            "lunar_phase": lunar["phase_name"],
            "base_carrier": base_carrier,
            "base_binaural": base_binaural,
        },
    }


@cgp_router.get("/cosmic-context")
async def cgp_cosmic_context() -> dict[str, Any]:
    """Complete cosmic context — CCW's Babylon-integration response shape."""
    from fluctara.cosmic.astrology import Planet, all_positions, detect_aspects

    now = datetime.utcnow()
    positions = all_positions(now)
    aspects = detect_aspects(positions)
    harmony = _harmony_score_from_aspects(aspects)
    lunar = _lunar_snapshot()
    sun = positions[Planet.SUN]
    moon = positions[Planet.MOON]

    alignments = {
        "sun_moon_angle_deg": round((moon.longitude - sun.longitude) % 360, 4),
        "harmony_score": round(harmony, 4),
        "aspect_count": len(aspects),
        "applying_aspects": sum(1 for a in aspects if a.applying),
    }
    overall_intensity = max(0.0, min(1.0, 0.3 + 0.4 * harmony + 0.3 * lunar["illumination"]))

    warnings: list[str] = []
    if harmony < 0.3:
        warnings.append("high_cosmic_tension")
    if lunar["illumination"] > 0.95:
        warnings.append("full_moon")
    if lunar["illumination"] < 0.05:
        warnings.append("new_moon")

    return {
        "status": "ok",
        "context": {
            "timestamp": now.isoformat() + "Z",
            "alignments": alignments,
            "overall_intensity": round(overall_intensity, 4),
            "warnings": warnings,
            "lunar": lunar,
            "dominant_sign": sun.sign.value,
        },
    }


@cgp_router.get("/alignments")
async def cgp_alignments() -> dict[str, Any]:
    """Alignment scores subset of cosmic-context."""
    ctx = (await cgp_cosmic_context())["context"]
    return {
        "status": "ok",
        "timestamp": ctx["timestamp"],
        "alignments": ctx["alignments"],
        "overall_intensity": ctx["overall_intensity"],
        "warnings": ctx["warnings"],
    }


@cgp_router.get("/realtime/space-weather")
async def cgp_realtime_space_weather() -> dict[str, Any]:
    """Proxy the Fluctara space-weather snapshot into the CCW response shape."""
    try:
        from fluctara.spaceweather.collector import SpaceWeatherCollector

        current = SpaceWeatherCollector().current()
        space_weather = {
            "kp_index": current.get("kp_index"),
            "solar_wind_kms": current.get("solar_wind_speed"),
            "activity_level": current.get("activity_level", "unknown"),
            "timestamp": current.get("timestamp"),
        }
    except Exception:
        space_weather = {
            "kp_index": None,
            "solar_wind_kms": None,
            "activity_level": "unavailable",
        }
    return {
        "status": "ok",
        "timestamp": datetime.utcnow().isoformat() + "Z",
        "space_weather": space_weather,
    }


# --- Temporal (natal + transits + progressions + returns) -----------------


class NatalRequest(BaseModel):
    birth_datetime: str = Field(..., description="ISO-8601 datetime, UTC")
    latitude: float = Field(0.0, ge=-90.0, le=90.0)
    longitude: float = Field(0.0, ge=-180.0, le=180.0)


def _parse_iso(s: str) -> datetime:
    try:
        if s.endswith("Z"):
            s = s[:-1] + "+00:00"
        return datetime.fromisoformat(s)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"invalid datetime: {s}") from exc


@cgp_router.post("/temporal/natal-chart")
async def cgp_temporal_natal(req: NatalRequest) -> dict[str, Any]:
    """Natal chart from a birth datetime + location."""
    from fluctara.cosmic.astrology import (
        all_positions,
        detect_aspects,
        whole_sign_houses,
    )

    dt = _parse_iso(req.birth_datetime).replace(tzinfo=None)
    positions = all_positions(dt)
    asc, mc, houses = whole_sign_houses(dt, req.latitude, req.longitude)
    aspects = detect_aspects(positions)
    return {
        "status": "ok",
        "birth_datetime": req.birth_datetime,
        "latitude": req.latitude,
        "longitude": req.longitude,
        "ascendant": round(asc, 4),
        "midheaven": round(mc, 4),
        "positions": {
            p.value: {
                "longitude": round(pos.longitude, 4),
                "sign": pos.sign.value,
                "degree_in_sign": round(pos.degree_in_sign, 4),
                "retrograde": pos.retrograde,
            }
            for p, pos in positions.items()
        },
        "houses": [
            {"number": h.number, "cusp": round(h.cusp, 4), "sign": h.sign.value} for h in houses
        ],
        "aspects": [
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


class TransitRequest(BaseModel):
    birth_datetime: str
    target_datetime: str | None = None
    latitude: float = Field(0.0, ge=-90.0, le=90.0)
    longitude: float = Field(0.0, ge=-180.0, le=180.0)


@cgp_router.post("/temporal/transits")
async def cgp_temporal_transits(req: TransitRequest) -> dict[str, Any]:
    """Transit aspects between a natal chart and the target moment."""
    from fluctara.cosmic.astrology import ASPECT_DEFS, all_positions

    natal_dt = _parse_iso(req.birth_datetime).replace(tzinfo=None)
    target_dt = (
        _parse_iso(req.target_datetime).replace(tzinfo=None)
        if req.target_datetime
        else datetime.utcnow()
    )
    natal = all_positions(natal_dt)
    transiting = all_positions(target_dt)

    hits: list[dict[str, Any]] = []
    for tp, t_pos in transiting.items():
        for np_, n_pos in natal.items():
            diff = abs(t_pos.longitude - n_pos.longitude)
            if diff > 180:
                diff = 360 - diff
            for atype, (angle, orb) in ASPECT_DEFS.items():
                error = abs(diff - angle)
                if error <= orb:
                    hits.append(
                        {
                            "transit_planet": tp.value,
                            "natal_planet": np_.value,
                            "aspect_type": atype,
                            "orb": round(error, 2),
                            "strength": round(1.0 - error / orb, 3),
                        }
                    )
    return {
        "status": "ok",
        "birth_datetime": req.birth_datetime,
        "target_datetime": target_dt.isoformat() + "Z",
        "transit_aspects": hits,
    }


@cgp_router.post("/temporal/progressions")
async def cgp_temporal_progressions(req: TransitRequest) -> dict[str, Any]:
    """Secondary progressions (day-for-a-year): map `target_datetime − birth`
    in days to the same number of years after birth."""
    from fluctara.cosmic.astrology import all_positions

    natal_dt = _parse_iso(req.birth_datetime).replace(tzinfo=None)
    target_dt = (
        _parse_iso(req.target_datetime).replace(tzinfo=None)
        if req.target_datetime
        else datetime.utcnow()
    )
    delta_years = (target_dt - natal_dt).total_seconds() / (365.25 * 86400)
    progressed_dt = natal_dt + timedelta(days=delta_years)
    progressed = all_positions(progressed_dt)
    return {
        "status": "ok",
        "birth_datetime": req.birth_datetime,
        "target_datetime": target_dt.isoformat() + "Z",
        "progressed_datetime": progressed_dt.isoformat() + "Z",
        "progressed_positions": {
            p.value: {
                "longitude": round(pos.longitude, 4),
                "sign": pos.sign.value,
                "degree_in_sign": round(pos.degree_in_sign, 4),
            }
            for p, pos in progressed.items()
        },
    }


@cgp_router.post("/temporal/returns")
async def cgp_temporal_returns(req: TransitRequest) -> dict[str, Any]:
    """Solar + lunar return timing within the next year of the target."""

    from fluctara.cosmic.astrology import Planet, all_positions

    natal_dt = _parse_iso(req.birth_datetime).replace(tzinfo=None)
    target_dt = (
        _parse_iso(req.target_datetime).replace(tzinfo=None)
        if req.target_datetime
        else datetime.utcnow()
    )
    natal = all_positions(natal_dt)
    natal_sun = natal[Planet.SUN].longitude
    natal_moon = natal[Planet.MOON].longitude

    # Scan day-by-day from target_dt for the next 365 days looking for the
    # longitude that matches natal_sun / natal_moon within 0.1°.
    solar_return: str | None = None
    lunar_return: str | None = None
    for day_offset in range(366):
        probe = target_dt + timedelta(days=day_offset)
        probe_pos = all_positions(probe)
        if (
            solar_return is None
            and abs(probe_pos[Planet.SUN].longitude - natal_sun) < 0.5
            or abs(abs(probe_pos[Planet.SUN].longitude - natal_sun) - 360) < 0.5
        ):
            solar_return = probe.isoformat() + "Z"
        # Moon cycles ~27.3 days so scan every day already catches the
        # first lunar return within one month.
        moon_diff = abs(probe_pos[Planet.MOON].longitude - natal_moon)
        if lunar_return is None and (moon_diff < 1.0 or abs(moon_diff - 360) < 1.0):
            lunar_return = probe.isoformat() + "Z"
        if solar_return and lunar_return:
            break

    return {
        "status": "ok",
        "birth_datetime": req.birth_datetime,
        "target_datetime": target_dt.isoformat() + "Z",
        "natal_sun_longitude": round(natal_sun, 4),
        "natal_moon_longitude": round(natal_moon, 4),
        "solar_return": solar_return,
        "lunar_return": lunar_return,
    }


@cgp_router.get("/temporal/future-aspects")
async def cgp_temporal_future_aspects(hours: int = 168) -> dict[str, Any]:
    """Upcoming aspects over the next `hours` hours (default 7 days)."""
    from fluctara.cosmic.astrology import (
        ASPECT_DEFS,
        all_positions,
        detect_aspects,
    )

    now = datetime.utcnow()
    horizon = min(max(hours, 1), 24 * 30)
    step_hours = max(1, horizon // 24)
    events: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for offset in range(0, horizon + 1, step_hours):
        dt = now + timedelta(hours=offset)
        positions = all_positions(dt)
        for asp in detect_aspects(positions, include_minor=False):
            key = (asp.planet1.value, asp.planet2.value, asp.aspect_type)
            if key in seen:
                continue
            if asp.orb <= ASPECT_DEFS[asp.aspect_type][1] * 0.3:
                # Peaking aspect within 30 % of orb — surface it
                seen.add(key)
                events.append(
                    {
                        "timestamp": dt.isoformat() + "Z",
                        "planet1": asp.planet1.value,
                        "planet2": asp.planet2.value,
                        "aspect_type": asp.aspect_type,
                        "orb": asp.orb,
                        "strength": asp.strength,
                    }
                )
    return {
        "status": "ok",
        "horizon_hours": horizon,
        "events": events,
    }


@cgp_router.get("/temporal/significant-dates")
async def cgp_temporal_significant_dates(
    days_ahead: int = 90,
) -> dict[str, Any]:
    """Surface new / full moons and station points over the next `days_ahead`
    days."""

    from fluctara.cosmic.astrology import Planet, all_positions

    now = datetime.utcnow()
    horizon = min(max(days_ahead, 1), 365)
    events: list[dict[str, Any]] = []
    prev_phase_bucket: str | None = None
    for day in range(horizon + 1):
        dt = now + timedelta(days=day)
        positions = all_positions(dt)
        sun_lon = positions[Planet.SUN].longitude
        moon_lon = positions[Planet.MOON].longitude
        phase = (moon_lon - sun_lon) % 360
        bucket = _moon_phase_name(phase)
        if bucket in {"new_moon", "full_moon"} and bucket != prev_phase_bucket:
            events.append(
                {
                    "timestamp": dt.isoformat() + "Z",
                    "type": bucket,
                    "phase_angle_deg": round(phase, 2),
                }
            )
            prev_phase_bucket = bucket
        elif bucket not in {"new_moon", "full_moon"}:
            prev_phase_bucket = None
    return {
        "status": "ok",
        "days_ahead": horizon,
        "events": events,
    }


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
