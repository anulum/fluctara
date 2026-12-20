# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Geometry
"""Cosmic geometry — coordinate transforms, the lean body list, alignments, frequency mappings.

Coordinate transforms follow standard spherical astronomy (Meeus, ch. 13; galactic frame after
Reid & Brunthaler 2004). The lean body list used by ``/api/v1/cosmic/bodies`` and the alignment
routes takes its coordinates, magnitudes and distances from :mod:`fluctara.cosmic.catalogue`, so
there is one checked set of positions; only the predecessor application's experimental
frequency assignments are kept here. They are audio-design values, not emissions.

Rust path (resolved at call time): equatorial_to_ecliptic → ``py_equatorial_to_ecliptic``,
equatorial_to_galactic → ``py_equatorial_to_galactic``. Both paths evaluate the same galactic
expressions; the ecliptic paths differ only in the obliquity constant (23.4393° in the engine,
23.439291° here), below 0.1″.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

from fluctara.cosmic.ephemeris import engine_function

OBLIQUITY = 23.439291  # J2000.0 mean obliquity, degrees — IAU 2006


class CosmicScale(StrEnum):
    """Scale of a cosmic body, from a single star to cosmic structure."""

    STELLAR = "stellar"
    CLUSTER = "cluster"
    GALACTIC = "galactic"
    LOCAL_GROUP = "local_group"
    SUPERCLUSTER = "supercluster"
    COSMIC = "cosmic"


@dataclass
class EquatorialCoord:
    """J2000 right ascension in hours and declination in degrees."""

    ra_hours: float
    dec_degrees: float

    @property
    def ra_degrees(self) -> float:
        """Right ascension in degrees."""
        return self.ra_hours * 15.0


@dataclass
class EclipticCoord:
    """Ecliptic longitude and latitude in degrees, with the tropical sign of the longitude."""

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
        """Tropical sign of the longitude."""
        # Floor-divide a normalised longitude: int() truncates towards zero, so
        # a negative (unwrapped) longitude would otherwise pick the wrong sign.
        return self.SIGNS[int((self.longitude % 360) // 30) % 12]

    @property
    def degree_in_sign(self) -> float:
        """Degrees past the start of the sign."""
        return self.longitude % 30


@dataclass
class CosmicBody:
    """A body of the lean list: position, experimental frequency, magnitude and distance."""

    name: str
    scale: CosmicScale
    equatorial: EquatorialCoord
    frequency_hz: float | None = None
    magnitude: float | None = None
    distance_ly: float | None = None


def equatorial_to_ecliptic(eq: EquatorialCoord) -> EclipticCoord:
    """J2000 ecliptic coordinates of ``eq`` (Meeus ch. 13). Rust path: py_equatorial_to_ecliptic."""
    rust: Callable[[float, float], tuple[float, float]] | None = engine_function(
        "py_equatorial_to_ecliptic"
    )
    if rust is not None:
        lon, lat = rust(eq.ra_degrees, eq.dec_degrees)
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
GALACTIC_LONGITUDE_OF_NCP = 122.932  # galactic longitude of the north celestial pole


def equatorial_to_galactic(eq: EquatorialCoord) -> tuple[float, float]:
    """Galactic longitude in [0°, 360°) and latitude of ``eq`` (Reid & Brunthaler 2004).

    ``l = l_NCP − atan2(cos δ sin(α − α_G), sin δ cos δ_G − cos δ sin δ_G cos(α − α_G))``. Until
    2026-09-14 the longitude left out ``l_NCP`` and its sign — Sagittarius A* came out at 57°
    instead of 359.94° — and the engine returned it unwrapped. Rust path:
    ``py_equatorial_to_galactic``, which evaluates the same expressions.
    """
    rust: Callable[[float, float], tuple[float, float]] | None = engine_function(
        "py_equatorial_to_galactic"
    )
    if rust is not None:
        l_deg, b_deg = rust(eq.ra_degrees, eq.dec_degrees)
        return float(l_deg), float(b_deg)
    ra = math.radians(eq.ra_degrees)
    dec = math.radians(eq.dec_degrees)
    ra0 = math.radians(GALACTIC_NORTH_RA)
    dec0 = math.radians(GALACTIC_NORTH_DEC)
    # Keep the sine of the latitude inside asin's domain against rounding near the poles.
    sine_b = math.sin(dec) * math.sin(dec0) + math.cos(dec) * math.cos(dec0) * math.cos(ra - ra0)
    b = math.asin(max(-1.0, min(1.0, sine_b)))
    x = math.cos(dec) * math.sin(ra - ra0)
    y = math.sin(dec) * math.cos(dec0) - math.cos(dec) * math.sin(dec0) * math.cos(ra - ra0)
    lon = (GALACTIC_LONGITUDE_OF_NCP - math.degrees(math.atan2(x, y))) % 360.0
    return lon, math.degrees(b)


# Lean body list: display name, scale and the predecessor's experimental frequency (Hz). Positions,
# magnitudes and distances come from the catalogue entry of the same key.
LEAN_BODIES: dict[str, tuple[str, CosmicScale, float]] = {
    "sirius": ("Sirius", CosmicScale.STELLAR, 8.6),
    "polaris": ("Polaris", CosmicScale.STELLAR, 7.83),
    "aldebaran": ("Aldebaran", CosmicScale.STELLAR, 10.0),
    "regulus": ("Regulus", CosmicScale.STELLAR, 12.0),
    "antares": ("Antares", CosmicScale.STELLAR, 6.0),
    "fomalhaut": ("Fomalhaut", CosmicScale.STELLAR, 14.0),
    "vega": ("Vega", CosmicScale.STELLAR, 40.0),
    "altair": ("Altair", CosmicScale.STELLAR, 15.0),
    "spica": ("Spica", CosmicScale.STELLAR, 11.0),
    "arcturus": ("Arcturus", CosmicScale.STELLAR, 9.0),
    "betelgeuse": ("Betelgeuse", CosmicScale.STELLAR, 4.0),
    "rigel": ("Rigel", CosmicScale.STELLAR, 20.0),
    "capella": ("Capella", CosmicScale.STELLAR, 13.0),
    "procyon": ("Procyon", CosmicScale.STELLAR, 11.5),
    "pleiades": ("Pleiades", CosmicScale.CLUSTER, 7.83),
    "galactic_center": ("Galactic Center", CosmicScale.GALACTIC, 3.0),
}

# Rotation harmonics listed for each pulsar, and Geminga's timing (ATNF Pulsar Catalogue v2.6.1,
# queried 2026-09-14); the Crab and Vela timings come from the catalogue.
_PULSAR_HARMONIC_COUNTS: dict[str, int] = {"crab": 2, "vela": 3, "geminga": 3}
_GEMINGA_PERIOD_MS = 237.0994


def lean_bodies() -> dict[str, CosmicBody]:
    """Return the lean body list with catalogue positions, magnitudes and distances."""
    # The catalogue imports this module for its coordinate types, so it is read at call time.
    from fluctara.cosmic.catalogue import ALL_BODIES

    return {
        key: CosmicBody(
            name,
            scale,
            ALL_BODIES[key].equatorial,
            frequency,
            ALL_BODIES[key].magnitude,
            ALL_BODIES[key].distance_ly,
        )
        for key, (name, scale, frequency) in LEAN_BODIES.items()
    }


def pulsar_rotations() -> dict[str, dict[str, Any]]:
    """Period, rotation frequency and first harmonics of the Crab, Vela and Geminga pulsars."""
    from fluctara.cosmic.catalogue import PULSAR_TIMINGS

    periods = {
        "crab": PULSAR_TIMINGS["crab_pulsar"].period_ms,
        "vela": PULSAR_TIMINGS["vela_pulsar"].period_ms,
        "geminga": _GEMINGA_PERIOD_MS,
    }
    rotations: dict[str, dict[str, Any]] = {}
    for key, period in periods.items():
        frequency = 1000.0 / period
        harmonics = [round(frequency * k, 2) for k in range(1, _PULSAR_HARMONIC_COUNTS[key] + 1)]
        rotations[key] = {
            "period_ms": period,
            "freq_hz": round(frequency, 3),
            "harmonics": harmonics,
        }
    return rotations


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
    """Lean body list queries: lookup, alignments, frequency mappings and pulsar frequencies."""

    def __init__(self) -> None:
        """Load the lean body list and pulsar rotations."""
        self._bodies = lean_bodies()
        self._pulsars = pulsar_rotations()

    def get_body(self, name: str) -> CosmicBody | None:
        """One body by key, or ``None``."""
        return self._bodies.get(name)

    def get_all_bodies(self) -> dict[str, CosmicBody]:
        """Return a copy of the lean body list."""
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
        """Experimental frequency assignment of every body that has one."""
        return {n: b.frequency_hz for n, b in self._bodies.items() if b.frequency_hz is not None}

    def get_pulsar_brainwave_frequencies(self) -> list[float]:
        """Pulsar harmonics and subharmonics in 0.5–100 Hz brainwave range."""
        freqs = set()
        for p in self._pulsars.values():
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
        """Return the Sun's approximate place in the galaxy (summary values)."""
        return {
            "distance_from_center_ly": 26000,
            "arm": "Orion-Cygnus",
            "height_above_plane_ly": 65,
            "supercluster": "Laniakea",
        }
