# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cgp
"""CGP — Cosmic Geometry Protocol: scoring, temporal evolution, transit interpretation.

Rust path: angular diff → py_cgp_angular_separation,
ecliptic longitude → py_cgp_ecliptic_longitude,
planetary frequency → py_planetary_frequency_hz."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime

try:
    from fluctara_engine import (
        py_cgp_angular_separation as _rust_angular_sep,
    )
    from fluctara_engine import (
        py_cgp_ecliptic_longitude as _rust_ecl_lon,
    )
    from fluctara_engine import (
        py_planetary_frequency_hz as _rust_freq_hz,
    )

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False

from fluctara.cosmic.astrology import all_positions


@dataclass
class CGPScore:
    total: float
    harmony: float
    tension: float
    dominant_planet: str
    dominant_element: str
    timestamp: str = ""


@dataclass
class TransitInterpretation:
    transit_type: str
    planets: list[str]
    angle: float
    influence: str
    recommended_protocol: str
    intensity_modifier: float = 1.0


# Planet → element mapping
_PLANET_ELEMENT: dict[str, str] = {
    "sun": "fire",
    "moon": "water",
    "mercury": "air",
    "venus": "earth",
    "mars": "fire",
    "jupiter": "fire",
    "saturn": "earth",
}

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
    """Single planet ecliptic longitude via Rust CGP path."""
    if _HAS_RUST:
        result = _rust_ecl_lon(planet, jd)
        return float(result) if result is not None else None
    return None


def planetary_frequency_hz(period_days: float) -> float:
    """Orbital period → brainwave-range frequency (Hz). Rust path: py_planetary_frequency_hz."""
    if _HAS_RUST:
        return float(_rust_freq_hz(period_days))
    return 1.0 / (period_days * 86400) if period_days > 0 else 0.0


def calculate_cgp(dt: datetime | None = None) -> CGPScore:
    dt = dt or datetime.now(UTC)
    positions = all_positions(dt)

    harmony = 0.0
    tension = 0.0
    planet_scores: dict[str, float] = {}

    planet_lons: dict[str, float] = {}
    for planet, pos in positions.items():
        name = planet.value if hasattr(planet, "value") else str(planet)
        planet_lons[name] = pos.longitude

    for name_a, lon_a in planet_lons.items():
        for name_b, lon_b in planet_lons.items():
            if name_a >= name_b:
                continue
            if _HAS_RUST:
                diff = _rust_angular_sep(lon_a, lon_b)
            else:
                diff = abs(lon_a - lon_b) % 360
                if diff > 180:
                    diff = 360 - diff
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
    element = _PLANET_ELEMENT.get(dominant, "fire")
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
    from datetime import timedelta

    scores = []
    for h in range(0, hours, step_hours):
        dt = start + timedelta(hours=h)
        scores.append(calculate_cgp(dt))
    return scores


def interpret_transits(dt: datetime | None = None) -> list[TransitInterpretation]:
    dt = dt or datetime.now(UTC)
    positions = all_positions(dt)

    planet_lons: dict[str, float] = {}
    for planet, pos in positions.items():
        name = planet.value if hasattr(planet, "value") else str(planet)
        planet_lons[name] = pos.longitude

    transits = []
    seen = set()
    for name_a, lon_a in planet_lons.items():
        for name_b, lon_b in planet_lons.items():
            if name_a >= name_b:
                continue
            key = (name_a, name_b)
            if key in seen:
                continue
            if _HAS_RUST:
                diff = _rust_angular_sep(lon_a, lon_b)
            else:
                diff = abs(lon_a - lon_b) % 360
                if diff > 180:
                    diff = 360 - diff
            for asp_name, angle, orb, weight in _ASPECTS:
                if abs(diff - angle) <= orb:
                    seen.add(key)
                    influence = "harmonious" if weight > 0 else "challenging"
                    protocol = _TRANSIT_PROTOCOLS.get(asp_name, "instant_calm")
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
