# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cosmic Geometry
"""Tests for cosmic-geometry coordinate transforms and catalogue queries.

Covers the equatorial right-ascension conversion, ecliptic zodiac-sign and
degree-in-sign properties across all twelve signs, equatorial→ecliptic and
equatorial→galactic transforms (Rust and forced NumPy fallback), catalogue
body lookup and frequency mappings, conjunction and full-aspect alignment
with the 180° wrap, pulsar subharmonic generation inside the 0.5–100 Hz
brainwave range, the galactic-position summary, and a transform timing budget.

Galactic coordinates are held to published values (Sagittarius A*, Sirius, Deneb, the poles) on
both paths, which evaluate the same expressions; the ecliptic paths differ only by their
obliquity constants. The lean body list takes its positions from the catalogue.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from typing import Any

import pytest

from fluctara.cosmic import geometry as geometry_module
from fluctara.cosmic.astrology import AstrologyCalculator, Planet, all_positions
from fluctara.cosmic.ephemeris import engine_function
from fluctara.cosmic.geometry import (
    CosmicGeometry,
    EclipticCoord,
    EquatorialCoord,
    equatorial_to_ecliptic,
    equatorial_to_galactic,
)
from tests.unit._optional import must
from tests.unit._perf_budget import perf_budget


def test_astrology_engine_init() -> None:
    """A constructed calculator produces the requested chart and twelve numbered houses."""
    eng = AstrologyCalculator()
    instant = datetime(2000, 1, 1, 12, tzinfo=UTC)
    chart = eng.calculate_chart(instant, lat=47.0, lon=8.0)
    assert chart.dt == instant
    assert chart.latitude == 47.0
    assert chart.longitude == 8.0
    assert Planet.SUN in chart.positions
    assert chart.positions[Planet.SUN].planet == Planet.SUN
    assert all(0.0 <= position.longitude < 360.0 for position in chart.positions.values())
    assert [house.number for house in chart.houses] == list(range(1, 13))
    assert all(0.0 <= house.cusp < 360.0 for house in chart.houses)


def test_all_positions() -> None:
    from datetime import datetime

    positions = all_positions(datetime(2024, 6, 15, 12, 0))
    assert len(positions) > 0


def test_cosmic_geometry_init() -> None:
    """A constructed geometry service loads usable catalogue entries through public lookup."""
    geo = CosmicGeometry()
    bodies = geo.get_all_bodies()
    sirius = geo.get_body("sirius")
    assert sirius is not None
    assert sirius.name == "Sirius"
    assert bodies["sirius"] == sirius
    assert 0.0 <= sirius.equatorial.ra_hours < 24.0
    assert -90.0 <= sirius.equatorial.dec_degrees <= 90.0
    bodies.clear()
    assert geo.get_body("sirius") == sirius


def test_get_all_bodies() -> None:
    geo = CosmicGeometry()
    bodies = geo.get_all_bodies()
    assert len(bodies) > 0


class TestEquatorialCoord:
    def test_ra_degrees(self) -> None:
        assert EquatorialCoord(ra_hours=12.0, dec_degrees=0.0).ra_degrees == 180.0
        assert EquatorialCoord(ra_hours=0.0, dec_degrees=0.0).ra_degrees == 0.0


class TestEclipticCoord:
    @pytest.mark.parametrize(
        ("longitude", "sign"),
        [
            (15.0, "Aries"),
            (45.0, "Taurus"),
            (75.0, "Gemini"),
            (105.0, "Cancer"),
            (135.0, "Leo"),
            (165.0, "Virgo"),
            (195.0, "Libra"),
            (225.0, "Scorpio"),
            (255.0, "Sagittarius"),
            (285.0, "Capricorn"),
            (315.0, "Aquarius"),
            (345.0, "Pisces"),
            (360.0, "Aries"),
        ],
    )
    def test_zodiac_sign(self, longitude: Any, sign: Any) -> None:
        assert EclipticCoord(longitude=longitude, latitude=0.0).zodiac_sign == sign

    def test_degree_in_sign(self) -> None:
        assert EclipticCoord(longitude=45.0, latitude=0.0).degree_in_sign == 15.0
        assert EclipticCoord(longitude=0.0, latitude=0.0).degree_in_sign == 0.0
        assert EclipticCoord(longitude=119.5, latitude=0.0).degree_in_sign == pytest.approx(29.5)


class TestCoordinateTransforms:
    """Equatorial→ecliptic and →galactic on both compute paths."""

    def test_ecliptic_rust_path(self) -> None:
        if engine_function("py_equatorial_to_ecliptic") is None:
            pytest.skip("Rust engine not built")
        ecl = equatorial_to_ecliptic(EquatorialCoord(12.0, 30.0))
        assert ecl.longitude == pytest.approx(167.0659, abs=1e-3)
        assert ecl.latitude == pytest.approx(27.3059, abs=1e-3)

    def test_ecliptic_numpy_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(geometry_module, "engine_function", lambda _name: None)
        ecl = equatorial_to_ecliptic(EquatorialCoord(12.0, 30.0))
        assert -90.0 <= ecl.latitude <= 90.0
        assert 0.0 <= ecl.longitude < 360.0

    @pytest.mark.parametrize(
        ("ra_hours", "dec_degrees", "longitude", "latitude"),
        [
            (266.4168166 / 15.0, -29.007825, 359.944, -0.046),  # Sgr A*, Reid & Brunthaler 2004
            (101.287155 / 15.0, -16.716116, 227.230, -8.890),  # Sirius
            (310.357980 / 15.0, 45.280339, 84.285, 1.998),  # Deneb
            (266.40499 / 15.0, -28.93617, 0.0, 0.0),  # origin of the galactic frame
        ],
    )
    def test_galactic_reference_points_on_both_paths(
        self,
        monkeypatch: pytest.MonkeyPatch,
        ra_hours: float,
        dec_degrees: float,
        longitude: float,
        latitude: float,
    ) -> None:
        eq = EquatorialCoord(ra_hours, dec_degrees)
        engine = equatorial_to_galactic(eq)
        monkeypatch.setattr(geometry_module, "engine_function", lambda _name: None)
        python = equatorial_to_galactic(eq)
        for lon, lat in (engine, python):
            assert 0.0 <= lon < 360.0
            assert abs((lon - longitude + 180.0) % 360.0 - 180.0) < 0.01
            assert lat == pytest.approx(latitude, abs=0.01)
        assert engine == pytest.approx(python, abs=1e-9)

    def test_galactic_poles(self, monkeypatch: pytest.MonkeyPatch) -> None:
        north = EquatorialCoord(
            geometry_module.GALACTIC_NORTH_RA / 15.0, geometry_module.GALACTIC_NORTH_DEC
        )
        south = EquatorialCoord(
            (geometry_module.GALACTIC_NORTH_RA - 180.0) / 15.0, -geometry_module.GALACTIC_NORTH_DEC
        )
        for use_engine in (True, False):
            if not use_engine:
                monkeypatch.setattr(geometry_module, "engine_function", lambda _name: None)
            assert equatorial_to_galactic(north)[1] == pytest.approx(90.0, abs=1e-5)
            assert equatorial_to_galactic(south)[1] == pytest.approx(-90.0, abs=1e-5)

    def test_engine_results_are_used_when_present(self, monkeypatch: pytest.MonkeyPatch) -> None:
        def fake(name: str) -> object:
            if name == "py_equatorial_to_galactic":
                return lambda ra, dec: (1.5, 2.5)
            return lambda ra, dec: (-10.0, 3.0)

        monkeypatch.setattr(geometry_module, "engine_function", fake)
        assert equatorial_to_galactic(EquatorialCoord(1.0, 2.0)) == (1.5, 2.5)
        ecliptic = equatorial_to_ecliptic(EquatorialCoord(1.0, 2.0))
        assert (ecliptic.longitude, ecliptic.latitude) == (350.0, 3.0)

    def test_ecliptic_paths_agree(self, monkeypatch: pytest.MonkeyPatch) -> None:
        eq = EquatorialCoord(12.0, 30.0)
        engine = equatorial_to_ecliptic(eq)
        monkeypatch.setattr(geometry_module, "engine_function", lambda _name: None)
        python = equatorial_to_ecliptic(eq)
        assert engine.longitude == pytest.approx(python.longitude, abs=1e-4)
        assert engine.latitude == pytest.approx(python.latitude, abs=1e-4)


class TestBodyCatalog:
    def test_get_body_hit(self) -> None:
        body = CosmicGeometry().get_body("sirius")
        assert body is not None
        assert body.name == "Sirius"

    def test_get_body_miss(self) -> None:
        assert CosmicGeometry().get_body("nonexistent") is None

    def test_positions_come_from_the_catalogue(self) -> None:
        from fluctara.cosmic.catalogue import ALL_BODIES

        for key, body in CosmicGeometry().get_all_bodies().items():
            assert body.equatorial == ALL_BODIES[key].equatorial
            assert body.magnitude == ALL_BODIES[key].magnitude
            assert body.distance_ly == ALL_BODIES[key].distance_ly

    def test_frequency_mappings(self) -> None:
        mappings = CosmicGeometry().get_frequency_mappings()
        assert mappings["sirius"] == 8.6
        assert all(isinstance(v, float) for v in mappings.values())
        assert len(mappings) == len(CosmicGeometry().get_all_bodies())


class TestAlignments:
    def test_conjunction_hit(self) -> None:
        cg = CosmicGeometry()
        sirius_lon = equatorial_to_ecliptic(must(cg.get_body("sirius")).equatorial).longitude
        results = cg.get_alignments(sirius_lon, orb=2.0)
        assert any(r["body"] == "sirius" and r["aspect"] == "conjunction" for r in results)
        sirius = next(r for r in results if r["body"] == "sirius")
        assert sirius["significance"] == pytest.approx(1.0, abs=1e-6)

    def test_alignment_wraps_across_360(self) -> None:
        cg = CosmicGeometry()
        # Vega's ecliptic longitude is just below zero on the Rust path, so a
        # query near 285° is ~360° away by raw subtraction and must wrap.
        vega_lon = equatorial_to_ecliptic(must(cg.get_body("vega")).equatorial).longitude
        query = (vega_lon % 360) - 0.5
        results = cg.get_alignments(query, orb=2.0)
        assert any(r["body"] == "vega" for r in results)

    def test_no_alignment_with_zero_orb(self) -> None:
        assert CosmicGeometry().get_alignments(123.456789, orb=0.0) == []

    def test_aspect_alignments_structure(self) -> None:
        results = CosmicGeometry().get_aspect_alignments(0.0, orb_factor=2.0)
        assert isinstance(results, list)
        assert results
        for r in results:
            assert r["aspect"] in (
                "conjunction",
                "sextile",
                "square",
                "trine",
                "quincunx",
                "opposition",
            )
            assert "orb" in r
            assert 0.0 <= r["significance"] <= 1.0

    def test_aspect_orb_factor_narrows_results(self) -> None:
        cg = CosmicGeometry()
        wide = cg.get_aspect_alignments(0.0, orb_factor=2.0)
        tight = cg.get_aspect_alignments(0.0, orb_factor=0.25)
        assert len(tight) <= len(wide)


class TestPulsarFrequencies:
    def test_all_in_brainwave_range(self) -> None:
        freqs = CosmicGeometry().get_pulsar_brainwave_frequencies()
        assert freqs
        assert all(0.5 <= f <= 100 for f in freqs)

    def test_contains_known_harmonics(self) -> None:
        freqs = CosmicGeometry().get_pulsar_brainwave_frequencies()
        assert 29.95 in freqs  # Crab fundamental (ATNF: 29.947 Hz)
        assert 59.89 in freqs  # Crab second harmonic
        assert 4.22 in freqs  # Geminga fundamental

    def test_sorted_and_unique(self) -> None:
        freqs = CosmicGeometry().get_pulsar_brainwave_frequencies()
        assert freqs == sorted(freqs)
        assert len(freqs) == len(set(freqs))

    def test_keeps_only_frequencies_inside_the_band(self) -> None:
        cg = CosmicGeometry()
        cg._pulsars = {"fast": {"period_ms": 4.0, "freq_hz": 250.0, "harmonics": [250.0, 0.25]}}
        freqs = cg.get_pulsar_brainwave_frequencies()
        assert 250.0 not in freqs and 125.0 not in freqs and 0.25 not in freqs
        assert 83.33 in freqs and 12.5 in freqs

    def test_includes_subharmonics(self) -> None:
        freqs = CosmicGeometry().get_pulsar_brainwave_frequencies()
        # 29.947 / 2 = 14.97 → rounded subharmonic.
        assert 14.97 in freqs


class TestGalacticPosition:
    def test_position_summary(self) -> None:
        pos = CosmicGeometry().galactic_position()
        assert pos["arm"] == "Orion-Cygnus"
        assert pos["distance_from_center_ly"] == 26000
        assert pos["supercluster"] == "Laniakea"


class TestCosmicGeometryPerformance:
    """Transforms and alignment scans run per astrological query; keep them cheap."""

    def test_transform_and_alignment_budget(self) -> None:
        cg = CosmicGeometry()
        start = time.perf_counter()
        for i in range(2_000):
            equatorial_to_ecliptic(EquatorialCoord(float(i % 24), float((i % 180) - 90)))
            cg.get_aspect_alignments(float(i % 360), orb_factor=1.0)
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"transforms+alignments too slow: {elapsed:.3f}s"
