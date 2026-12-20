# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Astrology
"""Astrological chart calculator — positions, houses, aspects, patterns, dignities.

DISCLAIMER: This module is experimental and exploratory. Astrological interpretation (zodiac
signs, aspects, house rulerships, dignities) is cultural tradition, not evidence-based science,
and nothing here may inform clinical or medical decisions.

The astronomy underneath is real: body positions come from :mod:`fluctara.cosmic.ephemeris` —
apparent geocentric ecliptic longitudes of the true equinox of date (tropical zodiac) with real
daily motion, from a JPL development ephemeris when one is installed and from a documented
approximate model otherwise. Every chart records which source produced it. House angles use
analytical formulas validated against Swiss Ephemeris. Aspect orbs follow standard practice
(Houlding 2006).

Rust path: _ascendant → py_ascendant; body positions → py_all_positions through the ephemeris
module's approximate model.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from itertools import combinations
from typing import Any

from fluctara.cosmic.ephemeris import (
    BodyState,
    EphemerisSource,
    body_states,
    engine_function,
    julian_day_ut,
    precession_in_longitude_deg,
)


class Planet(StrEnum):
    """Chart bodies: the Sun, Moon, planets, Pluto, the mean lunar node and Chiron."""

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
    NORTH_NODE = "north_node"
    CHIRON = "chiron"


class ZodiacSign(StrEnum):
    """The twelve 30° tropical signs, counted from the equinox of date."""

    ARIES = "aries"
    TAURUS = "taurus"
    GEMINI = "gemini"
    CANCER = "cancer"
    LEO = "leo"
    VIRGO = "virgo"
    LIBRA = "libra"
    SCORPIO = "scorpio"
    SAGITTARIUS = "sagittarius"
    CAPRICORN = "capricorn"
    AQUARIUS = "aquarius"
    PISCES = "pisces"


SIGN_LIST = list(ZodiacSign)
_PLANET_ORDER = {planet: index for index, planet in enumerate(Planet)}

# Aspect: (angle, orb) — standard practice
ASPECT_DEFS: dict[str, tuple[float, float]] = {
    "conjunction": (0.0, 8.0),
    "opposition": (180.0, 8.0),
    "trine": (120.0, 8.0),
    "square": (90.0, 7.0),
    "sextile": (60.0, 6.0),
    "quincunx": (150.0, 3.0),
    "semisextile": (30.0, 2.0),
}

RULERSHIPS: dict[ZodiacSign, Planet] = {
    ZodiacSign.ARIES: Planet.MARS,
    ZodiacSign.TAURUS: Planet.VENUS,
    ZodiacSign.GEMINI: Planet.MERCURY,
    ZodiacSign.CANCER: Planet.MOON,
    ZodiacSign.LEO: Planet.SUN,
    ZodiacSign.VIRGO: Planet.MERCURY,
    ZodiacSign.LIBRA: Planet.VENUS,
    ZodiacSign.SCORPIO: Planet.PLUTO,
    ZodiacSign.SAGITTARIUS: Planet.JUPITER,
    ZodiacSign.CAPRICORN: Planet.SATURN,
    ZodiacSign.AQUARIUS: Planet.URANUS,
    ZodiacSign.PISCES: Planet.NEPTUNE,
}

EXALTATIONS: dict[Planet, tuple[ZodiacSign, int]] = {
    Planet.SUN: (ZodiacSign.ARIES, 19),
    Planet.MOON: (ZodiacSign.TAURUS, 3),
    Planet.MERCURY: (ZodiacSign.VIRGO, 15),
    Planet.VENUS: (ZodiacSign.PISCES, 27),
    Planet.MARS: (ZodiacSign.CAPRICORN, 28),
    Planet.JUPITER: (ZodiacSign.CANCER, 15),
    Planet.SATURN: (ZodiacSign.LIBRA, 21),
}

# Ecliptic longitudes (degrees) referred to the J2000 equinox, computed with Skyfield from the
# SIMBAD ICRS positions, proper motions, parallaxes and radial velocities (queried 2026-09-14),
# then the traditional nature and meaning. :meth:`AstrologyCalculator.fixed_star_conjunctions`
# precesses them to the moment of the chart.
FIXED_STARS: dict[str, tuple[float, str, str]] = {
    "Regulus": (149.829, "Mars/Jupiter", "success, fame"),
    "Spica": (203.841, "Venus/Mercury", "brilliance"),
    "Antares": (249.762, "Mars/Jupiter", "intensity"),
    "Aldebaran": (69.789, "Mars", "courage"),
    "Fomalhaut": (333.860, "Venus/Mercury", "idealism"),
    "Algol": (56.168, "Saturn/Jupiter", "transformation"),
    "Sirius": (104.082, "Jupiter/Mars", "ambition"),
    "Vega": (285.316, "Venus/Mercury", "artistic talent"),
}

J2000 = 2451545.0


@dataclass
class PlanetPosition:
    """Apparent longitude of date, sign, and daily motion (negative while retrograde)."""

    planet: Planet
    longitude: float
    sign: ZodiacSign
    degree_in_sign: float
    retrograde: bool
    speed: float


@dataclass
class Aspect:
    """An aspect within orb: rounded orb, whether it is tightening, and a 0–1 strength."""

    planet1: Planet
    planet2: Planet
    aspect_type: str
    orb: float
    applying: bool
    strength: float


@dataclass
class House:
    """A house cusp: house number 1–12, cusp longitude in degrees, and its sign."""

    number: int
    cusp: float
    sign: ZodiacSign


@dataclass
class NatalChart:
    """A computed chart with its angles, houses, aspects, patterns and ephemeris provenance."""

    dt: datetime
    latitude: float
    longitude: float
    positions: dict[Planet, PlanetPosition] = field(default_factory=dict)
    houses: list[House] = field(default_factory=list)
    aspects: list[Aspect] = field(default_factory=list)
    ascendant: float = 0.0
    midheaven: float = 0.0
    patterns: list[str] = field(default_factory=list)
    ephemeris_source: EphemerisSource = EphemerisSource.APPROXIMATE
    ephemeris_kernel: str = ""
    ephemeris_extrapolated: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class PositionSeries:
    """Chart positions for a sequence of moments, all from one ephemeris source."""

    source: EphemerisSource
    kernel: str
    positions: tuple[dict[Planet, PlanetPosition], ...]
    extrapolated: tuple[str, ...] = ()


def _julian_day(dt: datetime) -> float:
    """UTC Julian day of ``dt``; an aware datetime is converted, a naive one is read as UTC."""
    return julian_day_ut(dt)


def _days_j2000(dt: datetime) -> float:
    """Days from J2000.0 (2000-01-01 12:00 UT) to ``dt``."""
    return _julian_day(dt) - J2000


def _sign(lon: float) -> ZodiacSign:
    """Zodiac sign of an ecliptic longitude in ``[0, 360)``."""
    return SIGN_LIST[int(lon / 30) % 12]


def _position(planet: Planet, state: BodyState) -> PlanetPosition:
    """Chart position of ``planet`` from its ephemeris state."""
    return PlanetPosition(
        planet=planet,
        longitude=state.longitude,
        sign=_sign(state.longitude),
        degree_in_sign=state.longitude % 30,
        retrograde=state.speed < 0,
        speed=state.speed,
    )


def position_series(moments: Sequence[datetime]) -> PositionSeries:
    """Positions of every :class:`Planet` at each moment, with the ephemeris source used.

    Scans should pass all their moments at once: a JPL ephemeris then evaluates the whole series
    in one vectorised call instead of one call per moment.
    """
    series = body_states(moments)
    return PositionSeries(
        source=series.source,
        kernel=series.kernel,
        positions=tuple(
            {planet: _position(planet, states[planet.value]) for planet in Planet}
            for states in series.states
        ),
        extrapolated=series.extrapolated,
    )


def all_positions(dt: datetime) -> dict[Planet, PlanetPosition]:
    """Positions of every :class:`Planet` at ``dt`` (naive datetimes are read as UTC)."""
    return position_series([dt]).positions[0]


def _local_sidereal_time(dt: datetime, longitude: float) -> float:
    """Local mean sidereal time in hours at east ``longitude`` (IAU 1982 GMST, linear term)."""
    d = _days_j2000(dt)
    gst = (280.46061837 + 360.98564736629 * d) % 360
    return ((gst + longitude) % 360) / 15.0


OBLIQUITY_DEG = 23.4393
"""Mean obliquity of the ecliptic used by the house and angle formulas (J2000)."""

POLAR_CIRCLE_LATITUDE = 90.0 - OBLIQUITY_DEG
"""Latitude from which some ecliptic degrees never rise or set, so Placidus is undefined."""


def _ascendant(lst_h: float, lat: float, jd: float = 0.0, lon: float = 0.0) -> float:
    """Ecliptic longitude of the Ascendant in degrees.

    With a positive Julian day and the engine installed, ``py_ascendant`` computes the sidereal
    time itself from ``jd`` and ``lon``; otherwise the local sidereal time ``lst_h`` (hours) is
    used directly. Both paths evaluate the same expressions in the same order.

    Within the polar circles the horizon formula can return the setting point instead of the
    rising one; there the Ascendant is kept within 180° after the Midheaven, as Swiss Ephemeris
    does. Until 2026-09-14 southern polar charts (for example latitude −70°) had the Ascendant
    180° wrong.
    """
    rust_ascendant: Callable[[float, float, float], float] | None = engine_function("py_ascendant")
    if rust_ascendant is not None and jd > 0:
        return float(rust_ascendant(jd, lon, lat))
    lst = math.radians(lst_h * 15.0)
    la = math.radians(lat)
    obl = math.radians(OBLIQUITY_DEG)
    # atan2(cos, -(…)) places the ascendant on the eastern (rising) horizon; the
    # earlier atan2(-cos, +(…)) returned the point 180° away (the descendant),
    # confirmed against Swiss Ephemeris `swe.houses`.
    asc = (
        math.degrees(
            math.atan2(
                math.cos(lst),
                -(math.sin(lst) * math.cos(obl) + math.tan(la) * math.sin(obl)),
            )
        )
        + 360.0
    ) % 360.0
    if abs(lat) >= POLAR_CIRCLE_LATITUDE:
        from_midheaven = (asc - _midheaven(lst_h) + 540.0) % 360.0 - 180.0
        if from_midheaven < 0.0:
            asc = (asc + 180.0) % 360.0
    return asc


def _midheaven(lst_h: float) -> float:
    """Ecliptic longitude of the Midheaven for local sidereal time ``lst_h`` (hours)."""
    lst = math.radians(lst_h * 15.0)
    obl = math.radians(OBLIQUITY_DEG)
    return (
        math.degrees(
            math.atan2(
                math.sin(lst),
                math.cos(lst) * math.cos(obl),
            )
        )
        + 360.0
    ) % 360.0


def whole_sign_houses(dt: datetime, lat: float, lon: float) -> tuple[float, float, list[House]]:
    """Ascendant, Midheaven and whole-sign houses: house 1 is the whole sign of the Ascendant."""
    lst = _local_sidereal_time(dt, lon)
    asc = _ascendant(lst, lat, _julian_day(dt), lon)
    mc = _midheaven(lst)
    idx = int(asc / 30) % 12
    houses = [House(i + 1, ((idx + i) % 12) * 30.0, SIGN_LIST[(idx + i) % 12]) for i in range(12)]
    return asc, mc, houses


def equal_houses(dt: datetime, lat: float, lon: float) -> tuple[float, float, list[House]]:
    """Ascendant, Midheaven and equal houses: 30° cusps counted from the Ascendant."""
    lst = _local_sidereal_time(dt, lon)
    asc = _ascendant(lst, lat, _julian_day(dt), lon)
    mc = _midheaven(lst)
    houses = [House(i + 1, (asc + i * 30) % 360, _sign((asc + i * 30) % 360)) for i in range(12)]
    return asc, mc, houses


_OBLIQUITY_RAD = math.radians(OBLIQUITY_DEG)
# Placidus intermediate cusps as (semi-arc fraction, below-horizon flag).
# Above-horizon (11, 12) sit on the diurnal semi-arc measured east of the MC;
# below-horizon (2, 3) sit on the nocturnal semi-arc measured back from the IC.
_PLACIDUS_SPEC: dict[int, tuple[float, bool]] = {
    11: (1.0 / 3.0, False),
    12: (2.0 / 3.0, False),
    2: (2.0 / 3.0, True),
    3: (1.0 / 3.0, True),
}


def _ra_to_ecliptic(ra_rad: float) -> float:
    """Ecliptic longitude (radians) of the ecliptic point at right ascension ``ra_rad``."""
    return math.atan2(math.sin(ra_rad), math.cos(ra_rad) * math.cos(_OBLIQUITY_RAD))


def placidus_target_ra(
    ramc_rad: float, longitude_rad: float, lat_rad: float, fraction: float, below: bool
) -> float:
    """Right ascension a Placidus cusp must have for an ecliptic point at ``longitude_rad``.

    The defining semi-arc relation: an above-horizon cusp lies a ``fraction`` of
    the diurnal semi-arc east of the meridian; a below-horizon cusp lies a
    ``fraction`` of the nocturnal semi-arc back from the IC. The ascensional
    difference is clamped so the function stays finite in the circumpolar zone
    (|lat| ≳ 66°), where Placidus is formally undefined. Exposed (not
    underscore-private) so tests can assert a converged cusp satisfies it.
    """
    decl = math.asin(math.sin(_OBLIQUITY_RAD) * math.sin(longitude_rad))
    asc_diff = math.asin(max(-1.0, min(1.0, math.tan(lat_rad) * math.tan(decl))))
    if below:
        nocturnal_semi_arc = math.pi / 2.0 - asc_diff
        return ramc_rad + math.pi - fraction * nocturnal_semi_arc
    diurnal_semi_arc = math.pi / 2.0 + asc_diff
    return ramc_rad + fraction * diurnal_semi_arc


# The semi-arc fixed point converges in well under a dozen steps away from the
# polar circle; 30 leaves a wide margin and keeps the result far below the
# obliquity-model residual, so a fixed count beats an early-exit branch here.
_PLACIDUS_ITERATIONS = 30


def _placidus_cusp(ramc_rad: float, lat_rad: float, fraction: float, below: bool) -> float:
    """Solve one Placidus intermediate cusp longitude (degrees) by fixed-point iteration.

    Starts from the equator solution (ascensional difference zero) and iterates the
    semi-arc relation; the longitude and its semi-arc depend on each other, so no
    closed form exists.
    """
    longitude = _ra_to_ecliptic(placidus_target_ra(ramc_rad, 0.0, lat_rad, fraction, below))
    for _ in range(_PLACIDUS_ITERATIONS):
        target = placidus_target_ra(ramc_rad, longitude, lat_rad, fraction, below)
        longitude = _ra_to_ecliptic(target)
    return math.degrees(longitude) % 360.0


def placidus_defined(lat: float) -> bool:
    """Whether Placidus cusps exist at ``lat``: only outside the polar circles."""
    return abs(lat) < POLAR_CIRCLE_LATITUDE


def porphyry_houses(dt: datetime, lat: float, lon: float) -> tuple[float, float, list[House]]:
    """House cusps in the Porphyry system: each quadrant between the angles divided in three.

    Defined at every latitude. Validated cusp for cusp against Swiss Ephemeris.
    """
    lst = _local_sidereal_time(dt, lon)
    asc = _ascendant(lst, lat, _julian_day(dt), lon)
    mc = _midheaven(lst)
    cusps: dict[int, float] = {}
    for first, start, end in ((10, mc, asc), (1, asc, (mc + 180.0) % 360.0)):
        width = (end - start) % 360.0
        for step in range(3):
            cusp = (start + step * width / 3.0) % 360.0
            number = (first + step - 1) % 12 + 1
            cusps[number] = cusp
            cusps[(number + 5) % 12 + 1] = (cusp + 180.0) % 360.0
    houses = [House(n, cusps[n], _sign(cusps[n])) for n in range(1, 13)]
    return asc, mc, houses


def placidus_houses(dt: datetime, lat: float, lon: float) -> tuple[float, float, list[House]]:
    """House cusps in the Placidus system (time-trisected semi-arcs), Porphyry where undefined.

    The angles (1/ASC, 10/MC, and their opposites 7/4) are exact; the four
    intermediate cusps 11, 12, 2, 3 are solved iteratively from the semi-arc
    relation and their opposites (5, 6, 8, 9) mirror them by 180°. Validated cusp
    for cusp against Swiss Ephemeris. Within the polar circles (see :func:`placidus_defined`)
    Placidus does not exist and, like Swiss Ephemeris, this returns :func:`porphyry_houses`;
    callers report the system used with :func:`effective_house_system`. Until 2026-09-14 the
    clamped semi-arc produced out-of-order and repeated cusps there.
    """
    if not placidus_defined(lat):
        return porphyry_houses(dt, lat, lon)
    lst = _local_sidereal_time(dt, lon)
    asc = _ascendant(lst, lat, _julian_day(dt), lon)
    mc = _midheaven(lst)
    ramc_rad = math.radians(lst * 15.0)
    lat_rad = math.radians(lat)

    cusps: dict[int, float] = {1: asc % 360.0, 10: mc % 360.0}
    cusps[7] = (asc + 180.0) % 360.0
    cusps[4] = (mc + 180.0) % 360.0
    for number, (fraction, below) in _PLACIDUS_SPEC.items():
        cusp = _placidus_cusp(ramc_rad, lat_rad, fraction, below)
        cusps[number] = cusp
        cusps[number - 6 if number > 6 else number + 6] = (cusp + 180.0) % 360.0

    houses = [House(n, cusps[n], _sign(cusps[n])) for n in range(1, 13)]
    return asc, mc, houses


def effective_house_system(house_system: str, lat: float) -> str:
    """Return the house system at ``lat``, using Porphyry where Placidus is undefined."""
    if house_system == "placidus" and not placidus_defined(lat):
        return "porphyry"
    return house_system


def _direction(value: float) -> int:
    """Sign of ``value`` as -1, 0 or 1."""
    return (value > 0) - (value < 0)


def aspect_is_applying(
    first_longitude: float,
    first_speed: float,
    second_longitude: float,
    second_speed: float,
    angle: float,
) -> bool:
    """Whether the aspect ``angle`` between two bodies is tightening at this moment.

    The separation is ``|Δ|`` with ``Δ`` the signed longitude difference wrapped to
    ``(-180, 180]``; it changes at ``sign(Δ)·(v₁ − v₂)``. The orb ``|separation − angle|`` shrinks
    when that rate points toward the exact angle. An exact aspect, or two bodies at the same
    speed, is not applying.
    """
    signed = (first_longitude - second_longitude + 180.0) % 360.0 - 180.0
    separation_rate = _direction(signed) * (first_speed - second_speed)
    orb_rate = _direction(abs(signed) - angle) * separation_rate
    return orb_rate < 0


def detect_aspects(
    positions: dict[Planet, PlanetPosition],
    include_minor: bool = True,
) -> list[Aspect]:
    """Every aspect within orb between each pair of ``positions``.

    ``applying`` uses the bodies' real daily motion (see :func:`aspect_is_applying`), and
    ``strength`` falls linearly from 1 at exact to 0 at the edge of the orb. Quincunx and
    semisextile are skipped unless ``include_minor``.
    """
    planets = list(positions.keys())
    results = []
    for i, p1 in enumerate(planets):
        for p2 in planets[i + 1 :]:
            diff = abs(positions[p1].longitude - positions[p2].longitude)
            if diff > 180:
                diff = 360 - diff
            for atype, (angle, orb) in ASPECT_DEFS.items():
                if not include_minor and atype in ("quincunx", "semisextile"):
                    continue
                error = abs(diff - angle)
                if error <= orb:
                    results.append(
                        Aspect(
                            p1,
                            p2,
                            atype,
                            round(error, 2),
                            aspect_is_applying(
                                positions[p1].longitude,
                                positions[p1].speed,
                                positions[p2].longitude,
                                positions[p2].speed,
                                angle,
                            ),
                            round(1.0 - error / orb, 3),
                        )
                    )
    return results


def _pairs(aspects: list[Aspect], kind: str) -> set[frozenset[Planet]]:
    """Unordered pairs of two distinct bodies joined by aspects of ``kind``."""
    return {
        frozenset((a.planet1, a.planet2))
        for a in aspects
        if a.aspect_type == kind and a.planet1 != a.planet2
    }


def _in_planet_order(pair: frozenset[Planet]) -> tuple[Planet, Planet]:
    """Return the two bodies of ``pair`` in :class:`Planet` declaration order."""
    first, second = sorted(pair, key=_PLANET_ORDER.__getitem__)
    return first, second


def detect_patterns(aspects: list[Aspect]) -> list[str]:
    """Identify the classical chart configurations among ``aspects``.

    Detects Grand Trines (three planets mutually trine), T-Squares (an
    opposition whose two ends both square a third apex planet) and Yods (a
    "Finger of God": two planets in sextile that are both quincunx a common
    apex). The aspect list must already include the minor aspects — quincunxes
    and sextiles — for Yods to surface (see :func:`detect_aspects`).

    Each configuration is reported once, with bodies in :class:`Planet` order, and the list
    order is deterministic: Grand Trines, then T-Squares, then Yods.

    Parameters
    ----------
    aspects : list[Aspect]
        Pairwise aspects of a chart, as produced by :func:`detect_aspects`.

    Returns
    -------
    list[str]
        One human-readable label per configuration found, e.g.
        ``"Yod: mars apex, venus-jupiter"``.
    """
    trines = _pairs(aspects, "trine")
    patterns = [
        f"Grand Trine: {first.value}, {second.value}, {third.value}"
        for first, second, third in combinations(Planet, 3)
        if {
            frozenset((first, second)),
            frozenset((second, third)),
            frozenset((first, third)),
        }
        <= trines
    ]

    squares = _pairs(aspects, "square")
    for p1, p2 in sorted(
        (_in_planet_order(pair) for pair in _pairs(aspects, "opposition")),
        key=lambda ends: (_PLANET_ORDER[ends[0]], _PLANET_ORDER[ends[1]]),
    ):
        for apex in Planet:
            if apex in (p1, p2):
                continue
            if frozenset((apex, p1)) in squares and frozenset((apex, p2)) in squares:
                patterns.append(f"T-Square: {apex.value} apex, {p1.value}-{p2.value}")

    patterns.extend(_detect_yods(aspects))
    return patterns


def _detect_yods(aspects: list[Aspect]) -> list[str]:
    """Find Yods: a sextile whose two planets are each quincunx a shared apex."""
    sextiles = sorted(
        (_in_planet_order(pair) for pair in _pairs(aspects, "sextile")),
        key=lambda ends: (_PLANET_ORDER[ends[0]], _PLANET_ORDER[ends[1]]),
    )
    quincunxes = _pairs(aspects, "quincunx")
    yods = []
    for base1, base2 in sextiles:
        for apex in Planet:
            if apex in (base1, base2):
                continue
            if frozenset((apex, base1)) in quincunxes and frozenset((apex, base2)) in quincunxes:
                yods.append(f"Yod: {apex.value} apex, {base1.value}-{base2.value}")
    return yods


def dignity(planet: Planet, sign: ZodiacSign) -> str:
    """Dignity of ``planet`` in ``sign``: domicile, exaltation, detriment, fall or peregrine.

    Uses the modern rulerships (Pluto, Uranus and Neptune for Scorpio, Aquarius and Pisces).
    """
    if RULERSHIPS.get(sign) == planet:
        return "domicile"
    if planet in EXALTATIONS and EXALTATIONS[planet][0] == sign:
        return "exaltation"
    opposite = SIGN_LIST[(SIGN_LIST.index(sign) + 6) % 12]
    if RULERSHIPS.get(opposite) == planet:
        return "detriment"
    if planet in EXALTATIONS and EXALTATIONS[planet][0] == opposite:
        return "fall"
    return "peregrine"


class AstrologyCalculator:
    """Computes natal charts: ephemeris, houses, aspects, patterns, dignities."""

    def calculate_chart(
        self,
        dt: datetime,
        lat: float,
        lon: float,
        tz_offset: float = 0,
        house_system: str = "whole_sign",
    ) -> NatalChart:
        """Chart for ``dt`` at a site; aspects are derived from the positions the chart shows.

        ``tz_offset`` is accepted for call compatibility and unused: the moment is ``dt`` itself,
        and a naive ``dt`` is read as UTC.
        """
        series = position_series([dt])
        positions = series.positions[0]
        if house_system == "placidus":
            asc, mc, houses = placidus_houses(dt, lat, lon)
        elif house_system == "equal":
            asc, mc, houses = equal_houses(dt, lat, lon)
        else:
            asc, mc, houses = whole_sign_houses(dt, lat, lon)
        aspects = detect_aspects(positions)
        return NatalChart(
            dt=dt,
            latitude=lat,
            longitude=lon,
            positions=positions,
            houses=houses,
            aspects=aspects,
            ascendant=asc,
            midheaven=mc,
            patterns=detect_patterns(aspects),
            ephemeris_source=series.source,
            ephemeris_kernel=series.kernel,
            ephemeris_extrapolated=series.extrapolated,
        )

    def current_positions(self) -> dict[str, dict[str, Any]]:
        """Return rounded positions of every body at the current UTC moment."""
        now = datetime.now(UTC)
        return {
            p.value: {
                "longitude": round(pos.longitude, 2),
                "sign": pos.sign.value,
                "degree": round(pos.degree_in_sign, 2),
                "retrograde": pos.retrograde,
            }
            for p, pos in all_positions(now).items()
        }

    def fixed_star_conjunctions(
        self,
        positions: dict[Planet, PlanetPosition],
        moment: datetime,
        orb: float = 1.5,
    ) -> list[dict[str, Any]]:
        """Bodies within ``orb`` degrees of a fixed star at ``moment``.

        Star longitudes are precessed from J2000 to ``moment`` so they share the equinox of date
        with the positions; the reported ``longitude`` is that precessed value.
        """
        precession = precession_in_longitude_deg(_julian_day(moment))
        results = []
        for star, (j2000_longitude, nature, meaning) in FIXED_STARS.items():
            lon = (j2000_longitude + precession) % 360.0
            for planet, pos in positions.items():
                diff = abs(pos.longitude - lon)
                if diff > 180:
                    diff = 360 - diff
                if diff <= orb:
                    results.append(
                        {
                            "star": star,
                            "planet": planet.value,
                            "orb": round(diff, 2),
                            "longitude": round(lon, 3),
                            "nature": nature,
                            "meaning": meaning,
                        }
                    )
        return results

    def chart_to_dict(self, chart: NatalChart) -> dict[str, Any]:
        """JSON payload of ``chart`` with dignities, Arabic Parts and ephemeris provenance."""
        # Local import avoids a circular dependency (arabic_parts imports from
        # this module for its Planet/sign primitives).
        from fluctara.cosmic.arabic_parts import compute_all_parts

        parts = compute_all_parts(chart.ascendant, chart.positions, chart.houses)
        return {
            "datetime": chart.dt.isoformat(),
            "latitude": chart.latitude,
            "longitude": chart.longitude,
            "ascendant": round(chart.ascendant, 2),
            "midheaven": round(chart.midheaven, 2),
            "planets": {
                p.value: {
                    "longitude": round(pos.longitude, 2),
                    "sign": pos.sign.value,
                    "degree": round(pos.degree_in_sign, 2),
                    "retrograde": pos.retrograde,
                    "dignity": dignity(p, pos.sign),
                }
                for p, pos in chart.positions.items()
            },
            "houses": [
                {"number": h.number, "cusp": round(h.cusp, 2), "sign": h.sign.value}
                for h in chart.houses
            ],
            "aspects": [
                {
                    "planet1": a.planet1.value,
                    "planet2": a.planet2.value,
                    "type": a.aspect_type,
                    "orb": a.orb,
                    "applying": a.applying,
                    "strength": a.strength,
                }
                for a in chart.aspects
            ],
            "patterns": chart.patterns,
            "ephemeris": {
                "source": chart.ephemeris_source.value,
                "kernel": chart.ephemeris_kernel,
                "extrapolated_bodies": list(chart.ephemeris_extrapolated),
            },
            "arabic_parts": [
                {
                    "key": part.key,
                    "name": part.name,
                    "formula": part.formula,
                    "longitude": round(part.longitude, 2),
                    "sign": part.sign.value,
                    "degree": round(part.degree_in_sign, 2),
                    "meaning": part.meaning,
                }
                for part in parts
            ],
        }
