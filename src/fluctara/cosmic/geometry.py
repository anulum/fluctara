# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Geometry
"""Cosmic geometry — coordinate transforms, body catalog, alignments, frequency mappings.

Coordinate transforms follow standard spherical astronomy (Meeus, Ch. 13).
Frequency mappings assign brainwave-range Hz to celestial objects for CCW audio.

Rust path: equatorial_to_ecliptic → py_equatorial_to_ecliptic,
equatorial_to_galactic → py_equatorial_to_galactic."""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

try:
    from fluctara_engine import (
        py_equatorial_to_ecliptic as _rust_eq_to_ecl,
    )
    from fluctara_engine import (
        py_equatorial_to_galactic as _rust_eq_to_gal,
    )

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False

OBLIQUITY = 23.439291  # J2000.0 mean obliquity, degrees — IAU 2006


class CosmicScale(StrEnum):
    STELLAR = "stellar"
    CLUSTER = "cluster"
    GALACTIC = "galactic"
    LOCAL_GROUP = "local_group"
    SUPERCLUSTER = "supercluster"
    COSMIC = "cosmic"


@dataclass
class EquatorialCoord:
    ra_hours: float
    dec_degrees: float

    @property
    def ra_degrees(self) -> float:
        return self.ra_hours * 15.0


@dataclass
class EclipticCoord:
    longitude: float
    latitude: float

    SIGNS = [
        "Aries",
        "Taurus",
        "Gemini",
        "Cancer",
        "Leo",
        "Virgo",
        "Libra",
        "Scorpio",
        "Sagittarius",
        "Capricorn",
        "Aquarius",
        "Pisces",
    ]

    @property
    def zodiac_sign(self) -> str:
        # Floor-divide a normalised longitude: int() truncates towards zero, so
        # a negative (unwrapped) longitude would otherwise pick the wrong sign.
        return self.SIGNS[int((self.longitude % 360) // 30) % 12]

    @property
    def degree_in_sign(self) -> float:
        return self.longitude % 30


@dataclass
class CosmicBody:
    name: str
    scale: CosmicScale
    equatorial: EquatorialCoord
    frequency_hz: float | None = None
    magnitude: float | None = None
    distance_ly: float | None = None


def equatorial_to_ecliptic(eq: EquatorialCoord) -> EclipticCoord:
    """Rust path: py_equatorial_to_ecliptic (Meeus Ch. 13)."""
    if _HAS_RUST:
        lon, lat = _rust_eq_to_ecl(eq.ra_degrees, eq.dec_degrees)
        # The Rust kernel returns the longitude unwrapped; normalise to [0, 360)
        # to match the NumPy fallback so the stored value is canonical.
        return EclipticCoord(lon % 360.0, lat)
    ra = math.radians(eq.ra_degrees)
    dec = math.radians(eq.dec_degrees)
    obl = math.radians(OBLIQUITY)
    lon = math.atan2(
        math.sin(ra) * math.cos(obl) + math.tan(dec) * math.sin(obl),
        math.cos(ra),
    )
    lat = math.asin(math.sin(dec) * math.cos(obl) - math.cos(dec) * math.sin(obl) * math.sin(ra))
    return EclipticCoord(math.degrees(lon) % 360, math.degrees(lat))


GALACTIC_NORTH_RA = 192.859508  # degrees — Reid & Brunthaler 2004
GALACTIC_NORTH_DEC = 27.128336


def equatorial_to_galactic(eq: EquatorialCoord) -> tuple[float, float]:
    """Rust path: py_equatorial_to_galactic (Reid & Brunthaler 2004)."""
    if _HAS_RUST:
        l_deg, b_deg = _rust_eq_to_gal(eq.ra_degrees, eq.dec_degrees)
        return float(l_deg), float(b_deg)
    ra = math.radians(eq.ra_degrees)
    dec = math.radians(eq.dec_degrees)
    ra0 = math.radians(GALACTIC_NORTH_RA)
    dec0 = math.radians(GALACTIC_NORTH_DEC)
    b = math.asin(
        math.sin(dec) * math.sin(dec0) + math.cos(dec) * math.cos(dec0) * math.cos(ra - ra0)
    )
    l_num = math.sin(ra - ra0)
    l_den = math.cos(ra - ra0) * math.sin(dec0) - math.tan(dec) * math.cos(dec0)
    lon = math.atan2(l_num, l_den)
    return math.degrees(lon) % 360, math.degrees(b)


# Royal stars + navigation stars + key clusters, with CCW frequency mappings
CATALOG: dict[str, CosmicBody] = {
    "sirius": CosmicBody(
        "Sirius", CosmicScale.STELLAR, EquatorialCoord(6.752, -16.716), 8.6, -1.46, 8.6
    ),
    "polaris": CosmicBody(
        "Polaris", CosmicScale.STELLAR, EquatorialCoord(2.530, 89.264), 7.83, 1.98, 433
    ),
    "aldebaran": CosmicBody(
        "Aldebaran", CosmicScale.STELLAR, EquatorialCoord(4.599, 16.509), 10.0, 0.85, 65
    ),
    "regulus": CosmicBody(
        "Regulus", CosmicScale.STELLAR, EquatorialCoord(10.139, 11.967), 12.0, 1.40, 79
    ),
    "antares": CosmicBody(
        "Antares", CosmicScale.STELLAR, EquatorialCoord(16.490, -26.432), 6.0, 1.09, 554
    ),
    "fomalhaut": CosmicBody(
        "Fomalhaut", CosmicScale.STELLAR, EquatorialCoord(22.961, -29.622), 14.0, 1.16, 25
    ),
    "vega": CosmicBody(
        "Vega", CosmicScale.STELLAR, EquatorialCoord(18.616, 38.784), 40.0, 0.03, 25
    ),
    "altair": CosmicBody(
        "Altair", CosmicScale.STELLAR, EquatorialCoord(19.846, 8.868), 15.0, 0.76, 17
    ),
    "spica": CosmicBody(
        "Spica", CosmicScale.STELLAR, EquatorialCoord(13.420, -11.161), 11.0, 1.04, 262
    ),
    "arcturus": CosmicBody(
        "Arcturus", CosmicScale.STELLAR, EquatorialCoord(14.261, 19.182), 9.0, -0.05, 37
    ),
    "betelgeuse": CosmicBody(
        "Betelgeuse", CosmicScale.STELLAR, EquatorialCoord(5.919, 7.407), 4.0, 0.42, 700
    ),
    "rigel": CosmicBody(
        "Rigel", CosmicScale.STELLAR, EquatorialCoord(5.242, -8.202), 20.0, 0.13, 860
    ),
    "capella": CosmicBody(
        "Capella", CosmicScale.STELLAR, EquatorialCoord(5.278, 45.998), 13.0, 0.08, 43
    ),
    "procyon": CosmicBody(
        "Procyon", CosmicScale.STELLAR, EquatorialCoord(7.655, 5.225), 11.5, 0.34, 11
    ),
    "pleiades": CosmicBody(
        "Pleiades", CosmicScale.CLUSTER, EquatorialCoord(3.791, 24.105), 7.83, 1.6, 444
    ),
    "galactic_center": CosmicBody(
        "Galactic Center", CosmicScale.GALACTIC, EquatorialCoord(17.761, -29.008), 3.0, None, 26000
    ),
}

# Pulsars with rotation frequencies — Crab: Lyne & Graham-Smith 2012
PULSARS: dict[str, dict[str, Any]] = {
    "crab": {"period_ms": 33.5, "freq_hz": 29.85, "harmonics": [29.85, 59.7]},
    "vela": {"period_ms": 89.33, "freq_hz": 11.20, "harmonics": [11.2, 22.4, 33.6]},
    "geminga": {"period_ms": 237.1, "freq_hz": 4.22, "harmonics": [4.22, 8.44, 12.66]},
}

ASPECT_ANGLES = {
    "conjunction": 0.0,
    "sextile": 60.0,
    "square": 90.0,
    "trine": 120.0,
    "quincunx": 150.0,
    "opposition": 180.0,
}
ASPECT_ORBS = {
    "conjunction": 10.0,
    "sextile": 6.0,
    "square": 8.0,
    "trine": 8.0,
    "quincunx": 3.0,
    "opposition": 10.0,
}


class CosmicGeometry:
    def __init__(self) -> None:
        self._bodies = dict(CATALOG)

    def get_body(self, name: str) -> CosmicBody | None:
        return self._bodies.get(name)

    def get_all_bodies(self) -> dict[str, CosmicBody]:
        return dict(self._bodies)

    def get_alignments(self, ecliptic_longitude: float, orb: float = 2.0) -> list[dict[str, Any]]:
        """Conjunctions of catalog bodies at given ecliptic longitude."""
        results = []
        for name, body in self._bodies.items():
            ecl = equatorial_to_ecliptic(body.equatorial)
            diff = abs(ecliptic_longitude - ecl.longitude)
            if diff > 180:
                diff = 360 - diff
            if diff <= orb:
                results.append(
                    {
                        "body": name,
                        "aspect": "conjunction",
                        "angle": round(diff, 2),
                        "significance": round(1.0 - diff / orb, 3),
                    }
                )
        return results

    def get_aspect_alignments(
        self, ecliptic_longitude: float, orb_factor: float = 1.0
    ) -> list[dict[str, Any]]:
        """All aspects (conjunction through opposition) at given longitude."""
        results = []
        for name, body in self._bodies.items():
            ecl = equatorial_to_ecliptic(body.equatorial)
            diff = abs(ecliptic_longitude - ecl.longitude)
            if diff > 180:
                diff = 360 - diff
            for aspect, angle in ASPECT_ANGLES.items():
                aspect_orb = ASPECT_ORBS[aspect] * orb_factor
                error = abs(diff - angle)
                if error <= aspect_orb:
                    results.append(
                        {
                            "body": name,
                            "aspect": aspect,
                            "angle": round(diff, 2),
                            "orb": round(error, 2),
                            "significance": round(1.0 - error / aspect_orb, 3),
                        }
                    )
        return results

    def get_frequency_mappings(self) -> dict[str, float]:
        return {n: b.frequency_hz for n, b in self._bodies.items() if b.frequency_hz is not None}

    def get_pulsar_brainwave_frequencies(self) -> list[float]:
        """Pulsar harmonics and subharmonics in 0.5–100 Hz brainwave range."""
        freqs = set()
        for p in PULSARS.values():
            for h in p["harmonics"]:
                if 0.5 <= h <= 100:
                    freqs.add(h)
            f, n = p["freq_hz"], 1
            while f / n >= 0.5 and n <= 20:
                sub = round(f / n, 2)
                if sub <= 100:
                    freqs.add(sub)
                n += 1
        return sorted(freqs)

    def galactic_position(self) -> dict[str, Any]:
        return {
            "distance_from_center_ly": 26000,
            "arm": "Orion-Cygnus",
            "height_above_plane_ly": 65,
            "supercluster": "Laniakea",
        }
