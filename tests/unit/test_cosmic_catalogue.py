# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Cosmic Catalogue
"""Tests for the extended cosmic-body catalogue and its query surface.

The catalogue is the Fluctara port of the CCW "perfect cosmic map": galactic
features, Local Group galaxies, open clusters and the Orion nebula, the seven
principal Pleiades, supercluster reference points, timed pulsars, and the
extended fixed-star catalogue including the four Royal Watchers. The tests pin
the body classification, the *computed* ecliptic binning (against Swiss
Ephemeris-grade known longitudes for Sirius and the galactic centre), the
by-type/by-scale filters, the metronome-frequency band, catalogue statistics,
the singleton accessor, and the copy-on-read isolation that protects the shared
tables from mutation.
"""

from __future__ import annotations

import time

import pytest

from fluctara.cosmic import catalogue as catalogue_module
from fluctara.cosmic.catalogue import (
    ALL_BODIES,
    PULSAR_TIMINGS,
    CatalogueBody,
    CosmicBodyType,
    CosmicCatalogue,
    get_catalogue,
)
from fluctara.cosmic.geometry import CosmicScale, EquatorialCoord
from tests.unit._perf_budget import perf_budget


@pytest.fixture
def catalogue() -> CosmicCatalogue:
    return CosmicCatalogue()


class TestCatalogueBody:
    def test_ecliptic_is_computed_from_equatorial(self) -> None:
        # Sirius (6h 45m, -16.7°) sits at ~14° Cancer ≈ 104° ecliptic longitude.
        sirius = ALL_BODIES["sirius"]
        assert sirius.ecliptic.longitude == pytest.approx(104.07, abs=0.2)
        assert sirius.zodiac_sign == "Cancer"

    def test_galactic_center_zodiac_is_sagittarius(self) -> None:
        # Sagittarius A* at ~27° Sagittarius — the classic galactic-centre degree.
        gc = ALL_BODIES["galactic_center"]
        assert gc.zodiac_sign == "Sagittarius"
        assert gc.ecliptic.longitude == pytest.approx(267.0, abs=1.0)

    def test_to_dict_round_trips_fields(self) -> None:
        body = ALL_BODIES["aldebaran"]
        data = body.to_dict()
        assert data["key"] == "aldebaran"
        assert data["type"] == "star"
        assert data["scale"] == "stellar"
        assert data["equatorial"]["ra_hours"] == pytest.approx(4.598)
        assert data["properties"]["royal_star"] is True
        assert 0.0 <= data["ecliptic_longitude"] < 360.0
        assert data["zodiac_sign"] in {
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
        }

    def test_to_dict_copies_properties(self) -> None:
        body = ALL_BODIES["sirius"]
        data = body.to_dict()
        data["properties"]["binary"] = "tampered"
        assert ALL_BODIES["sirius"].properties["binary"] is True

    def test_body_without_properties_defaults_to_empty(self) -> None:
        bare = CatalogueBody(
            key="probe",
            name="Probe",
            body_type=CosmicBodyType.STAR,
            scale=CosmicScale.STELLAR,
            equatorial=EquatorialCoord(0.0, 0.0),
        )
        assert bare.properties == {}
        assert bare.to_dict()["properties"] == {}


class TestPulsarTiming:
    def test_harmonics_default_count(self) -> None:
        crab = PULSAR_TIMINGS["crab_pulsar"]
        harmonics = crab.harmonics()
        assert len(harmonics) == 12
        assert harmonics[0] == pytest.approx(crab.frequency_hz)
        assert harmonics[-1] == pytest.approx(crab.frequency_hz * 12)

    def test_harmonics_custom_count(self) -> None:
        crab = PULSAR_TIMINGS["crab_pulsar"]
        assert len(crab.harmonics(3)) == 3

    def test_frequency_is_inverse_period(self) -> None:
        for pulsar in PULSAR_TIMINGS.values():
            assert pulsar.frequency_hz == pytest.approx(1000.0 / pulsar.period_ms, rel=1e-3)


class TestBodyQueries:
    def test_get_all_bodies_returns_copy(self, catalogue: CosmicCatalogue) -> None:
        bodies = catalogue.get_all_bodies()
        bodies.clear()
        assert len(catalogue.get_all_bodies()) == len(ALL_BODIES)

    def test_get_body_exact_key(self, catalogue: CosmicCatalogue) -> None:
        body = catalogue.get_body("vega")
        assert body is not None
        assert body.key == "vega"

    def test_get_body_case_insensitive_key(self, catalogue: CosmicCatalogue) -> None:
        body = catalogue.get_body("SIRIUS")
        assert body is not None
        assert body.key == "sirius"

    def test_get_body_by_full_name(self, catalogue: CosmicCatalogue) -> None:
        body = catalogue.get_body("sirius (alpha canis majoris)")
        assert body is not None
        assert body.key == "sirius"

    def test_get_body_miss(self, catalogue: CosmicCatalogue) -> None:
        assert catalogue.get_body("zorgon") is None

    def test_get_bodies_by_type(self, catalogue: CosmicCatalogue) -> None:
        galaxies = catalogue.get_bodies_by_type(CosmicBodyType.GALAXY)
        assert len(galaxies) == 5
        assert all(b.body_type == CosmicBodyType.GALAXY for b in galaxies)

    def test_get_bodies_by_scale(self, catalogue: CosmicCatalogue) -> None:
        local_group = catalogue.get_bodies_by_scale(CosmicScale.LOCAL_GROUP)
        assert len(local_group) == 5
        assert all(b.scale == CosmicScale.LOCAL_GROUP for b in local_group)

    def test_royal_stars(self, catalogue: CosmicCatalogue) -> None:
        royal = catalogue.get_royal_stars()
        assert [b.key for b in royal] == ["aldebaran", "regulus", "antares", "fomalhaut"]
        assert all(b.properties.get("royal_star") for b in royal)


class TestFrequencyAndMetronome:
    def test_frequency_mappings_complete(self, catalogue: CosmicCatalogue) -> None:
        mappings = catalogue.get_frequency_mappings()
        # Every catalogued body carries a frequency, so the map covers them all.
        assert len(mappings) == len(ALL_BODIES)
        assert mappings["sirius"] == 50.0

    def test_metronome_within_brainwave_band(self, catalogue: CosmicCatalogue) -> None:
        freqs = catalogue.get_cosmic_metronome_frequencies()
        assert freqs
        assert all(0.5 <= f <= 100.0 for f in freqs)

    def test_metronome_sorted_and_unique(self, catalogue: CosmicCatalogue) -> None:
        freqs = catalogue.get_cosmic_metronome_frequencies()
        assert freqs == sorted(freqs)
        assert len(freqs) == len(set(freqs))

    def test_metronome_contains_crab_fundamental(self, catalogue: CosmicCatalogue) -> None:
        # Crab rotation fundamental 29.947 Hz (ATNF Pulsar Catalogue v2.6.1).
        assert 29.947 in catalogue.get_cosmic_metronome_frequencies()

    def test_metronome_excludes_out_of_band_millisecond_pulsar(
        self, catalogue: CosmicCatalogue
    ) -> None:
        # The 716 Hz millisecond pulsar has no harmonic inside 0.5–100 Hz.
        assert all(f < 716.0 for f in catalogue.get_cosmic_metronome_frequencies())

    def test_get_pulsar_timings_returns_copy(self, catalogue: CosmicCatalogue) -> None:
        timings = catalogue.get_pulsar_timings()
        timings.clear()
        assert len(catalogue.get_pulsar_timings()) == len(PULSAR_TIMINGS)


class TestZodiacAndStatistics:
    def test_zodiac_positions_cover_all_bodies(self, catalogue: CosmicCatalogue) -> None:
        positions = catalogue.get_zodiac_positions()
        assert set(positions) == {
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
        }
        total = sum(len(v) for v in positions.values())
        assert total == len(ALL_BODIES)

    def test_zodiac_entries_sorted_by_degree(self, catalogue: CosmicCatalogue) -> None:
        for entries in catalogue.get_zodiac_positions().values():
            degrees = [e["degree"] for e in entries]
            assert degrees == sorted(degrees)

    def test_statistics_totals(self, catalogue: CosmicCatalogue) -> None:
        stats = catalogue.get_statistics()
        assert stats["total_bodies"] == len(ALL_BODIES)
        assert sum(stats["by_type"].values()) == len(ALL_BODIES)
        assert sum(stats["by_scale"].values()) == len(ALL_BODIES)
        assert stats["pulsars"] == len(PULSAR_TIMINGS)
        assert stats["royal_stars"] == 4
        assert stats["frequency_mappings"] == len(ALL_BODIES)

    def test_galactic_position_summary(self, catalogue: CosmicCatalogue) -> None:
        pos = catalogue.galactic_position()
        assert pos["distance_from_center_ly"] == 26_000
        assert "Orion-Cygnus" in pos["spiral_arm"]
        assert pos["movement_toward"] == "Great Attractor"

    def test_galactic_position_returns_copy(self, catalogue: CosmicCatalogue) -> None:
        pos = catalogue.galactic_position()
        pos["distance_from_center_ly"] = 0
        assert catalogue.galactic_position()["distance_from_center_ly"] == 26_000


class TestSingleton:
    def test_get_catalogue_is_singleton(self) -> None:
        assert get_catalogue() is get_catalogue()

    def test_singleton_initialises_once(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(catalogue_module, "_catalogue", None)
        first = get_catalogue()
        assert first is get_catalogue()


class TestCataloguePerformance:
    """Zodiac binning recomputes every ecliptic longitude; keep the scan cheap."""

    def test_zodiac_binning_budget(self, catalogue: CosmicCatalogue) -> None:
        start = time.perf_counter()
        for _ in range(200):
            catalogue.get_zodiac_positions()
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(5.0), f"zodiac binning too slow: {elapsed:.3f}s"
