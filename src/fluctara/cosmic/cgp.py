# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cgp
"""CGP — Cosmic Geometry Protocol: scoring, temporal evolution, transit interpretation.

Speculative: the score and the protocol each aspect is mapped to are a design carried over from
the predecessor application, not evidence of any effect. Positions come from
:mod:`fluctara.cosmic.ephemeris`.

Rust path: angular separation → ``py_cgp_angular_separation``; planetary frequency →
``py_planetary_frequency_hz`` (the Python fallback is an exact port). The engine also exports
``py_cgp_ecliptic_longitude``, a circular heliocentric mean-longitude model; nothing calls it,
and :func:`ecliptic_longitude` no longer uses it because a heliocentric mean longitude is not the
position a chart shows (see the 2026-09-14 ephemeris correction).
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from fluctara.cosmic.astrology import RULERSHIPS, SIGN_LIST, Planet, all_positions
from fluctara.cosmic.ephemeris import BODIES, body_states, engine_function

AUDIBLE_FLOOR_HZ = 100.0
AUDIBLE_CEILING_HZ = 1000.0
_J2000_JD = 2451545.0
_J2000 = datetime(2000, 1, 1, 12, tzinfo=UTC)
_ELEMENTS = ("fire", "earth", "air", "water")


@dataclass
class CGPScore:
    """Harmony and tension summed over the aspects of a moment, and the body most involved.

    ``dominant_element`` is the element of the dominant body's modern domicile; the lunar node
    and Chiron rule no sign and report ``unassigned``.
    """

    total: float
    harmony: float
    tension: float
    dominant_planet: str
    dominant_element: str
    timestamp: str = ""


@dataclass
class TransitInterpretation:
    """One aspect of the moment and the protocol the CGP design maps it to."""

    transit_type: str
    planets: list[str]
    angle: float
    influence: str
    recommended_protocol: str
    intensity_modifier: float = 1.0


def _domicile_element(planet: Planet) -> str:
    """Element of the first sign ``planet`` rules in the modern scheme, or ``unassigned``."""
    for sign in SIGN_LIST:
        if RULERSHIPS[sign] is planet:
            return _ELEMENTS[SIGN_LIST.index(sign) % 4]
    return "unassigned"


# Body → element: the element of its first modern domicile. The predecessor's table covered the
# Sun to Saturn with the same values and sent Uranus, Neptune, Pluto, the node and Chiron to "fire".
_PLANET_ELEMENT: dict[str, str] = {planet.value: _domicile_element(planet) for planet in Planet}

# Aspect angles and their nature (harmony vs tension)
_ASPECTS: list[tuple[str, float, float, float]] = [
    ("conjunction", 0.0, 8.0, 1.0),
    ("sextile", 60.0, 6.0, 0.6),
    ("square", 90.0, 8.0, -0.8),
    ("trine", 120.0, 8.0, 0.9),
    ("opposition", 180.0, 8.0, -0.6),
]

# Transit → protocol recommendations
_TRANSIT_PROTOCOLS: dict[str, str] = {
    "conjunction": "deep_focus",
    "sextile": "creative_flow",
    "square": "instant_calm",
    "trine": "zen_meditation",
    "opposition": "instant_calm",
}


def ecliptic_longitude(planet: str, jd: float) -> float | None:
    """Apparent geocentric ecliptic longitude of date of ``planet`` at UTC Julian day ``jd``.

    Uses the same ephemeris as every chart, so the value is the one a chart shows. Returns
    ``None`` for a name that is not a chart body. Until 2026-09-14 this returned ``None`` without
    the engine and, with it, a circular heliocentric mean longitude.
    """
    if planet not in BODIES:
        return None
    moment = _J2000 + timedelta(days=jd - _J2000_JD)
    return body_states([moment]).states[0][planet].longitude


def planetary_frequency_hz(period_days: float) -> float:
    """An orbital period raised by whole octaves into the audible band [100 Hz, 1000 Hz].

    ``1 / period`` is doubled or halved until it lies in the band, so a sidereal year of
    365.256 days gives 136.10 Hz, the "cosmic octave" convention of Hans Cousto. This is a
    musical transposition, not a frequency anything emits.

    Parameters
    ----------
    period_days:
        Orbital period in days whose seconds and reciprocal are positive and finite.
        Subnormal seconds are accepted when their reciprocal is representable.

    Returns
    -------
    float
        Octave-transposed reciprocal in hertz, between 100 and 1000 inclusive.

    Raises
    ------
    ValueError
        If seconds are nonpositive/nonfinite or their reciprocal overflows, before
        selecting either the compiled or reference calculation.

    Notes
    -----
    Until 2026-09-14 the fallback returned the untransposed reciprocal in hertz,
    so the two paths disagreed by a factor of 2^32. Both paths preserve the same
    floating-point octave operations for accepted periods.
    """
    period_seconds = period_days * 86400.0
    if not (math.isfinite(period_seconds) and period_seconds > 0.0):
        raise ValueError("period_days must be a positive finite number")
    freq = 1.0 / period_seconds
    if not math.isfinite(freq):
        raise ValueError("period_days must have a finite frequency reciprocal")
    rust_frequency: Callable[[float], float] | None = engine_function("py_planetary_frequency_hz")
    if rust_frequency is not None:
        return float(rust_frequency(period_days))
    while freq < AUDIBLE_FLOOR_HZ:
        freq *= 2.0
    while freq > AUDIBLE_CEILING_HZ:
        freq /= 2.0
    return freq


def angular_separation(first: float, second: float) -> float:
    """Smaller angle between two longitudes, 0–180° (the Python form of the engine's rule)."""
    diff = abs(first - second) % 360
    return 360 - diff if diff > 180 else diff


def _separation() -> Callable[[float, float], float]:
    """Engine ``py_cgp_angular_separation`` when installed, else :func:`angular_separation`."""
    rust: Callable[[float, float], float] | None = engine_function("py_cgp_angular_separation")
    return rust if rust is not None else angular_separation


def _longitudes(dt: datetime) -> dict[str, float]:
    """Longitude of every chart body at ``dt``, keyed by body name."""
    return {planet.value: position.longitude for planet, position in all_positions(dt).items()}


def calculate_cgp(dt: datetime | None = None) -> CGPScore:
    """CGP score for ``dt`` (default now): weighted aspects summed into harmony and tension."""
    dt = dt or datetime.now(UTC)
    harmony = 0.0
    tension = 0.0
    planet_scores: dict[str, float] = {}
    planet_lons = _longitudes(dt)
    separation = _separation()

    for name_a, lon_a in planet_lons.items():
        for name_b, lon_b in planet_lons.items():
            if name_a >= name_b:
                continue
            diff = separation(lon_a, lon_b)
            for _aspect_name, angle, orb, weight in _ASPECTS:
                if abs(diff - angle) <= orb:
                    strength = 1.0 - abs(diff - angle) / orb
                    score = strength * weight
                    if score > 0:
                        harmony += score
                    else:
                        tension += abs(score)
                    planet_scores[name_a] = planet_scores.get(name_a, 0) + abs(score)
                    planet_scores[name_b] = planet_scores.get(name_b, 0) + abs(score)

    dominant = max(planet_scores, key=lambda k: planet_scores[k]) if planet_scores else "sun"
    element = _PLANET_ELEMENT[dominant]
    total = round(harmony - tension * 0.5, 2)

    return CGPScore(
        total=total,
        harmony=round(harmony, 2),
        tension=round(tension, 2),
        dominant_planet=dominant,
        dominant_element=element,
        timestamp=dt.isoformat(),
    )


def calculate_temporal_cgp(start: datetime, hours: int = 24, step_hours: int = 1) -> list[CGPScore]:
    """CGP scores from ``start`` every ``step_hours`` for ``hours`` hours."""
    scores = []
    for h in range(0, hours, step_hours):
        dt = start + timedelta(hours=h)
        scores.append(calculate_cgp(dt))
    return scores


def interpret_transits(dt: datetime | None = None) -> list[TransitInterpretation]:
    """The aspects of ``dt`` (default now), each with the protocol the CGP design maps it to."""
    dt = dt or datetime.now(UTC)
    planet_lons = _longitudes(dt)
    separation = _separation()

    transits = []
    for name_a, lon_a in planet_lons.items():
        for name_b, lon_b in planet_lons.items():
            if name_a >= name_b:
                continue
            diff = separation(lon_a, lon_b)
            for asp_name, angle, orb, weight in _ASPECTS:
                if abs(diff - angle) <= orb:
                    influence = "harmonious" if weight > 0 else "challenging"
                    protocol = _TRANSIT_PROTOCOLS[asp_name]
                    intensity = 1.0 + (0.2 if weight > 0 else -0.1)
                    transits.append(
                        TransitInterpretation(
                            transit_type=asp_name,
                            planets=[name_a, name_b],
                            angle=round(diff, 1),
                            influence=influence,
                            recommended_protocol=protocol,
                            intensity_modifier=round(intensity, 2),
                        )
                    )
                    break
    return transits
