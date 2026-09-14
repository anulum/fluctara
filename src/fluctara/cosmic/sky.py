# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sky
"""Sky snapshots and lunation times for the COSMIC observatory.

A snapshot gathers, for one moment, everything a sky or chart view shows: each body's apparent
longitude, sign, daily motion and retrograde state; the aspects between them; the lunar phase;
and, when a place is given, the angles, houses, each body's house, fixed-star contacts and the
Arabic Parts. Lunations are the moments the Moon's elongation from the Sun reaches 0°, 90°, 180°
and 270°, solved to well under a minute.

Positions come from :mod:`fluctara.cosmic.ephemeris` through :func:`position_series`, so every
result carries the ephemeris source that produced it. Astronomy stops at the positions, the
phase and the angles; signs, houses, aspects, dignities, fixed-star natures and Arabic Parts are
astrological tradition, and the product presents them as such.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from fluctara.cosmic.arabic_parts import ArabicPart, compute_all_parts
from fluctara.cosmic.astrology import (
    RULERSHIPS,
    Aspect,
    AstrologyCalculator,
    House,
    Planet,
    PlanetPosition,
    PositionSeries,
    detect_aspects,
    detect_patterns,
    dignity,
    effective_house_system,
    equal_houses,
    placidus_houses,
    porphyry_houses,
    position_series,
    whole_sign_houses,
)
from fluctara.cosmic.ephemeris import EphemerisSource

FIXED_STAR_ORB_DEG = 1.5
"""Orb for fixed-star contacts, the conventional 1.5°."""

LUNATION_SCAN_HOURS = 6
"""Sampling step of the lunation scan; the elongation moves about 3° in that time."""

LUNATION_REFINEMENTS = 4
"""Newton steps on each bracketed lunation; four reach below one second."""

_TRADITIONAL_BODIES = frozenset(RULERSHIPS.values()) | {Planet.SUN, Planet.MOON}


class HouseSystem(StrEnum):
    """House division methods: the three offered to chart views, and Porphyry.

    Porphyry is never requested; it is what a Placidus chart uses within the polar circles.
    """

    WHOLE_SIGN = "whole_sign"
    EQUAL = "equal"
    PLACIDUS = "placidus"
    PORPHYRY = "porphyry"


class LunationKind(StrEnum):
    """The four principal lunar phases, by the Moon's elongation from the Sun."""

    NEW_MOON = "new_moon"
    FIRST_QUARTER = "first_quarter"
    FULL_MOON = "full_moon"
    LAST_QUARTER = "last_quarter"


_LUNATION_ELONGATIONS: dict[LunationKind, float] = {
    LunationKind.NEW_MOON: 0.0,
    LunationKind.FIRST_QUARTER: 90.0,
    LunationKind.FULL_MOON: 180.0,
    LunationKind.LAST_QUARTER: 270.0,
}

_PHASE_NAMES = (
    "new_moon",
    "waxing_crescent",
    "first_quarter",
    "waxing_gibbous",
    "full_moon",
    "waning_gibbous",
    "last_quarter",
    "waning_crescent",
)


@dataclass(frozen=True, slots=True)
class LunarPhase:
    """The Moon's elongation from the Sun and what it means for the visible disc.

    ``illumination`` is the lit fraction ``(1 - cos elongation) / 2``. It treats the elongation
    in longitude as the phase angle's supplement, ignoring the Moon's latitude, so near new and
    full Moon it can differ from the true fraction by a few thousandths.
    """

    elongation: float
    illumination: float
    phase_name: str
    waxing: bool


@dataclass(frozen=True, slots=True)
class BodyPlacement:
    """One body in a snapshot: position, house (when a place is known) and dignity.

    ``dignity`` is ``None`` for the lunar node and Chiron, which the traditional scheme omits.
    """

    position: PlanetPosition
    house: int | None
    dignity: str | None


@dataclass(frozen=True, slots=True)
class ChartPlace:
    """Angles and houses of a snapshot taken for a place on Earth.

    ``house_system`` is the division used and ``requested_house_system`` the one asked for; they
    differ only for Placidus within the polar circles, which uses Porphyry.
    """

    latitude: float
    longitude: float
    house_system: HouseSystem
    requested_house_system: HouseSystem
    ascendant: float
    midheaven: float
    houses: tuple[House, ...]
    arabic_parts: tuple[ArabicPart, ...]


@dataclass(frozen=True, slots=True)
class SkySnapshot:
    """Everything a sky or chart view shows for one moment."""

    moment: datetime
    placements: tuple[BodyPlacement, ...]
    aspects: tuple[Aspect, ...]
    patterns: tuple[str, ...]
    moon: LunarPhase
    fixed_stars: tuple[dict[str, Any], ...]
    place: ChartPlace | None
    source: EphemerisSource
    kernel: str
    extrapolated: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Lunation:
    """A principal lunar phase and the moment it is exact."""

    kind: LunationKind
    moment: datetime


@dataclass(frozen=True, slots=True)
class LunationCalendar:
    """Lunations within a window, with the ephemeris source that located them."""

    start: datetime
    end: datetime
    lunations: tuple[Lunation, ...]
    source: EphemerisSource
    kernel: str
    extrapolated: tuple[str, ...]


def lunar_phase(sun_longitude: float, moon_longitude: float) -> LunarPhase:
    """Lunar phase from the apparent longitudes of the Sun and Moon.

    The eight phase names are 45° sectors centred on the principal phases.
    """
    elongation = (moon_longitude - sun_longitude) % 360.0
    illumination = (1.0 - math.cos(math.radians(elongation))) / 2.0
    sector = int(((elongation + 22.5) % 360.0) // 45.0)
    return LunarPhase(
        elongation=elongation,
        illumination=illumination,
        phase_name=_PHASE_NAMES[sector],
        waxing=elongation < 180.0,
    )


def house_of(longitude: float, houses: Sequence[House]) -> int:
    """House number containing ``longitude``: from a cusp up to, not including, the next one.

    Cusps run counter-clockwise from house 1 and the last house wraps back to the first, so the
    width of each house is measured modulo 360°.
    """
    ordered = sorted(houses, key=lambda house: house.number)
    for index, house in enumerate(ordered):
        following = ordered[(index + 1) % len(ordered)]
        width = (following.cusp - house.cusp) % 360.0
        if (longitude - house.cusp) % 360.0 < width:
            return house.number
    raise ValueError("house cusps do not cover the circle")


def _houses(
    moment: datetime, latitude: float, longitude: float, system: HouseSystem
) -> tuple[float, float, list[House]]:
    """Ascendant, Midheaven and cusps for ``system`` (Placidus includes its polar fallback)."""
    if system is HouseSystem.PLACIDUS:
        return placidus_houses(moment, latitude, longitude)
    if system is HouseSystem.PORPHYRY:
        return porphyry_houses(moment, latitude, longitude)
    if system is HouseSystem.EQUAL:
        return equal_houses(moment, latitude, longitude)
    return whole_sign_houses(moment, latitude, longitude)


def _snapshot(
    moment: datetime,
    positions: dict[Planet, PlanetPosition],
    series: PositionSeries,
    place: tuple[float, float, HouseSystem] | None,
    include_minor: bool,
) -> SkySnapshot:
    """Assemble a snapshot from positions already computed for ``moment``."""
    chart_place: ChartPlace | None = None
    if place is not None:
        latitude, longitude, system = place
        ascendant, midheaven, houses = _houses(moment, latitude, longitude, system)
        chart_place = ChartPlace(
            latitude=latitude,
            longitude=longitude,
            house_system=HouseSystem(effective_house_system(system.value, latitude)),
            requested_house_system=system,
            ascendant=ascendant,
            midheaven=midheaven,
            houses=tuple(houses),
            arabic_parts=tuple(compute_all_parts(ascendant, positions, houses)),
        )
    placements = tuple(
        BodyPlacement(
            position=position,
            house=house_of(position.longitude, chart_place.houses) if chart_place else None,
            dignity=dignity(planet, position.sign) if planet in _TRADITIONAL_BODIES else None,
        )
        for planet, position in positions.items()
    )
    aspects = detect_aspects(positions, include_minor=include_minor)
    stars = AstrologyCalculator().fixed_star_conjunctions(positions, moment, FIXED_STAR_ORB_DEG)
    return SkySnapshot(
        moment=moment,
        placements=placements,
        aspects=tuple(aspects),
        patterns=tuple(detect_patterns(aspects)),
        moon=lunar_phase(positions[Planet.SUN].longitude, positions[Planet.MOON].longitude),
        fixed_stars=tuple(stars),
        place=chart_place,
        source=series.source,
        kernel=series.kernel,
        extrapolated=series.extrapolated,
    )


def sky_snapshot(
    moment: datetime,
    place: tuple[float, float, HouseSystem] | None = None,
    include_minor: bool = True,
) -> SkySnapshot:
    """Snapshot of the sky at ``moment``; ``place`` is ``(latitude, longitude, house system)``.

    Without a place there are no angles, houses or Arabic Parts, which depend on the observer.
    """
    series = position_series([moment])
    return _snapshot(moment, series.positions[0], series, place, include_minor)


def _elongation_offset(positions: dict[Planet, PlanetPosition], target: float) -> float:
    """Signed elongation minus ``target``, wrapped to ``[-180, 180)`` degrees."""
    elongation = positions[Planet.MOON].longitude - positions[Planet.SUN].longitude
    return (elongation - target + 180.0) % 360.0 - 180.0


def _relative_speed(positions: dict[Planet, PlanetPosition]) -> float:
    """Rate of the elongation in degrees per day."""
    return positions[Planet.MOON].speed - positions[Planet.SUN].speed


def lunation_calendar(start: datetime, days: int) -> LunationCalendar:
    """Principal lunar phases from ``start`` (inclusive) over ``days`` days (exclusive).

    The elongation is sampled every :data:`LUNATION_SCAN_HOURS`; a phase is bracketed where its
    signed offset changes from negative to non-negative, then refined by Newton steps on the
    elongation and its rate. All samples, and each round of refinement, are one ephemeris
    series. The calendar reports that series' source; if the refinements fell outside a JPL
    file's coverage while the scan did not, the reported source is the less precise one.
    """
    end = start + timedelta(days=days)
    step = timedelta(hours=LUNATION_SCAN_HOURS)
    count = days * 24 // LUNATION_SCAN_HOURS + 1
    scan_moments = [start + index * step for index in range(count)]
    scan = position_series(scan_moments)
    brackets: list[tuple[LunationKind, datetime]] = []
    for index in range(count - 1):
        before, after = scan.positions[index], scan.positions[index + 1]
        for kind, target in _LUNATION_ELONGATIONS.items():
            if _elongation_offset(before, target) < 0.0 <= _elongation_offset(after, target):
                brackets.append((kind, scan_moments[index]))
    moments = [moment for _, moment in brackets]
    source, kernel, extrapolated = scan.source, scan.kernel, scan.extrapolated
    for _ in range(LUNATION_REFINEMENTS):
        if not moments:
            break
        refined = position_series(moments)
        if refined.source is EphemerisSource.APPROXIMATE:
            source, kernel = refined.source, refined.kernel
        extrapolated = tuple(dict.fromkeys((*extrapolated, *refined.extrapolated)))
        moments = [
            moment
            - timedelta(
                days=_elongation_offset(positions, _LUNATION_ELONGATIONS[kind])
                / _relative_speed(positions)
            )
            for (kind, _), moment, positions in zip(
                brackets, moments, refined.positions, strict=True
            )
        ]
    lunations = tuple(
        Lunation(kind, moment)
        for (kind, _), moment in zip(brackets, moments, strict=True)
        if start <= moment < end
    )
    return LunationCalendar(
        start=start,
        end=end,
        lunations=tuple(sorted(lunations, key=lambda lunation: lunation.moment)),
        source=source,
        kernel=kernel,
        extrapolated=extrapolated,
    )
