# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cosmic Catalogue Sources
"""The COSMIC catalogue and the /api/v3/cosmic shim against SIMBAD and the ATNF Pulsar Catalogue.

The reference values were queried on 2026-09-14 and are stored in
``tests/fixtures/cosmic/catalogue_sources_2026-09-14.json``. Coordinates must agree within the
catalogue's printed precision, magnitudes within 0.005, distances with the parallax distance where
the parallax is better than 5 %, and pulsar timing with ATNF.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

import pytest

from fluctara.api.v1 import cosmiccompat
from fluctara.cosmic.catalogue import ALL_BODIES, PULSAR_TIMINGS
from fluctara.cosmic.geometry import EquatorialCoord, equatorial_to_ecliptic

_SOURCES: dict[str, Any] = json.loads(
    (
        Path(__file__).resolve().parents[1]
        / "fixtures"
        / "cosmic"
        / "catalogue_sources_2026-09-14.json"
    ).read_text()
)
_SIGNS = (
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
)
_LIGHT_YEARS_PER_PARSEC = 3.26156
# Hipparcos parallaxes of these stars are too uncertain to set the distance (above 5 %), or the
# body is a cluster member placed at its cluster's Gaia distance.
_DISTANCE_EXCEPTIONS = {"alcyone", "atlas", "electra", "maia", "merope", "taygeta"}


def _separation_deg(ra1: float, dec1: float, ra2: float, dec2: float) -> float:
    a1, d1, a2, d2 = map(math.radians, (ra1, dec1, ra2, dec2))
    cosine = math.sin(d1) * math.sin(d2) + math.cos(d1) * math.cos(d2) * math.cos(a1 - a2)
    return math.degrees(math.acos(max(-1.0, min(1.0, cosine))))


@pytest.mark.parametrize("key", sorted(_SOURCES["catalogue"]))
def test_catalogue_matches_simbad(key: str) -> None:
    reference = _SOURCES["catalogue"][key]
    body = ALL_BODIES[key]
    ra_deg = body.equatorial.ra_hours * 15.0
    assert (
        _separation_deg(
            ra_deg, body.equatorial.dec_degrees, reference["ra_deg"], reference["dec_deg"]
        )
        < 0.02
    )
    if reference["v_mag"] is not None and body.magnitude is not None:
        assert body.magnitude == pytest.approx(reference["v_mag"], abs=0.005)
    parallax, error = reference["plx_mas"], reference["plx_err_mas"]
    if parallax and error and error / parallax < 0.05 and key not in _DISTANCE_EXCEPTIONS:
        assert body.distance_ly is not None
        expected = 1000.0 / parallax * _LIGHT_YEARS_PER_PARSEC
        assert body.distance_ly == pytest.approx(expected, rel=0.05)


def test_galactic_reference_points_follow_the_iau_frame() -> None:
    # IAU J2000 galactic north pole (RA 192.85948°, Dec +27.12825°); the south pole is its
    # antipode and the anticentre lies 180° from Sgr A* along the galactic plane.
    north = ALL_BODIES["galactic_north_pole"].equatorial
    south = ALL_BODIES["galactic_south_pole"].equatorial
    anticentre = ALL_BODIES["galactic_anticenter"].equatorial
    assert _separation_deg(north.ra_hours * 15, north.dec_degrees, 192.85948, 27.12825) < 0.02
    assert _separation_deg(south.ra_hours * 15, south.dec_degrees, 12.85948, -27.12825) < 0.02
    assert (
        _separation_deg(anticentre.ra_hours * 15, anticentre.dec_degrees, 86.40498, 28.93617) < 0.02
    )


@pytest.mark.parametrize("key", sorted(PULSAR_TIMINGS))
def test_pulsar_timing_matches_atnf(key: str) -> None:
    reference = _SOURCES["pulsar_timing"][key]
    timing = PULSAR_TIMINGS[key]
    assert timing.period_ms == pytest.approx(reference["p0_s"] * 1000.0, abs=0.001)
    assert timing.frequency_hz == pytest.approx(reference["f0_hz"], abs=0.001)
    if reference["p1"] is None:
        assert timing.period_derivative is None
        assert timing.age_years is None
    else:
        assert timing.period_derivative == pytest.approx(reference["p1"], rel=0.01)
        assert timing.age_years == pytest.approx(reference["age_yr"], rel=0.05)


def test_positioned_pulsar_bodies_use_the_timing_table() -> None:
    for key in ("crab_pulsar", "vela_pulsar"):
        body = ALL_BODIES[key]
        assert body.frequency_hz == PULSAR_TIMINGS[key].frequency_hz
        assert body.properties["period_ms"] == PULSAR_TIMINGS[key].period_ms


def test_zodiac_labels_are_the_computed_positions() -> None:
    labelled = [body for body in ALL_BODIES.values() if "zodiac_tradition" in body.properties]
    assert len(labelled) == 16
    for body in labelled:
        longitude = equatorial_to_ecliptic(body.equatorial).longitude
        expected = f"{int(longitude % 30)}° {_SIGNS[int(longitude // 30) % 12]}"
        assert body.properties["zodiac_tradition"] == expected, body.key


def test_compat_shim_takes_positions_and_distances_from_the_catalogue() -> None:
    shared = {
        **{
            key: key
            for key in ("galactic_center", "galactic_anticenter", "andromeda", "triangulum")
        },
        "north_galactic_pole": "galactic_north_pole",
        "south_galactic_pole": "galactic_south_pole",
        "lmc": "large_magellanic_cloud",
        "smc": "small_magellanic_cloud",
        "pleiades": "pleiades",
        "hyades": "hyades",
        "beehive": "beehive",
        "virgo": "virgo_cluster_center",
        "great_attractor": "great_attractor",
        "shapley": "shapley_supercluster",
        "laniakea": "laniakea_center",
        **{key: key for key in ("sirius", "vega", "polaris", "aldebaran", "regulus", "antares")},
        "fomalhaut": "fomalhaut",
        "crab_pulsar": "crab_pulsar",
        "vela_pulsar": "vela_pulsar",
    }
    compat = {**cosmiccompat._all_bodies(), **cosmiccompat._PULSARS}
    for compat_key, catalogue_key in shared.items():
        body = ALL_BODIES[catalogue_key]
        entry = compat[compat_key]
        longitude = equatorial_to_ecliptic(body.equatorial).longitude
        assert entry["ecliptic_longitude"] == round(longitude, 2), compat_key
        assert entry["distance_light_years"] == (body.distance_ly or 0.0), compat_key
    for key, reference in _SOURCES["compat_pulsars"].items():
        entry = cosmiccompat._PULSARS[key]
        longitude = equatorial_to_ecliptic(
            EquatorialCoord(reference["ra_deg"] / 15.0, reference["dec_deg"])
        ).longitude
        assert entry["ecliptic_longitude"] == pytest.approx(round(longitude, 2), abs=0.011)
        timing = _SOURCES["pulsar_timing"][key]
        assert entry["period_ms"] == pytest.approx(timing["p0_s"] * 1000.0, abs=0.001)
    assert cosmiccompat._PULSARS["millisecond_psr_b1937"]["distance_light_years"] == pytest.approx(
        3.5 * 1000 * _LIGHT_YEARS_PER_PARSEC, rel=0.01
    )
