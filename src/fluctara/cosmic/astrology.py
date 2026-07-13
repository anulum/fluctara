# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Astrology
"""Astrological chart calculator — ephemeris, houses, aspects, patterns, dignities.

DISCLAIMER: This module is experimental/entertainment. Astrological interpretations
(zodiac signs, aspects, house rulerships) are NOT evidence-based science. The orbital
mechanics (simplified Meeus ephemeris) are valid astronomy; the astrological layer
is cultural tradition. Do not use for clinical or medical decisions.

Ephemeris uses simplified mean orbital elements (Meeus, Ch. 31).
Aspect orbs follow standard practice (Houlding 2006).

Rust path: _julian_day → py_julian_day, _planet_longitude → py_planet_longitude,
all_positions → py_all_positions, detect_aspects → py_compute_aspects,
_ascendant → py_ascendant."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

try:
    from fluctara_engine import (
        py_all_positions as _rust_all_positions,
    )
    from fluctara_engine import (
        py_ascendant as _rust_ascendant,
    )
    from fluctara_engine import (
        py_compute_aspects as _rust_compute_aspects,
    )
    from fluctara_engine import (
        py_julian_day as _rust_julian_day,
    )
    from fluctara_engine import (
        py_planet_longitude as _rust_planet_longitude,
    )

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False


class Planet(StrEnum):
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

# Mean orbital elements: (L0_deg at J2000, rate_deg_per_day) — Meeus Ch.31
ELEMENTS: dict[Planet, tuple[float, float]] = {
    Planet.MERCURY: (252.251, 4.09233),
    Planet.VENUS: (181.980, 1.60217),
    Planet.MARS: (355.433, 0.52403),
    Planet.JUPITER: (34.351, 0.08309),
    Planet.SATURN: (50.077, 0.03346),
    Planet.URANUS: (314.055, 0.01173),
    Planet.NEPTUNE: (304.349, 0.00598),
    Planet.PLUTO: (238.929, 0.00397),
    Planet.CHIRON: (209.0, 0.01971),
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

FIXED_STARS: dict[str, tuple[float, str, str]] = {
    "Regulus": (149.83, "Mars/Jupiter", "success, fame"),
    "Spica": (203.83, "Venus/Mercury", "brilliance"),
    "Antares": (249.77, "Mars/Jupiter", "intensity"),
    "Aldebaran": (69.95, "Mars", "courage"),
    "Fomalhaut": (333.85, "Venus/Mercury", "idealism"),
    "Algol": (56.17, "Saturn/Jupiter", "transformation"),
    "Sirius": (104.07, "Jupiter/Mars", "ambition"),
    "Vega": (285.27, "Venus/Mercury", "artistic talent"),
}

J2000 = 2451545.0


@dataclass
class PlanetPosition:
    planet: Planet
    longitude: float
    sign: ZodiacSign
    degree_in_sign: float
    retrograde: bool
    speed: float


@dataclass
class Aspect:
    planet1: Planet
    planet2: Planet
    aspect_type: str
    orb: float
    applying: bool
    strength: float


@dataclass
class House:
    number: int
    cusp: float
    sign: ZodiacSign


@dataclass
class NatalChart:
    dt: datetime
    latitude: float
    longitude: float
    positions: dict[Planet, PlanetPosition] = field(default_factory=dict)
    houses: list[House] = field(default_factory=list)
    aspects: list[Aspect] = field(default_factory=list)
    ascendant: float = 0.0
    midheaven: float = 0.0
    patterns: list[str] = field(default_factory=list)


def _julian_day(dt: datetime) -> float:
    """Rust path: py_julian_day (Meeus Ch. 7)."""
    if _HAS_RUST:
        return float(_rust_julian_day(dt.year, dt.month, dt.day, dt.hour, dt.minute, dt.second))
    y, m = dt.year, dt.month
    if m <= 2:
        y -= 1
        m += 12
    A = y // 100
    B = 2 - A + A // 4
    day_frac = (dt.hour + dt.minute / 60 + dt.second / 3600) / 24
    return int(365.25 * (y + 4716)) + int(30.6001 * (m + 1)) + dt.day + B - 1524.5 + day_frac


def _days_j2000(dt: datetime) -> float:
    return _julian_day(dt) - J2000


def _sign(lon: float) -> ZodiacSign:
    return SIGN_LIST[int(lon / 30) % 12]


def _sun_longitude(d: float) -> float:
    L = (280.460 + 0.9856474 * d) % 360
    g = math.radians((357.528 + 0.9856003 * d) % 360)
    return (L + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g)) % 360


def _moon_longitude(d: float) -> float:
    L = (218.316 + 13.176396 * d) % 360
    M = math.radians((134.963 + 13.064993 * d) % 360)
    return (L + 6.289 * math.sin(M)) % 360


def _planet_longitude(planet: Planet, d: float) -> float:
    """Rust path: py_planet_longitude (Meeus Ch. 31, simplified elements)."""
    if _HAS_RUST:
        jd = d + J2000
        result = _rust_planet_longitude(planet.value, jd)
        if result is not None:
            return float(result)
    if planet == Planet.SUN:
        return _sun_longitude(d)
    if planet == Planet.MOON:
        return _moon_longitude(d)
    if planet == Planet.NORTH_NODE:
        return (125.044 - 0.0529539 * d) % 360
    elem = ELEMENTS.get(planet)
    if not elem:
        return 0.0
    return (elem[0] + elem[1] * d) % 360


def _planet_speed(planet: Planet) -> float:
    if planet == Planet.SUN:
        return 0.9856
    if planet == Planet.MOON:
        return 13.176
    if planet == Planet.NORTH_NODE:
        return -0.0530
    elem = ELEMENTS.get(planet)
    return elem[1] if elem else 0.0


def _is_retrograde(planet: Planet, dt: datetime) -> bool:
    if planet in (Planet.SUN, Planet.MOON):
        return False
    if planet == Planet.NORTH_NODE:
        return True
    d1 = _days_j2000(dt)
    d2 = _days_j2000(dt + timedelta(days=1))
    diff = (_planet_longitude(planet, d2) - _planet_longitude(planet, d1) + 180) % 360 - 180
    return diff < 0


def all_positions(dt: datetime) -> dict[Planet, PlanetPosition]:
    """Rust path: py_all_positions (all planets at Julian Day)."""
    if _HAS_RUST:
        jd = _julian_day(dt)
        raw = _rust_all_positions(jd)
        positions = {}
        for name, lon, sign_str, deg, speed in raw:
            try:
                planet = Planet(name)
            except ValueError:
                continue
            positions[planet] = PlanetPosition(
                planet=planet,
                longitude=lon,
                sign=(
                    ZodiacSign(sign_str)
                    if sign_str in ZodiacSign.__members__.values()
                    else _sign(lon)
                ),
                degree_in_sign=deg,
                retrograde=speed < 0,
                speed=speed,
            )
        return positions
    d = _days_j2000(dt)
    positions = {}
    for p in Planet:
        lon = _planet_longitude(p, d)
        positions[p] = PlanetPosition(
            planet=p,
            longitude=lon,
            sign=_sign(lon),
            degree_in_sign=lon % 30,
            retrograde=_is_retrograde(p, dt),
            speed=_planet_speed(p),
        )
    return positions


def _local_sidereal_time(dt: datetime, longitude: float) -> float:
    d = _days_j2000(dt)
    gst = (280.46061837 + 360.98564736629 * d) % 360
    return ((gst + longitude) % 360) / 15.0


def _ascendant(lst_h: float, lat: float, jd: float = 0.0, lon: float = 0.0) -> float:
    """Rust path: py_ascendant (rising sign calculation)."""
    if _HAS_RUST and jd > 0:
        return float(_rust_ascendant(jd, lon, lat))
    lst = math.radians(lst_h * 15)
    la = math.radians(lat)
    obl = math.radians(23.4393)
    # atan2(cos, -(…)) places the ascendant on the eastern (rising) horizon; the
    # earlier atan2(-cos, +(…)) returned the point 180° away (the descendant),
    # confirmed against Swiss Ephemeris `swe.houses`.
    return (
        math.degrees(
            math.atan2(
                math.cos(lst),
                -(math.sin(lst) * math.cos(obl) + math.tan(la) * math.sin(obl)),
            )
        )
        % 360
    )


def _midheaven(lst_h: float) -> float:
    lst = math.radians(lst_h * 15)
    obl = math.radians(23.4393)
    return (
        math.degrees(
            math.atan2(
                math.sin(lst),
                math.cos(lst) * math.cos(obl),
            )
        )
        % 360
    )


def whole_sign_houses(dt: datetime, lat: float, lon: float) -> tuple[float, float, list[House]]:
    lst = _local_sidereal_time(dt, lon)
    asc = _ascendant(lst, lat, _julian_day(dt), lon)
    mc = _midheaven(lst)
    idx = int(asc / 30) % 12
    houses = [House(i + 1, ((idx + i) % 12) * 30.0, SIGN_LIST[(idx + i) % 12]) for i in range(12)]
    return asc, mc, houses


def equal_houses(dt: datetime, lat: float, lon: float) -> tuple[float, float, list[House]]:
    lst = _local_sidereal_time(dt, lon)
    asc = _ascendant(lst, lat, _julian_day(dt), lon)
    mc = _midheaven(lst)
    houses = [House(i + 1, (asc + i * 30) % 360, _sign((asc + i * 30) % 360)) for i in range(12)]
    return asc, mc, houses


_OBLIQUITY_RAD = math.radians(23.4393)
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


def placidus_houses(dt: datetime, lat: float, lon: float) -> tuple[float, float, list[House]]:
    """House cusps in the Placidus system (time-trisected semi-arcs).

    The angles (1/ASC, 10/MC, and their opposites 7/4) are exact; the four
    intermediate cusps 11, 12, 2, 3 are solved iteratively from the semi-arc
    relation and their opposites (5, 6, 8, 9) mirror them by 180°. Validated cusp
    for cusp against Swiss Ephemeris. Placidus is undefined above the polar circle;
    there the ascensional difference is clamped and cusps degrade rather than raise.
    """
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


def detect_aspects(
    positions: dict[Planet, PlanetPosition],
    include_minor: bool = True,
) -> list[Aspect]:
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
                    applying = (
                        positions[p1].speed > positions[p2].speed
                        if not positions[p1].retrograde
                        else positions[p1].speed < positions[p2].speed
                    )
                    results.append(
                        Aspect(
                            p1,
                            p2,
                            atype,
                            round(error, 2),
                            applying,
                            round(1.0 - error / orb, 3),
                        )
                    )
    return results


def detect_patterns(aspects: list[Aspect]) -> list[str]:
    """Identify the classical chart configurations among ``aspects``.

    Detects Grand Trines (three planets mutually trine), T-Squares (an
    opposition whose two ends both square a third apex planet) and Yods (a
    "Finger of God": two planets in sextile that are both quincunx a common
    apex). The aspect list must already include the minor aspects — quincunxes
    and sextiles — for Yods to surface (see :func:`detect_aspects`).

    Parameters
    ----------
    aspects
        Pairwise aspects of a chart, as produced by :func:`detect_aspects`.

    Returns
    -------
    list[str]
        One human-readable label per configuration found, e.g.
        ``"Yod: mars apex, venus-jupiter"``.
    """
    patterns = []
    trines = [(a.planet1, a.planet2) for a in aspects if a.aspect_type == "trine"]
    for i, (a, b) in enumerate(trines):
        for c, d in trines[i + 1 :]:
            planets = {a, b, c, d}
            if len(planets) == 3:
                patterns.append(f"Grand Trine: {', '.join(p.value for p in planets)}")

    squares = {(a.planet1, a.planet2) for a in aspects if a.aspect_type == "square"}
    opps = {(a.planet1, a.planet2) for a in aspects if a.aspect_type == "opposition"}
    for p1, p2 in opps:
        for apex in Planet:
            if apex in (p1, p2):
                continue
            has_sq1 = (apex, p1) in squares or (p1, apex) in squares
            has_sq2 = (apex, p2) in squares or (p2, apex) in squares
            if has_sq1 and has_sq2:
                patterns.append(f"T-Square: {apex.value} apex, {p1.value}-{p2.value}")

    patterns.extend(_detect_yods(aspects))
    return patterns


def _detect_yods(aspects: list[Aspect]) -> list[str]:
    """Find Yods: a sextile whose two planets are each quincunx a shared apex."""
    sextiles = [(a.planet1, a.planet2) for a in aspects if a.aspect_type == "sextile"]
    quincunxes = {frozenset((a.planet1, a.planet2)) for a in aspects if a.aspect_type == "quincunx"}
    yods = []
    for base1, base2 in sextiles:
        for apex in Planet:
            if apex in (base1, base2):
                continue
            if frozenset((apex, base1)) in quincunxes and frozenset((apex, base2)) in quincunxes:
                yods.append(f"Yod: {apex.value} apex, {base1.value}-{base2.value}")
    return yods


def dignity(planet: Planet, sign: ZodiacSign) -> str:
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
        """Rust path: py_all_positions + py_compute_aspects for chart data."""
        positions = all_positions(dt)
        if house_system == "placidus":
            asc, mc, houses = placidus_houses(dt, lat, lon)
        elif house_system == "equal":
            asc, mc, houses = equal_houses(dt, lat, lon)
        else:
            asc, mc, houses = whole_sign_houses(dt, lat, lon)
        if _HAS_RUST:
            jd = _julian_day(dt)
            raw_aspects = _rust_compute_aspects(jd)
            aspects = []
            for p1_name, p2_name, asp_type, orb_val, strength in raw_aspects:
                try:
                    aspects.append(
                        Aspect(
                            Planet(p1_name),
                            Planet(p2_name),
                            asp_type,
                            round(orb_val, 2),
                            False,
                            round(strength, 3),
                        )
                    )
                except ValueError:
                    continue
        else:
            aspects = detect_aspects(positions)
        patterns = detect_patterns(aspects)
        return NatalChart(
            dt=dt,
            latitude=lat,
            longitude=lon,
            positions=positions,
            houses=houses,
            aspects=aspects,
            ascendant=asc,
            midheaven=mc,
            patterns=patterns,
        )

    def current_positions(self) -> dict[str, dict[str, Any]]:
        now = datetime.utcnow()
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
        self, positions: dict[Planet, PlanetPosition], orb: float = 1.5
    ) -> list[dict[str, Any]]:
        results = []
        for star, (lon, nature, meaning) in FIXED_STARS.items():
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
                            "nature": nature,
                            "meaning": meaning,
                        }
                    )
        return results

    def chart_to_dict(self, chart: NatalChart) -> dict[str, Any]:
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
