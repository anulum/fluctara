# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Ephemeris
"""Apparent geocentric positions of the chart bodies.

Every longitude this module returns is the apparent geocentric ecliptic longitude referred to the
true equinox of date (the tropical zodiac), in degrees on ``[0, 360)``. Every speed is the rate of
that longitude in degrees per day, negative while a body is retrograde. Moments are civil
datetimes; a naive datetime is read as UTC.

Two sources meet that contract.

**JPL development ephemeris.** When a JPL SPK file is present (``FLUCTARA_SKYFIELD_EPHEMERIS``, or
``de421.bsp`` in ``FLUCTARA_SKYFIELD_CACHE``, default ``~/.cgp_ephemeris``), Skyfield observes the
Sun, Moon and planets from the Earth with light time, aberration, light deflection, precession and
nutation. Against JPL Horizons apparent longitudes sampled every 37 days over 1900–2052, DE421
through this path agrees to within 1.2″ for the Sun and planets and 1.8″ for the Moon, DE440s to
within 0.6″ and 1.7″. DE421 covers 1899-07-29 to 2053-10-09 and DE440s 1849-12-26 to 2150-01-22,
where the unknown future rotation of the Earth adds up to 47″ for the Moon by 2149. A request
outside the file's coverage is answered by the approximate model. The file is never downloaded
while serving a request unless ``FLUCTARA_ENABLE_SKYFIELD_DOWNLOAD=1``.

**Approximate model.** Without the file, or outside its coverage:

* planets from the JPL approximate Keplerian elements (Table 1 for 1800–2050, Tables 2a and 2b
  otherwise), the Earth from the Earth–Moon barycentre less the lunar offset;
* the Moon from the ELP-2000/82 series of Meeus, chapter 47 (longitude and distance terms);
* Pluto and Chiron from JPL Horizons osculating elements every four years, 1800–2200, propagated
  as two-body orbits from the nearest epoch;
* light time, annual aberration, IAU 1976 precession and the four largest IAU 1980 nutation terms;
* ΔT from the Espenak–Meeus polynomials.

Worst residuals against JPL Horizons, sampled every 37 days over 1800–2200: Sun 53″, Moon 19″
before 2050 and 237″ by 2200, Mercury 55″, Venus 155″, Mars 480″, Jupiter 694″, Saturn 1343″,
Uranus 944″, Neptune 343″, Pluto 18″, Chiron 104″. Outside 1800–2200 the Pluto and Chiron
orbits are extrapolated from the end epochs and degrade quickly (8.7° for Pluto around AD 600);
the planetary tables are published as valid for 3000 BC–AD 3000. Every series reports the bodies
it served outside these spans, so a caller can show or withhold them.

Chiron is absent from the JPL planetary files and the lunar node is a defined point, not a body,
so both always come from the approximate model; the node is the mean ascending node with
nutation added. The Rust engine (``fluctara_engine.py_all_positions``) implements the same
approximate model bit for bit and serves it when installed and verified (see
:func:`engine_positions`); the parity tests hold the two together.

This module computes astronomy only. Astrological meaning placed on these positions elsewhere in
the product is cultural tradition, not evidence-based science.
"""

from __future__ import annotations

import hashlib
import importlib
import logging
import math
import os
import weakref
from bisect import bisect_right
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from functools import cache
from pathlib import Path
from typing import Any, NamedTuple

from fluctara.constants import ASTRONOMICAL_UNIT_KM, LIGHT_AU_PER_DAY
from fluctara.cosmic.ephemeris_data import (
    CHIRON_OSCULATING_ELEMENTS,
    ELEMENTS_1800_2050,
    ELEMENTS_3000BC_3000AD,
    LUNAR_LONGITUDE_DISTANCE_TERMS,
    MAJOR_BODIES,
    MEAN_ANOMALY_TERMS_3000BC_3000AD,
    PLUTO_OSCULATING_ELEMENTS,
    OrbitalElementRates,
    OsculatingElements,
)

logger = logging.getLogger(__name__)

BODIES: tuple[str, ...] = (
    "sun",
    "moon",
    "mercury",
    "venus",
    "mars",
    "jupiter",
    "saturn",
    "uranus",
    "neptune",
    "pluto",
    "north_node",
    "chiron",
)
"""Chart bodies in output order."""

EPHEMERIS_PATH_ENV = "FLUCTARA_SKYFIELD_EPHEMERIS"
EPHEMERIS_SHA256_ENV = "FLUCTARA_SKYFIELD_EPHEMERIS_SHA256"
EPHEMERIS_CACHE_ENV = "FLUCTARA_SKYFIELD_CACHE"
EPHEMERIS_DOWNLOAD_ENV = "FLUCTARA_ENABLE_SKYFIELD_DOWNLOAD"
DEFAULT_EPHEMERIS_CACHE = "~/.cgp_ephemeris"
DEFAULT_EPHEMERIS_FILE = "de421.bsp"

J2000_JD = 2451545.0
DAYS_PER_CENTURY = 36525.0
SPEED_STEP_DAYS = 1.0 / 24.0
"""Half-width of the central difference that yields speeds."""

_LIGHT_AU_PER_DAY = LIGHT_AU_PER_DAY
_AU_KM = ASTRONOMICAL_UNIT_KM
_EARTH_MOON_MASS_RATIO = 81.30056
_OBLIQUITY_J2000_ARCSEC = 84381.448
_ARCSEC = math.pi / (180.0 * 3600.0)
_LIGHT_TIME_ITERATIONS = 3
_KEPLER_ITERATIONS = 12
_TABLE_1_CENTURIES = (-2.0, 0.5)
_EARTH_MOON_BARYCENTER = MAJOR_BODIES.index("earth_moon_barycenter")

_SPK_TARGETS: dict[str, str] = {
    "sun": "sun",
    "moon": "moon",
    "mercury": "mercury",
    "venus": "venus",
    "mars": "mars",
    "jupiter": "jupiter barycenter",
    "saturn": "saturn barycenter",
    "uranus": "uranus barycenter",
    "neptune": "neptune barycenter",
    "pluto": "pluto barycenter",
}
_SPK_BARYCENTRES: dict[str, str] = {"mars": "mars barycenter"}
"""What stands in for a centre that a file leaves out, as DE430, DE440 and DE441 do for Mars.

Its moons are so light that the two points lie a few centimetres apart."""
SPK_BODIES: tuple[str, ...] = tuple(_SPK_TARGETS)
"""Bodies a JPL planetary file can serve; the others always come from the approximate model."""

# Espenak–Meeus ΔT polynomials (NASA GSFC, "Polynomial Expressions for Delta T"): each segment is
# (first decimal year, origin year, scale in years, coefficients from the constant term up). The
# 2050–2150 expression -20 + 32u² - 0.5628(2150 - y) is expanded in u = (y - 1820)/100.
_DELTA_T_SEGMENTS: tuple[tuple[float, float, float, tuple[float, ...]], ...] = (
    (-math.inf, 1820.0, 100.0, (-20.0, 0.0, 32.0)),
    (
        -500.0,
        0.0,
        100.0,
        (10583.6, -1014.41, 33.78311, -5.952053, -0.1798452, 0.022174192, 0.0090316521),
    ),
    (
        500.0,
        1000.0,
        100.0,
        (1574.2, -556.01, 71.23472, 0.319781, -0.8503463, -0.005050998, 0.0083572073),
    ),
    (1600.0, 1600.0, 1.0, (120.0, -0.9808, -0.01532, 1.0 / 7129.0)),
    (1700.0, 1700.0, 1.0, (8.83, 0.1603, -0.0059285, 0.00013336, -1.0 / 1174000.0)),
    (
        1800.0,
        1800.0,
        1.0,
        (
            13.72,
            -0.332447,
            0.0068612,
            0.0041116,
            -0.00037436,
            0.0000121272,
            -0.0000001699,
            0.000000000875,
        ),
    ),
    (1860.0, 1860.0, 1.0, (7.62, 0.5737, -0.251754, 0.01680668, -0.0004473624, 1.0 / 233174.0)),
    (1900.0, 1900.0, 1.0, (-2.79, 1.494119, -0.0598939, 0.0061966, -0.000197)),
    (1920.0, 1920.0, 1.0, (21.20, 0.84493, -0.076100, 0.0020936)),
    (1941.0, 1950.0, 1.0, (29.07, 0.407, -1.0 / 233.0, 1.0 / 2547.0)),
    (1961.0, 1975.0, 1.0, (45.45, 1.067, -1.0 / 260.0, -1.0 / 718.0)),
    (
        1986.0,
        2000.0,
        1.0,
        (63.86, 0.3345, -0.060374, 0.0017275, 0.000651814, 0.00002373599),
    ),
    (2005.0, 2000.0, 1.0, (62.92, 0.32217, 0.005589)),
    (2050.0, 1820.0, 100.0, (-205.724, 56.28, 32.0)),
    (2150.0, 1820.0, 100.0, (-20.0, 0.0, 32.0)),
)
_DELTA_T_STARTS = tuple(segment[0] for segment in _DELTA_T_SEGMENTS)

Vector = tuple[float, float, float]
EnginePositions = Callable[[float], Sequence[tuple[str, float, str, float, float]]]


class EphemerisSource(StrEnum):
    """Which model produced a set of positions."""

    JPL_SPK = "jpl_spk"
    APPROXIMATE = "approximate"


@dataclass(frozen=True, slots=True)
class BodyState:
    """Apparent longitude of date (degrees) and its rate (degrees per day)."""

    longitude: float
    speed: float


@dataclass(frozen=True, slots=True)
class Observation:
    """Full apparent geocentric place of one body from a JPL file.

    Ecliptic coordinates are of the true equinox of date, as are ``ra_hours`` and ``dec_deg``;
    ``speed`` is the ecliptic longitude rate in degrees per day.
    """

    longitude: float
    latitude: float
    distance_au: float
    ra_hours: float
    dec_deg: float
    speed: float


@dataclass(frozen=True, slots=True)
class EphemerisSeries:
    """Body states for a sequence of moments, all from one source.

    ``kernel`` names the SPK file when ``source`` is ``JPL_SPK`` and is empty otherwise.
    ``extrapolated`` lists the bodies served outside the span their model is validated for at
    one or more of the moments (see :func:`extrapolated_bodies`).
    """

    source: EphemerisSource
    kernel: str
    states: tuple[Mapping[str, BodyState], ...]
    extrapolated: tuple[str, ...] = ()


def julian_day_ut(moment: datetime) -> float:
    """Julian day on the UTC scale for a civil datetime; a naive datetime is read as UTC.

    The offset is subtracted arithmetically instead of through ``astimezone`` so a moment near
    ``datetime.min`` or ``datetime.max`` cannot overflow the calendar.
    """
    offset = moment.utcoffset()
    shift = offset.total_seconds() if offset is not None else 0.0
    seconds = (
        moment.hour * 3600.0
        + moment.minute * 60.0
        + moment.second
        + moment.microsecond / 1_000_000.0
        - shift
    )
    return moment.toordinal() + 1721424.5 + seconds / 86400.0


def _horner(value: float, coefficients: tuple[float, ...]) -> float:
    """Evaluate a polynomial whose coefficients run from the constant term up."""
    result = 0.0
    for coefficient in reversed(coefficients):
        result = result * value + coefficient
    return result


def delta_t_seconds(jd_ut: float) -> float:
    """ΔT = TT − UT in seconds from the Espenak–Meeus polynomials."""
    year = 2000.0 + (jd_ut - 2451544.5) / 365.2425
    _, origin, scale, coefficients = _DELTA_T_SEGMENTS[bisect_right(_DELTA_T_STARTS, year) - 1]
    return _horner((year - origin) / scale, coefficients)


def _kepler_position(
    semi_major_axis: float,
    eccentricity: float,
    inclination_deg: float,
    node_deg: float,
    perihelion_argument_deg: float,
    mean_anomaly_deg: float,
) -> Vector:
    """Heliocentric ecliptic position of a two-body orbit, in the frame of its elements.

    Kepler's equation is solved by a fixed count of Newton steps from ``M + e·sin M``; for the
    eccentricities tabulated here (at most 0.39) twelve steps reach machine precision.
    """
    mean_anomaly = math.radians(mean_anomaly_deg % 360.0)
    eccentric = mean_anomaly + eccentricity * math.sin(mean_anomaly)
    for _ in range(_KEPLER_ITERATIONS):
        eccentric -= (eccentric - eccentricity * math.sin(eccentric) - mean_anomaly) / (
            1.0 - eccentricity * math.cos(eccentric)
        )
    in_plane_x = semi_major_axis * (math.cos(eccentric) - eccentricity)
    in_plane_y = (
        semi_major_axis * math.sqrt(1.0 - eccentricity * eccentricity) * math.sin(eccentric)
    )
    cos_w = math.cos(math.radians(perihelion_argument_deg))
    sin_w = math.sin(math.radians(perihelion_argument_deg))
    cos_node = math.cos(math.radians(node_deg))
    sin_node = math.sin(math.radians(node_deg))
    cos_i = math.cos(math.radians(inclination_deg))
    sin_i = math.sin(math.radians(inclination_deg))
    return (
        (cos_w * cos_node - sin_w * sin_node * cos_i) * in_plane_x
        + (-sin_w * cos_node - cos_w * sin_node * cos_i) * in_plane_y,
        (cos_w * sin_node + sin_w * cos_node * cos_i) * in_plane_x
        + (-sin_w * sin_node + cos_w * cos_node * cos_i) * in_plane_y,
        sin_w * sin_i * in_plane_x + cos_w * sin_i * in_plane_y,
    )


def _major_heliocentric(index: int, jd_tt: float, table_1: bool) -> Vector:
    """Heliocentric J2000 ecliptic position of a major body from the JPL approximate elements."""
    centuries = (jd_tt - J2000_JD) / DAYS_PER_CENTURY
    table: tuple[OrbitalElementRates, ...] = (
        ELEMENTS_1800_2050 if table_1 else ELEMENTS_3000BC_3000AD
    )
    base, rate = table[index]
    semi_major_axis = base[0] + rate[0] * centuries
    eccentricity = base[1] + rate[1] * centuries
    inclination = base[2] + rate[2] * centuries
    mean_longitude = base[3] + rate[3] * centuries
    perihelion = base[4] + rate[4] * centuries
    node = base[5] + rate[5] * centuries
    mean_anomaly = mean_longitude - perihelion
    terms = MEAN_ANOMALY_TERMS_3000BC_3000AD.get(MAJOR_BODIES[index])
    if not table_1 and terms is not None:
        b, c, s, f = terms
        angle = math.radians(f * centuries)
        mean_anomaly += b * centuries * centuries + c * math.cos(angle) + s * math.sin(angle)
    return _kepler_position(
        semi_major_axis, eccentricity, inclination, node, perihelion - node, mean_anomaly
    )


def _nearest_elements(table: tuple[OsculatingElements, ...], jd_tt: float) -> OsculatingElements:
    """Element set whose epoch is nearest ``jd_tt``; a tie goes to the earlier epoch."""
    epochs = [elements.epoch_tdb for elements in table]
    after = bisect_right(epochs, jd_tt)
    if after == 0:
        return table[0]
    if after == len(table):
        return table[-1]
    before = table[after - 1]
    later = table[after]
    return later if later.epoch_tdb - jd_tt < jd_tt - before.epoch_tdb else before


class _ModelChoice(NamedTuple):
    """Element table and osculating sets chosen at a central instant.

    The neighbouring samples of a central difference, and the light-time retardation, reuse the
    choice, so switching tables or epochs between samples cannot put a jump into a speed.
    """

    table_1: bool
    pluto: OsculatingElements
    chiron: OsculatingElements


def _model_choice(jd_tt: float) -> _ModelChoice:
    """Choose Table 1 inside 1800–2050 and the osculating sets nearest ``jd_tt``."""
    centuries = (jd_tt - J2000_JD) / DAYS_PER_CENTURY
    return _ModelChoice(
        table_1=_TABLE_1_CENTURIES[0] <= centuries <= _TABLE_1_CENTURIES[1],
        pluto=_nearest_elements(PLUTO_OSCULATING_ELEMENTS, jd_tt),
        chiron=_nearest_elements(CHIRON_OSCULATING_ELEMENTS, jd_tt),
    )


def _osculating_heliocentric(elements: OsculatingElements, jd_tt: float) -> Vector:
    """Heliocentric J2000 ecliptic position propagated from one osculating element set."""
    return _kepler_position(
        elements.semi_major_axis_au,
        elements.eccentricity,
        elements.inclination_deg,
        elements.ascending_node_deg,
        elements.perihelion_argument_deg,
        elements.mean_anomaly_deg + elements.mean_motion_deg_per_day * (jd_tt - elements.epoch_tdb),
    )


def lunar_longitude_distance(jd_tt: float) -> tuple[float, float]:
    """Geocentric lunar longitude (mean equinox of date, degrees) and distance (km).

    Meeus, *Astronomical Algorithms*, chapter 47, with every term of Table 47.A.
    """
    t = (jd_tt - J2000_JD) / DAYS_PER_CENTURY
    t2 = t * t
    t3 = t2 * t
    t4 = t3 * t
    mean_longitude = (
        218.3164477 + 481267.88123421 * t - 0.0015786 * t2 + t3 / 538841.0 - t4 / 65194000.0
    )
    elongation = (
        297.8501921 + 445267.1114034 * t - 0.0018819 * t2 + t3 / 545868.0 - t4 / 113065000.0
    )
    solar_anomaly = 357.5291092 + 35999.0502909 * t - 0.0001535 * t2 + t3 / 24490000.0
    lunar_anomaly = (
        134.9633964 + 477198.8675055 * t + 0.0087414 * t2 + t3 / 69699.0 - t4 / 14712000.0
    )
    latitude_argument = (
        93.272095 + 483202.0175233 * t - 0.0036539 * t2 - t3 / 3526000.0 + t4 / 863310000.0
    )
    venus_term = 119.75 + 131.849 * t
    jupiter_term = 53.09 + 479264.29 * t
    eccentricity = 1.0 - 0.002516 * t - 0.0000074 * t2
    weights = (1.0, eccentricity, eccentricity * eccentricity)
    longitude_sum = (
        3958.0 * math.sin(math.radians(venus_term))
        + 1962.0 * math.sin(math.radians(mean_longitude - latitude_argument))
        + 318.0 * math.sin(math.radians(jupiter_term))
    )
    distance_sum = 0.0
    for (
        d,
        m,
        m_prime,
        f,
        longitude_coefficient,
        distance_coefficient,
    ) in LUNAR_LONGITUDE_DISTANCE_TERMS:
        argument = math.radians(
            d * elongation + m * solar_anomaly + m_prime * lunar_anomaly + f * latitude_argument
        )
        weight = weights[abs(m)]
        longitude_sum += longitude_coefficient * math.sin(argument) * weight
        distance_sum += distance_coefficient * math.cos(argument) * weight
    longitude = (mean_longitude + longitude_sum * 1e-6) % 360.0
    return longitude, 385000.56 + distance_sum * 1e-3


def nutation_in_longitude_deg(jd_tt: float) -> float:
    """Nutation in longitude Δψ in degrees from the four largest IAU 1980 terms (±0.5″)."""
    t = (jd_tt - J2000_JD) / DAYS_PER_CENTURY
    node = math.radians(125.04452 - 1934.136261 * t)
    solar = math.radians(280.4665 + 36000.7698 * t)
    lunar = math.radians(218.3165 + 481267.8813 * t)
    arcseconds = (
        -17.20 * math.sin(node)
        - 1.32 * math.sin(2.0 * solar)
        - 0.23 * math.sin(2.0 * lunar)
        + 0.21 * math.sin(2.0 * node)
    )
    return arcseconds / 3600.0


def mean_lunar_node_deg(jd_tt: float) -> float:
    """Longitude of the Moon's mean ascending node, mean equinox of date (Meeus 47.7)."""
    t = (jd_tt - J2000_JD) / DAYS_PER_CENTURY
    t2 = t * t
    return (
        125.0445479 - 1934.1362891 * t + 0.0020754 * t2 + t2 * t / 467441.0 - t2 * t2 / 60616000.0
    ) % 360.0


def _longitude_of_date(vector: Vector, jd_tt: float) -> float:
    """Mean-equinox-of-date ecliptic longitude of a J2000 ecliptic vector (IAU 1976 precession)."""
    t = (jd_tt - J2000_JD) / DAYS_PER_CENTURY
    t2 = t * t
    t3 = t2 * t
    obliquity_j2000 = _OBLIQUITY_J2000_ARCSEC * _ARCSEC
    x = vector[0]
    y = vector[1] * math.cos(obliquity_j2000) - vector[2] * math.sin(obliquity_j2000)
    z = vector[1] * math.sin(obliquity_j2000) + vector[2] * math.cos(obliquity_j2000)
    zeta = (2306.2181 * t + 0.30188 * t2 + 0.017998 * t3) * _ARCSEC
    zed = (2306.2181 * t + 1.09468 * t2 + 0.018203 * t3) * _ARCSEC
    theta = (2004.3109 * t - 0.42665 * t2 - 0.041833 * t3) * _ARCSEC
    cos_zeta, sin_zeta = math.cos(zeta), math.sin(zeta)
    cos_zed, sin_zed = math.cos(zed), math.sin(zed)
    cos_theta, sin_theta = math.cos(theta), math.sin(theta)
    x_date = (
        (cos_zeta * cos_zed * cos_theta - sin_zeta * sin_zed) * x
        + (-sin_zeta * cos_zed * cos_theta - cos_zeta * sin_zed) * y
        - cos_zed * sin_theta * z
    )
    y_date = (
        (cos_zeta * sin_zed * cos_theta + sin_zeta * cos_zed) * x
        + (-sin_zeta * sin_zed * cos_theta + cos_zeta * cos_zed) * y
        - sin_zed * sin_theta * z
    )
    z_date = cos_zeta * sin_theta * x - sin_zeta * sin_theta * y + cos_theta * z
    obliquity = (_OBLIQUITY_J2000_ARCSEC - 46.8150 * t - 0.00059 * t2 + 0.001813 * t3) * _ARCSEC
    ecliptic_y = y_date * math.cos(obliquity) + z_date * math.sin(obliquity)
    return math.degrees(math.atan2(ecliptic_y, x_date)) % 360.0


def precession_in_longitude_deg(jd: float) -> float:
    """General precession in ecliptic longitude from J2000 to ``jd`` (IAU 1976, degrees).

    Adding it to a J2000 ecliptic longitude refers the direction to the mean equinox of date; for
    a fixed star this ignores the star's proper motion and the small ecliptic tilt term.
    """
    t = (jd - J2000_JD) / DAYS_PER_CENTURY
    return (5029.0966 * t + 1.11113 * t * t) / 3600.0


def _earth_heliocentric(jd_tt: float, table_1: bool) -> Vector:
    """Heliocentric J2000 ecliptic position of the Earth: barycentre less the lunar offset.

    The lunar direction is moved from the equinox of date to J2000 by the general precession in
    longitude; the lunar latitude (at most 5.3°) is left out, which moves the Earth by at most
    about 440 km out of the ecliptic and changes no longitude measurably.
    """
    barycenter = _major_heliocentric(_EARTH_MOON_BARYCENTER, jd_tt, table_1)
    longitude, distance_km = lunar_longitude_distance(jd_tt)
    longitude_j2000 = math.radians(longitude - precession_in_longitude_deg(jd_tt))
    offset = distance_km / _AU_KM / (1.0 + _EARTH_MOON_MASS_RATIO)
    return (
        barycenter[0] - offset * math.cos(longitude_j2000),
        barycenter[1] - offset * math.sin(longitude_j2000),
        barycenter[2],
    )


def _heliocentric(body: str, jd_tt: float, choice: _ModelChoice) -> Vector:
    """Heliocentric J2000 ecliptic position of a body the approximate model observes."""
    if body == "sun":
        return (0.0, 0.0, 0.0)
    if body == "pluto":
        return _osculating_heliocentric(choice.pluto, jd_tt)
    if body == "chiron":
        return _osculating_heliocentric(choice.chiron, jd_tt)
    return _major_heliocentric(MAJOR_BODIES.index(body), jd_tt, choice.table_1)


def _apparent_longitude(
    body: str, jd_tt: float, choice: _ModelChoice, earth: Vector, earth_velocity: Vector
) -> float:
    """Mean-equinox apparent longitude: light-time iteration, then first-order aberration."""
    delay = 0.0
    geocentric: Vector = (0.0, 0.0, 0.0)
    distance = 0.0
    for _ in range(_LIGHT_TIME_ITERATIONS):
        position = _heliocentric(body, jd_tt - delay, choice)
        geocentric = (
            position[0] - earth[0],
            position[1] - earth[1],
            position[2] - earth[2],
        )
        distance = math.sqrt(
            geocentric[0] * geocentric[0]
            + geocentric[1] * geocentric[1]
            + geocentric[2] * geocentric[2]
        )
        delay = distance / _LIGHT_AU_PER_DAY
    aberrated: Vector = (
        geocentric[0] + distance * earth_velocity[0] / _LIGHT_AU_PER_DAY,
        geocentric[1] + distance * earth_velocity[1] / _LIGHT_AU_PER_DAY,
        geocentric[2] + distance * earth_velocity[2] / _LIGHT_AU_PER_DAY,
    )
    return _longitude_of_date(aberrated, jd_tt)


def _approximate_longitudes(
    jd_tt: float, choice: _ModelChoice, bodies: Sequence[str]
) -> dict[str, float]:
    """Apparent longitudes of date for ``bodies`` at one TT instant."""
    earth = _earth_heliocentric(jd_tt, choice.table_1)
    ahead = _major_heliocentric(_EARTH_MOON_BARYCENTER, jd_tt + 0.5, choice.table_1)
    behind = _major_heliocentric(_EARTH_MOON_BARYCENTER, jd_tt - 0.5, choice.table_1)
    earth_velocity = (ahead[0] - behind[0], ahead[1] - behind[1], ahead[2] - behind[2])
    nutation = nutation_in_longitude_deg(jd_tt)
    longitudes: dict[str, float] = {}
    for body in bodies:
        if body == "moon":
            mean = lunar_longitude_distance(jd_tt)[0]
        elif body == "north_node":
            mean = mean_lunar_node_deg(jd_tt)
        else:
            mean = _apparent_longitude(body, jd_tt, choice, earth, earth_velocity)
        longitudes[body] = (mean + nutation) % 360.0
    return longitudes


def _rate(behind: float, ahead: float) -> float:
    """Degrees per day between two longitudes ``2 * SPEED_STEP_DAYS`` apart, across 0°/360°."""
    return ((ahead - behind + 540.0) % 360.0 - 180.0) / (2.0 * SPEED_STEP_DAYS)


def approximate_states(jd_ut: float, bodies: Sequence[str] = BODIES) -> dict[str, BodyState]:
    """Approximate-model states for ``bodies`` at a UTC Julian day.

    One ΔT and one model choice (element table and osculating epochs, taken at the centre) serve
    all three samples of the central difference, so no boundary can leak into a speed.
    """
    jd_tt = jd_ut + delta_t_seconds(jd_ut) / 86400.0
    choice = _model_choice(jd_tt)
    now = _approximate_longitudes(jd_tt, choice, bodies)
    behind = _approximate_longitudes(jd_tt - SPEED_STEP_DAYS, choice, bodies)
    ahead = _approximate_longitudes(jd_tt + SPEED_STEP_DAYS, choice, bodies)
    return {body: BodyState(now[body], _rate(behind[body], ahead[body])) for body in bodies}


def engine_function(name: str) -> Any | None:
    """Attribute ``name`` of the compiled ``fluctara_engine``, or ``None`` without the engine."""
    try:
        engine = importlib.import_module("fluctara_engine")
    except ImportError:
        return None
    return getattr(engine, name, None)


def _engine_states(compute: EnginePositions, jd_ut: float) -> dict[str, BodyState]:
    """Read the engine's ``(body, longitude, sign, degree, speed)`` rows into states."""
    return {row[0]: BodyState(float(row[1]), float(row[4])) for row in compute(jd_ut)}


ENGINE_CHECK_JD = 2461041.5
"""2026-01-01 00:00 UT: the moment at which the engine must reproduce the Python model."""


@cache
def engine_positions() -> EnginePositions | None:
    """Return the engine's approximate model, used only when it reproduces this module exactly.

    An engine compiled from older sources would otherwise serve different positions without any
    sign. One comparison per process at :data:`ENGINE_CHECK_JD` catches that; a mismatch is
    logged and the pure-Python model serves instead. Tests reset the cache with
    ``engine_positions.cache_clear()``.
    """
    compute: EnginePositions | None = engine_function("py_all_positions")
    if compute is None:
        return None
    if _engine_states(compute, ENGINE_CHECK_JD) != approximate_states(ENGINE_CHECK_JD):
        logger.error("fluctara_engine positions differ from the Python model; rebuild the engine")
        return None
    return compute


class SpkEphemeris:
    """A JPL SPK file observed through Skyfield."""

    def __init__(self, path: Path) -> None:
        """Open ``path``; an unusable file raises ``OSError``, ``ValueError`` or ``KeyError``."""
        api = importlib.import_module("skyfield.api")
        self.path = path
        self._timescale: Any = api.load.timescale(builtin=True)
        self._kernel: Any = api.load_file(str(path))
        # The kernel keeps the file open for as long as it is read. Close it when this
        # object goes, including when the process-wide cache that holds it is cleared.
        self._closer = weakref.finalize(self, self._kernel.close)
        self._earth: Any = self._kernel["earth"]
        self._targets: dict[str, Any] = {
            body: self._kernel[
                target if target in self._kernel else _SPK_BARYCENTRES.get(body, target)
            ]
            for body, target in _SPK_TARGETS.items()
        }

    def close(self) -> None:
        """Close the ephemeris file. The object cannot serve positions afterwards."""
        self._closer()

    def longitudes(self, jds_ut: Sequence[float]) -> dict[str, list[float]]:
        """Apparent longitudes of date per body for each UTC Julian day.

        The Julian days are passed to Skyfield as UT1; UTC and UT1 differ by under 0.9 s, which
        moves the Moon by under 0.5″. Raises ``skyfield.errors.EphemerisRangeError`` when a
        moment lies outside the file's coverage.
        """
        times = self._timescale.ut1_jd(list(jds_ut))
        observer = self._earth.at(times)
        columns: dict[str, list[float]] = {}
        for body, target in self._targets.items():
            _, longitude, _ = observer.observe(target).apparent().ecliptic_latlon(epoch="date")
            columns[body] = [float(value) % 360.0 for value in longitude.degrees]
        return columns

    def states(self, jds_ut: Sequence[float]) -> list[dict[str, BodyState]]:
        """States at each UTC Julian day: SPK bodies from the file, the rest approximate."""
        samples = [
            sample
            for jd_ut in jds_ut
            for sample in (jd_ut - SPEED_STEP_DAYS, jd_ut, jd_ut + SPEED_STEP_DAYS)
        ]
        columns = self.longitudes(samples)
        extra = tuple(body for body in BODIES if body not in _SPK_TARGETS)
        results: list[dict[str, BodyState]] = []
        for index, jd_ut in enumerate(jds_ut):
            base = 3 * index
            approximate = approximate_states(jd_ut, extra)
            results.append(
                {
                    body: (
                        BodyState(
                            columns[body][base + 1],
                            _rate(columns[body][base], columns[body][base + 2]),
                        )
                        if body in columns
                        else approximate[body]
                    )
                    for body in BODIES
                }
            )
        return results

    def observation(self, body: str, jd_ut: float) -> Observation:
        """Apparent place of an SPK body (see :data:`SPK_BODIES`) at a UTC Julian day.

        Raises ``KeyError`` for a body the file does not serve and
        ``skyfield.errors.EphemerisRangeError`` outside the file's coverage.
        """
        target = self._targets[body]
        times = self._timescale.ut1_jd([jd_ut - SPEED_STEP_DAYS, jd_ut, jd_ut + SPEED_STEP_DAYS])
        apparent = self._earth.at(times).observe(target).apparent()
        latitude, longitude, distance = apparent.ecliptic_latlon(epoch="date")
        right_ascension, declination, _ = apparent.radec(epoch="date")
        longitudes = [float(value) % 360.0 for value in longitude.degrees]
        return Observation(
            longitude=longitudes[1],
            latitude=float(latitude.degrees[1]),
            distance_au=float(distance.au[1]),
            ra_hours=float(right_ascension.hours[1]),
            dec_deg=float(declination.degrees[1]),
            speed=_rate(longitudes[0], longitudes[2]),
        )


def configured_spk_path() -> Path:
    """Where the SPK file is expected, from the environment."""
    explicit = os.getenv(EPHEMERIS_PATH_ENV)
    if explicit:
        return Path(explicit).expanduser()
    cache_root = os.getenv(EPHEMERIS_CACHE_ENV) or DEFAULT_EPHEMERIS_CACHE
    return Path(cache_root).expanduser() / DEFAULT_EPHEMERIS_FILE


def _download_spk(path: Path) -> None:
    """Fetch ``de421.bsp`` into ``path``'s directory through Skyfield's loader (opt-in only)."""
    api = importlib.import_module("skyfield.api")
    path.parent.mkdir(parents=True, exist_ok=True)
    loader = api.Loader(str(path.parent))
    loader.download(DEFAULT_EPHEMERIS_FILE, filename=path.name)


def _check_digest(path: Path) -> None:
    """Refuse a file whose SHA-256 is not the one that the operator configured."""
    expected = os.getenv(EPHEMERIS_SHA256_ENV)
    if not expected:
        return
    with path.open("rb") as stream:
        actual = hashlib.file_digest(stream, "sha256").hexdigest()
    if actual != expected.strip().lower():
        raise ValueError(f"its SHA-256 is {actual}, not the one in {EPHEMERIS_SHA256_ENV}")


@cache
def spk_ephemeris() -> SpkEphemeris | None:
    """Return the configured SPK ephemeris, opened once per process; ``None`` when unavailable.

    A deployment without the ephemeris is normal and silent. A file that is named and missing,
    that cannot be used or has another digest than configured, and a failed opt-in download are
    logged once, because approximate positions are then served by mistake; see
    :func:`spk_file_state`. Tests reset the cache with ``spk_ephemeris.cache_clear()``.
    """
    path = configured_spk_path()
    try:
        if not path.is_file():
            if os.getenv(EPHEMERIS_DOWNLOAD_ENV) == "1":
                _download_spk(path)
            elif not os.getenv(EPHEMERIS_PATH_ENV):
                return None
        _check_digest(path)
        return SpkEphemeris(path)
    except (OSError, ValueError, KeyError) as exc:
        logger.error("JPL ephemeris at %s unusable, serving approximate positions: %s", path, exc)
        return None


class SpkFileState(StrEnum):
    """What became of the JPL file in this process."""

    IN_USE = "in_use"
    ABSENT = "absent"
    UNUSABLE = "unusable"


def spk_file_state() -> SpkFileState:
    """Tell a server without a JPL file from one whose file is named or present and not usable."""
    if spk_ephemeris() is not None:
        return SpkFileState.IN_USE
    if os.getenv(EPHEMERIS_PATH_ENV) or configured_spk_path().is_file():
        return SpkFileState.UNUSABLE
    return SpkFileState.ABSENT


def range_error() -> type[Exception]:
    """Skyfield's out-of-coverage exception class."""
    errors = importlib.import_module("skyfield.errors")
    error: type[Exception] = errors.EphemerisRangeError
    return error


OSCULATING_SPAN_TDB: tuple[float, float] = (
    PLUTO_OSCULATING_ELEMENTS[0].epoch_tdb,
    PLUTO_OSCULATING_ELEMENTS[-1].epoch_tdb,
)
"""TDB Julian days of the first and last Pluto and Chiron epochs (1800-01-01, 2200-01-01)."""

APPROXIMATE_SPAN_UT: tuple[float, float] = (float("-inf"), 2816787.5)
"""Published span of the JPL approximate elements, reaching AD 3000-01-01 (3000 BC lies before
the first datetime Python can express)."""

_OSCULATING_BODIES = ("pluto", "chiron")


def extrapolated_bodies(source: EphemerisSource, jds_ut: Sequence[float]) -> tuple[str, ...]:
    """Bodies whose model is used outside its validated span at any of ``jds_ut``.

    Pluto and Chiron from osculating elements are validated for 1800–2200; with a JPL file only
    Chiron still comes from them. Every body of the approximate model is past its span after
    AD 3000. A JPL file never serves a moment outside its own coverage, so it adds nothing.
    """
    if not jds_ut:
        return ()
    earliest, latest = min(jds_ut), max(jds_ut)
    if source is EphemerisSource.APPROXIMATE and latest > APPROXIMATE_SPAN_UT[1]:
        return BODIES
    if earliest >= OSCULATING_SPAN_TDB[0] and latest <= OSCULATING_SPAN_TDB[1]:
        return ()
    if source is EphemerisSource.JPL_SPK:
        return ("chiron",)
    return _OSCULATING_BODIES


def body_states(moments: Sequence[datetime]) -> EphemerisSeries:
    """States of every chart body at each moment, from the best available source.

    The JPL file answers the whole series when it covers every moment; otherwise the whole
    series falls to the approximate model, so one series never mixes sources.
    """
    jds_ut = [julian_day_ut(moment) for moment in moments]
    ephemeris = spk_ephemeris() if jds_ut else None
    if ephemeris is not None:
        try:
            states = ephemeris.states(jds_ut)
        except range_error():
            pass
        else:
            return EphemerisSeries(
                EphemerisSource.JPL_SPK,
                ephemeris.path.name,
                tuple(states),
                extrapolated_bodies(EphemerisSource.JPL_SPK, jds_ut),
            )
    compute = engine_positions()
    approximate = tuple(
        _engine_states(compute, jd_ut) if compute is not None else approximate_states(jd_ut)
        for jd_ut in jds_ut
    )
    return EphemerisSeries(
        EphemerisSource.APPROXIMATE,
        "",
        approximate,
        extrapolated_bodies(EphemerisSource.APPROXIMATE, jds_ut),
    )
