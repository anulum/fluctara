# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGP
"""Cosmic Geometry Protocol forecasts and observations.

Cosmic Geometry Protocol API — score, temporal forecast, transits, verified temporal
charts, and realtime ephemeris.

Space-weather alerts, group sessions, educational content, knowledge
base, brain coach, and CGM reports used to live in this file; each
is now a standalone module with a single responsibility (see
`spaceweatheralerts.py`, `groupsessions.py`, `educational.py`,
`knowledgebase.py`, `braincoach.py`, `cgmreports.py`).
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

if TYPE_CHECKING:
    from fluctara.cosmic.astrology import PositionSeries

# --- CGP ---
cgp_router = APIRouter(prefix="/api/v1/cgp", tags=["cgp"])


class NatalChartRequest(BaseModel):
    """Birth moment and place for a chart; a naive datetime is read as UTC."""

    natal_datetime: datetime
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    house_system: Literal["whole_sign", "equal"] = "whole_sign"


class TransitsRequest(BaseModel):
    """Birth moment and the moment whose positions aspect it."""

    natal_datetime: datetime
    transit_datetime: datetime


class ProgressionsRequest(BaseModel):
    """Birth data and age for secondary progressions (one day after birth per year of life)."""

    natal_datetime: datetime
    latitude: float = Field(..., ge=-90.0, le=90.0)
    longitude: float = Field(..., ge=-180.0, le=180.0)
    age_years: float = Field(..., ge=0.0, le=120.0)
    house_system: Literal["whole_sign", "equal"] = "whole_sign"


class ReturnsRequest(BaseModel):
    """Birth moment and the scan window for the next solar and lunar return."""

    natal_datetime: datetime
    scan_days: int = Field(default=366, ge=1, le=366)
    step_hours: int = Field(default=6, ge=1, le=24)


def _now_utc() -> datetime:
    return datetime.now(UTC)


def _normalise_datetime(dt: datetime) -> datetime:
    """Read a naive datetime as UTC; an aware one keeps its offset."""
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=UTC)


def _scan_moments(start: datetime, horizon_days: int, step_hours: int) -> list[datetime]:
    """Moments from ``start`` to ``start + horizon_days`` inclusive, ``step_hours`` apart."""
    return [
        start + timedelta(hours=offset_hours)
        for offset_hours in range(0, horizon_days * 24 + 1, step_hours)
    ]


def _ephemeris_record(series: PositionSeries) -> dict[str, Any]:
    """Provenance of a position series: source, SPK file and extrapolated bodies."""
    return {
        "source": series.source.value,
        "kernel": series.kernel,
        "extrapolated_bodies": list(series.extrapolated),
    }


def _angular_separation(lon_a: float, lon_b: float) -> float:
    diff = abs(lon_a - lon_b) % 360
    return diff if diff <= 180 else 360 - diff


_ASPECT_ANGLES = {
    "conjunction": 0.0,
    "opposition": 180.0,
    "trine": 120.0,
    "square": 90.0,
    "sextile": 60.0,
    "quincunx": 150.0,
    "semisextile": 30.0,
}


def _match_aspect(separation: float, include_minor: bool = True) -> tuple[str, float, float] | None:
    from fluctara.cosmic.astrology import ASPECT_DEFS

    for aspect_type, (angle, orb) in ASPECT_DEFS.items():
        if not include_minor and aspect_type in {"quincunx", "semisextile"}:
            continue
        error = abs(separation - angle)
        if error <= orb:
            return aspect_type, orb, round(1.0 - error / orb, 3)
    return None


def _chart_payload(
    dt: datetime,
    latitude: float,
    longitude: float,
    house_system: str,
) -> dict[str, Any]:
    from fluctara.cosmic.astrology import AstrologyCalculator

    engine = AstrologyCalculator()
    chart = engine.calculate_chart(
        _normalise_datetime(dt),
        latitude,
        longitude,
        house_system=house_system,
    )
    payload = engine.chart_to_dict(chart)
    payload["house_system"] = house_system
    payload["fixed_stars"] = engine.fixed_star_conjunctions(chart.positions, chart.dt)
    return payload


def _cross_aspects(
    source_dt: datetime,
    target_dt: datetime,
    include_minor: bool = True,
    source_label: str = "source",
    target_label: str = "target",
) -> list[dict[str, Any]]:
    """Aspects from every body at ``source_dt`` to every body at ``target_dt``."""
    from fluctara.cosmic.astrology import position_series

    series = position_series([_normalise_datetime(source_dt), _normalise_datetime(target_dt)])
    source_positions, target_positions = series.positions
    records: list[dict[str, Any]] = []
    for source_planet, source_pos in source_positions.items():
        for target_planet, target_pos in target_positions.items():
            separation = _angular_separation(source_pos.longitude, target_pos.longitude)
            matched = _match_aspect(separation, include_minor=include_minor)
            if matched is None:
                continue
            aspect_type, _, strength = matched
            records.append(
                {
                    f"{source_label}_body": source_planet.value,
                    f"{target_label}_body": target_planet.value,
                    "aspect_type": aspect_type,
                    "angle_deg": round(separation, 4),
                    "orb": round(abs(separation - _ASPECT_ANGLES[aspect_type]), 4),
                    "strength": strength,
                }
            )
    return records


def _best_return(
    natal_dt: datetime,
    body: str,
    scan_days: int,
    step_hours: int,
) -> dict[str, Any]:
    """Scan sample closest to the natal longitude of ``body``, excluding the natal moment itself.

    The scan starts one step after birth: the natal moment always matches itself with orb 0 and
    would otherwise be reported as the return.
    """
    from fluctara.cosmic.astrology import Planet, position_series

    natal = _normalise_datetime(natal_dt)
    moments = _scan_moments(natal, scan_days, step_hours)
    series = position_series(moments)
    planet = Planet(body)
    natal_lon = series.positions[0][planet].longitude
    candidates = [
        (_angular_separation(positions[planet].longitude, natal_lon), moment, positions)
        for moment, positions in zip(moments[1:], series.positions[1:], strict=True)
    ]
    orb, best_moment, best_positions = min(candidates, key=lambda candidate: candidate[0])
    return {
        "body": body,
        "natal_longitude": round(natal_lon, 4),
        "returned_longitude": round(best_positions[planet].longitude, 4),
        "best_datetime": best_moment.isoformat(),
        "orb": round(orb, 4),
        "scan_days": scan_days,
        "step_hours": step_hours,
        "ephemeris": _ephemeris_record(series),
    }


def _future_aspect_events(
    start_dt: datetime,
    horizon_days: int,
    step_hours: int,
    include_minor: bool,
) -> list[dict[str, Any]]:
    """Tightest sample of every aspect pairing that occurs within the horizon."""
    from fluctara.cosmic.astrology import detect_aspects, position_series

    best: dict[tuple[str, str, str], dict[str, Any]] = {}
    moments = _scan_moments(_normalise_datetime(start_dt), horizon_days, step_hours)
    series = position_series(moments)
    for current_dt, positions in zip(moments, series.positions, strict=True):
        aspects = detect_aspects(positions, include_minor=include_minor)
        for aspect in aspects:
            planet1, planet2 = sorted((aspect.planet1.value, aspect.planet2.value))
            key: tuple[str, str, str] = (planet1, planet2, aspect.aspect_type)
            payload = {
                "datetime": current_dt.isoformat(),
                "planet1": aspect.planet1.value,
                "planet2": aspect.planet2.value,
                "aspect_type": aspect.aspect_type,
                "orb": aspect.orb,
                "applying": aspect.applying,
                "strength": aspect.strength,
            }
            current = best.get(key)
            if current is None or payload["orb"] < current["orb"]:
                best[key] = payload
    return sorted(
        best.values(),
        key=lambda item: (
            item["datetime"],
            item["planet1"],
            item["planet2"],
            item["aspect_type"],
        ),
    )


_LUNATION_ORB_DEG = 8.0


def _significant_dates(
    start_dt: datetime,
    horizon_days: int,
    step_hours: int,
) -> list[dict[str, Any]]:
    """Return new and full moons within the horizon, each at its sample closest to exact.

    A new moon is a local minimum of the Sun–Moon separation and a full moon a local minimum of
    its distance from 180°; a minimum counts when it lies within 8°. Both are searched
    separately: a full moon is a maximum of the separation itself.
    """
    from fluctara.cosmic.astrology import Planet, position_series

    moments = _scan_moments(_normalise_datetime(start_dt), horizon_days, step_hours)
    series = position_series(moments)
    separations = [
        _angular_separation(positions[Planet.SUN].longitude, positions[Planet.MOON].longitude)
        for positions in series.positions
    ]
    orbs = {
        "new_moon": separations,
        "full_moon": [abs(separation - 180.0) for separation in separations],
    }
    events: list[dict[str, Any]] = []
    for index in range(1, len(moments) - 1):
        for event, series_orbs in orbs.items():
            orb = series_orbs[index]
            is_minimum = orb <= series_orbs[index - 1] and orb <= series_orbs[index + 1]
            if is_minimum and orb <= _LUNATION_ORB_DEG:
                events.append(
                    {
                        "datetime": moments[index].isoformat(),
                        "event": event,
                        "orb": round(orb, 4),
                        "phase_angle_deg": round(separations[index], 4),
                    }
                )
    return events


@cgp_router.get("/score")
async def cgp_score() -> Any:
    """Return current speculative CGP harmony/tension score from the aspects of the moment."""
    from fluctara.cosmic.cgp import calculate_cgp

    return asdict(calculate_cgp())


@cgp_router.get("/temporal")
async def cgp_temporal(
    hours: int = Query(default=24, ge=1, le=168),
    step: int = Query(default=1, ge=1, le=24),
) -> list[dict[str, Any]]:
    """CGP scores from now for ``hours`` hours, one every ``step`` hours (at most a week)."""
    from fluctara.cosmic.cgp import calculate_temporal_cgp

    scores = calculate_temporal_cgp(_now_utc(), hours, step)
    return [asdict(s) for s in scores]


@cgp_router.get("/transits")
async def cgp_transits() -> list[dict[str, Any]]:
    """Aspects of the moment with the speculative protocol each is mapped to."""
    from fluctara.cosmic.cgp import interpret_transits

    return [asdict(t) for t in interpret_transits()]


@cgp_router.get("/modulation")
async def cgp_modulation() -> dict[str, Any]:
    """Speculative audio modulation parameters from the realtime sky and space weather."""
    from fluctara.cosmic.babylon_integration import get_cgp_babylon_integration

    integration = get_cgp_babylon_integration()
    return {"status": "ok", "modulation": await integration.get_cgp_modulation_params()}


@cgp_router.get("/cosmic-context")
async def cgp_cosmic_context() -> dict[str, Any]:
    """Babylon-integration cosmic context of the moment."""
    from fluctara.cosmic.babylon_integration import get_cgp_babylon_integration

    context = await get_cgp_babylon_integration().get_cosmic_context()
    return {"status": "ok", "context": context.to_dict()}


@cgp_router.get("/ccw-modulation")
async def cgp_ccw_modulation(
    base_carrier: float = Query(default=432.0, ge=20.0, le=20000.0),
    base_binaural: float = Query(default=10.0, ge=0.1, le=40.0),
) -> dict[str, Any]:
    """Speculative carrier and beat adjustments applied to the given base frequencies."""
    from fluctara.cosmic.babylon_integration import get_cgp_babylon_integration

    modulation = await get_cgp_babylon_integration().get_ccw_modulation(
        base_carrier=base_carrier,
        base_binaural=base_binaural,
    )
    return {"status": "ok", "modulation": modulation.to_dict()}


@cgp_router.get("/alignments")
async def cgp_alignments() -> dict[str, Any]:
    """Alignments, overall intensity and warnings from the cosmic context of the moment."""
    from fluctara.cosmic.babylon_integration import get_cgp_babylon_integration

    context = await get_cgp_babylon_integration().get_cosmic_context()
    payload = context.to_dict()
    return {
        "status": "ok",
        "timestamp": payload["timestamp"],
        "alignments": payload["alignments"],
        "overall_intensity": payload["overall_intensity"],
        "warnings": payload["warnings"],
    }


@cgp_router.post("/temporal/natal-chart")
async def cgp_temporal_natal_chart(req: NatalChartRequest) -> dict[str, Any]:
    """Natal chart with fixed-star contacts and ephemeris provenance."""
    return _chart_payload(req.natal_datetime, req.latitude, req.longitude, req.house_system)


@cgp_router.post("/temporal/transits")
async def cgp_temporal_transits(req: TransitsRequest) -> dict[str, Any]:
    """Aspects from every body at the transit moment to every natal body."""
    return {
        "status": "ok",
        "natal_datetime": _normalise_datetime(req.natal_datetime).isoformat(),
        "transit_datetime": _normalise_datetime(req.transit_datetime).isoformat(),
        "transits": _cross_aspects(
            req.natal_datetime,
            req.transit_datetime,
            source_label="natal",
            target_label="transit",
        ),
    }


@cgp_router.post("/temporal/progressions")
async def cgp_temporal_progressions(req: ProgressionsRequest) -> dict[str, Any]:
    """Natal and secondary-progressed charts with the aspects between them."""
    progressed_dt = _normalise_datetime(req.natal_datetime) + timedelta(days=req.age_years)
    progressed_chart = _chart_payload(progressed_dt, req.latitude, req.longitude, req.house_system)
    natal_chart = _chart_payload(req.natal_datetime, req.latitude, req.longitude, req.house_system)
    return {
        "status": "ok",
        "natal_datetime": _normalise_datetime(req.natal_datetime).isoformat(),
        "progressed_datetime": progressed_dt.isoformat(),
        "age_years": req.age_years,
        "natal_chart": natal_chart,
        "progressed_chart": progressed_chart,
        "natal_to_progressed_aspects": _cross_aspects(
            req.natal_datetime,
            progressed_dt,
            source_label="natal",
            target_label="progressed",
        ),
    }


@cgp_router.post("/temporal/returns")
async def cgp_temporal_returns(req: ReturnsRequest) -> dict[str, Any]:
    """Closest scan samples to the natal Sun and Moon after birth."""
    return {
        "status": "ok",
        "natal_datetime": _normalise_datetime(req.natal_datetime).isoformat(),
        "scan_days": req.scan_days,
        "step_hours": req.step_hours,
        "solar_return": _best_return(req.natal_datetime, "sun", req.scan_days, req.step_hours),
        "lunar_return": _best_return(req.natal_datetime, "moon", req.scan_days, req.step_hours),
    }


@cgp_router.get("/temporal/future-aspects")
async def cgp_temporal_future_aspects(
    start_datetime: datetime | None = None,
    horizon_days: int = Query(default=30, ge=1, le=366),
    step_hours: int = Query(default=12, ge=1, le=24),
    include_minor: bool = True,
) -> dict[str, Any]:
    """Tightest sample of every aspect pairing within the horizon."""
    start = _normalise_datetime(start_datetime or _now_utc())
    return {
        "status": "ok",
        "start_datetime": start.isoformat(),
        "horizon_days": horizon_days,
        "step_hours": step_hours,
        "include_minor": include_minor,
        "events": _future_aspect_events(start, horizon_days, step_hours, include_minor),
    }


@cgp_router.get("/temporal/significant-dates")
async def cgp_temporal_significant_dates(
    start_datetime: datetime | None = None,
    horizon_days: int = Query(default=366, ge=1, le=366),
    step_hours: int = Query(default=6, ge=1, le=24),
) -> dict[str, Any]:
    """Return new and full moons within the horizon, each at its nearest scan sample."""
    start = _normalise_datetime(start_datetime or _now_utc())
    return {
        "status": "ok",
        "start_datetime": start.isoformat(),
        "horizon_days": horizon_days,
        "step_hours": step_hours,
        "events": _significant_dates(start, horizon_days, step_hours),
    }


@cgp_router.get("/realtime/space-weather")
async def cgp_realtime_space_weather() -> dict[str, Any]:
    """Measured Kp and solar wind from the shared space-weather provider, or why there is none."""
    from fluctara.api.v1.spaceweather import get_current

    return get_current()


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
    """Return provider status — which ephemeris actually serves positions right now.

    ``jpl_spk`` means a JPL development ephemeris file is open (named in ``kernel``); otherwise
    positions come from the approximate model documented in :mod:`fluctara.cosmic.ephemeris`.
    ``kernel_state`` is ``unusable`` when the operator has configured a file that does not serve,
    and ``absent`` when none is installed.
    """
    from fluctara.cosmic.ephemeris import EphemerisSource, spk_ephemeris, spk_file_state

    ephemeris = spk_ephemeris()
    source = EphemerisSource.APPROXIMATE if ephemeris is None else EphemerisSource.JPL_SPK
    return {
        "provider": "fluctara.cosmic.ephemeris",
        "method": source.value,
        "kernel": "" if ephemeris is None else ephemeris.path.name,
        "kernel_state": spk_file_state().value,
        "last_update": _now_utc().isoformat(),
    }


@cgp_router.get("/realtime/positions")
async def cgp_realtime_positions() -> dict[str, Any]:
    """Live apparent ecliptic longitudes of date for every tracked body."""
    from fluctara.cosmic.astrology import position_series

    now = _now_utc()
    series = position_series([now])
    positions = series.positions[0]
    return {
        "status": "ok",
        "timestamp": now.isoformat(),
        "ephemeris": _ephemeris_record(series),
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

    from fluctara.cosmic.astrology import Planet, position_series

    now = _now_utc()
    series = position_series([now])
    positions = series.positions[0]
    sun_lon = positions[Planet.SUN].longitude
    moon_lon = positions[Planet.MOON].longitude
    phase_angle = (moon_lon - sun_lon) % 360
    illumination = 0.5 * (1 - math.cos(math.radians(phase_angle)))
    return {
        "status": "ok",
        "timestamp": now.isoformat(),
        "ephemeris": _ephemeris_record(series),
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
    from fluctara.cosmic.astrology import detect_aspects, position_series

    now = _now_utc()
    series = position_series([now])
    aspects = detect_aspects(series.positions[0], include_minor=include_minor)
    return {
        "status": "ok",
        "timestamp": now.isoformat(),
        "ephemeris": _ephemeris_record(series),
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

    from fluctara.cosmic.astrology import Planet, detect_aspects, position_series
    from fluctara.cosmic.cgp import calculate_cgp

    now = _now_utc()
    series = position_series([now])
    positions = series.positions[0]
    aspects = detect_aspects(positions)
    sun_lon = positions[Planet.SUN].longitude
    moon_lon = positions[Planet.MOON].longitude
    phase_angle = (moon_lon - sun_lon) % 360
    illumination = 0.5 * (1 - math.cos(math.radians(phase_angle)))
    score = calculate_cgp(now)
    return {
        "status": "ok",
        "timestamp": now.isoformat(),
        "ephemeris": _ephemeris_record(series),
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
