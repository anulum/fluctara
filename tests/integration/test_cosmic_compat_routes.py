# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cosmic Geometry Compat Routes Tests
"""Integration tests for the cosmic compat route surfaces."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_FRONTEND_V1_ALIAS_PATHS = (
    "/api/v1/cosmic/catalogue",
    "/api/v1/cosmic/clusters",
    "/api/v1/cosmic/clusters/hyades",
    "/api/v1/cosmic/clusters/pleiades",
    "/api/v1/cosmic/frequencies/schumann",
    "/api/v1/cosmic/galactic/center",
    "/api/v1/cosmic/galactic/features",
    "/api/v1/cosmic/galactic/position",
    "/api/v1/cosmic/galaxies",
    "/api/v1/cosmic/galaxies/andromeda",
    "/api/v1/cosmic/pulsars",
    "/api/v1/cosmic/pulsars/frequencies",
    "/api/v1/cosmic/stars",
    "/api/v1/cosmic/stars/royal",
    "/api/v1/cosmic/stars/sirius",
    "/api/v1/cosmic/stats",
    "/api/v1/cosmic/superclusters",
    "/api/v1/cosmic/superclusters/great-attractor",
    "/api/v1/cosmic/zodiac",
)


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


class TestStatsAndCatalogue:
    def test_stats(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/stats").json()
        assert body["total_bodies"] >= 1
        assert body["galactic_features"] >= 1
        assert body["pulsars"] >= 1
        assert "disclaimer" in body

    def test_catalogue(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/catalogue").json()
        assert "galactic_features" in body
        assert "local_group" in body
        assert "fixed_stars" in body
        assert "pulsars" in body
        assert "frequency_mappings" in body
        assert "disclaimer" in body


class TestFrontendV1Aliases:
    @pytest.mark.parametrize("path", _FRONTEND_V1_ALIAS_PATHS)
    def test_frontend_v1_alias_path_is_served(
        self,
        client: TestClient,
        path: str,
    ) -> None:
        response = client.get(path)
        assert response.status_code == 200, path


class TestBodies:
    def test_list_all_bodies(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/bodies").json()
        assert body["count"] >= 1
        assert all("name" in b for b in body["bodies"])

    def test_filter_by_type_star(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/bodies", params={"body_type": "star"}).json()
        assert all(b["type"] == "star" for b in body["bodies"])

    def test_filter_by_type_galaxy(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/bodies", params={"body_type": "galaxy"}).json()
        assert all(b["type"] == "galaxy" for b in body["bodies"])

    def test_filter_by_invalid_type(self, client: TestClient) -> None:
        r = client.get("/api/v3/cosmic/bodies", params={"body_type": "wormhole"})
        assert r.status_code == 400

    def test_filter_by_scale(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/bodies", params={"scale": "stellar"}).json()
        assert all(b["scale"] == "stellar" for b in body["bodies"])

    def test_filter_by_invalid_scale(self, client: TestClient) -> None:
        r = client.get("/api/v3/cosmic/bodies", params={"scale": "multiversal"})
        assert r.status_code == 400

    def test_get_body_by_key(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/body/sirius").json()
        assert "Sirius" in body["name"]

    def test_get_body_case_insensitive(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/body/SIRIUS").json()
        assert "Sirius" in body["name"]

    def test_get_body_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/cosmic/body/zorgon")
        assert r.status_code == 404


class TestGalactic:
    def test_galactic_center(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/galactic/center").json()
        assert "Galactic Center" in body["name"]
        assert body["ecliptic_longitude"] == 266.85

    def test_galactic_features(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/galactic/features").json()
        assert len(body["features"]) >= 4

    def test_earth_galactic_position(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/galactic/position").json()
        assert "spiral_arm" in body
        assert body["distance_from_center_kpc"] > 0


class TestGalaxiesAndClusters:
    def test_local_group_galaxies(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/galaxies").json()
        assert body["count"] >= 1
        names = {g["name"] for g in body["galaxies"]}
        assert any("Andromeda" in n for n in names)

    def test_andromeda_info(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/galaxies/andromeda").json()
        assert "Andromeda" in body["name"]

    def test_star_clusters(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/clusters").json()
        assert body["count"] >= 1

    def test_pleiades(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/clusters/pleiades").json()
        assert "Pleiades" in body["name"]
        assert "seven_sisters" in body
        assert len(body["seven_sisters"]) == 7

    def test_hyades(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/clusters/hyades").json()
        assert "Hyades" in body["name"]


class TestSuperclusters:
    def test_list_superclusters(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/superclusters").json()
        assert body["count"] >= 1

    def test_great_attractor(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/superclusters/great-attractor").json()
        assert "Great Attractor" in body["name"]


class TestStars:
    def test_list_all_stars(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/stars").json()
        assert body["count"] >= 1
        assert any("Sirius" in s["name"] for s in body["stars"])

    def test_royal_only_filter(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/stars", params={"royal_only": True}).json()
        assert body["count"] == 4

    def test_royal_endpoint(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/stars/royal").json()
        assert len(body["stars"]) == 4
        names = {s["name"] for s in body["stars"]}
        assert any("Aldebaran" in n for n in names)
        assert any("Regulus" in n for n in names)
        assert any("Antares" in n for n in names)
        assert any("Fomalhaut" in n for n in names)

    def test_get_star(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/stars/vega").json()
        assert "Vega" in body["name"]

    def test_get_star_partial_match(self, client: TestClient) -> None:
        # "polaris" matches "Polaris" by name
        body = client.get("/api/v3/cosmic/stars/Polaris").json()
        assert "Polaris" in body["name"]

    def test_get_star_substring_match(self, client: TestClient) -> None:
        # "north" is not a key but matches "Polaris (North Star)" by name
        body = client.get("/api/v3/cosmic/stars/north").json()
        assert "Polaris" in body["name"]

    def test_get_star_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/cosmic/stars/zorgon")
        assert r.status_code == 404


class TestPulsars:
    def test_list_pulsars(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/pulsars").json()
        assert body["count"] >= 1

    def test_pulsar_frequencies(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/pulsars/frequencies").json()
        assert "frequencies_by_band" in body
        assert "all" in body["frequencies_by_band"]
        assert body["total_frequencies"] >= 1

    def test_get_pulsar(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/pulsars/crab_pulsar").json()
        assert "Crab Pulsar" in body["name"]
        assert body["frequency_hz"] > 0

    def test_pulsar_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/cosmic/pulsars/nonexistent")
        assert r.status_code == 404


class TestAlignments:
    def test_alignment_match(self, client: TestClient) -> None:
        # Sirius is at 104° — query with 105° and 2° orb should match
        body = client.get(
            "/api/v3/cosmic/alignments",
            params={"longitude": 105.0, "orb": 2.0},
        ).json()
        assert body["query_longitude"] == 105.0
        assert body["alignments_found"] >= 1
        assert any("Sirius" in a["body"] for a in body["alignments"])

    def test_alignment_no_match(self, client: TestClient) -> None:
        # 5° with 0.5° orb — nothing in catalogue at that longitude
        body = client.get(
            "/api/v3/cosmic/alignments",
            params={"longitude": 5.0, "orb": 0.5},
        ).json()
        assert body["alignments_found"] == 0

    def test_alignment_invalid_longitude(self, client: TestClient) -> None:
        r = client.get(
            "/api/v3/cosmic/alignments",
            params={"longitude": 360.0, "orb": 2.0},
        )
        assert r.status_code == 422

    def test_alignment_invalid_orb(self, client: TestClient) -> None:
        r = client.get(
            "/api/v3/cosmic/alignments",
            params={"longitude": 100.0, "orb": 50.0},
        )
        assert r.status_code == 422

    def test_galactic_center_alignment_aligned(self, client: TestClient) -> None:
        # Galactic Center at 267° → query 268°
        body = client.get(
            "/api/v3/cosmic/alignments/galactic-center",
            params={"longitude": 268.0, "orb": 3.0},
        ).json()
        assert body["aligned"] is True

    def test_galactic_center_alignment_not_aligned(self, client: TestClient) -> None:
        body = client.get(
            "/api/v3/cosmic/alignments/galactic-center",
            params={"longitude": 100.0, "orb": 3.0},
        ).json()
        assert body["aligned"] is False
        assert body["galactic_center_longitude"] == 266.85


class TestFrequencies:
    def test_all_frequencies(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/frequencies").json()
        assert "all_mappings" in body
        assert "by_band" in body
        assert "schumann" in body["all_mappings"]

    def test_get_body_frequency(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/frequencies/schumann").json()
        assert body["body"] == "schumann"
        assert body["frequency_hz"] == 7.83
        assert body["brainwave_band"] == "theta"

    def test_get_body_frequency_audible(self, client: TestClient) -> None:
        # millisecond_psr is ~642 Hz → audible band
        body = client.get("/api/v3/cosmic/frequencies/millisecond_psr").json()
        assert body["frequency_hz"] > 600
        assert body["brainwave_band"] == "audible"

    def test_a_derived_frequency_carries_its_period_and_source(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/frequencies/moon_orbit").json()
        assert body["basis"] == "one divided by the documented period"
        assert body["period_seconds"] == pytest.approx(27.321661 * 86_400.0)
        assert body["frequency_hz"] == pytest.approx(1.0 / body["period_seconds"])
        assert "sidereal month" in body["source"].lower()

    def test_a_measured_resonance_names_what_measured_it(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/frequencies/schumann").json()
        assert body["frequency_hz"] == 7.83
        assert body["brainwave_band"] == "theta"
        assert body["basis"].startswith("measured cavity resonance")
        assert "7.6 and 8.0 Hz" in body["basis"]
        assert body["period_seconds"] is None
        assert "Schumann" in body["source"]

    def test_band_classification_covers_the_whole_range(self) -> None:
        # The reference set no longer lands in every band, but the classifier still has to
        # answer for any frequency a pulsar table or an entrainment preset hands it.
        from fluctara.api.v1.cosmiccompat import _classify_band

        assert _classify_band(0.2) == "sub_delta"
        assert _classify_band(2.5) == "delta"
        assert _classify_band(7.83) == "theta"
        assert _classify_band(10.0) == "alpha"
        assert _classify_band(29.947) == "beta"
        assert _classify_band(40.0) == "gamma"
        assert _classify_band(716.356) == "audible"

    def test_unsourced_entries_are_gone(self, client: TestClient) -> None:
        # These carried numbers nothing could source: a Sirius "orbit" five orders of magnitude
        # off the binary period, a radial velocity reported as a frequency, and a brainwave
        # target that is not a cosmic phenomenon at all.
        mappings = client.get("/api/v3/cosmic/frequencies").json()["all_mappings"]
        assert "sirius_orbit" not in mappings
        assert "andromeda_radial" not in mappings
        assert "gamma_resonance" not in mappings
        assert "schumann_delta" not in mappings

    def test_get_body_frequency_not_found(self, client: TestClient) -> None:
        r = client.get("/api/v3/cosmic/frequencies/nonexistent")
        assert r.status_code == 404


class TestZodiac:
    def test_zodiac_positions(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/zodiac").json()
        positions = body["positions"]
        assert len(positions) == 12
        assert "Aries" in positions
        assert "Pisces" in positions

    def test_zodiac_sign(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/zodiac/leo").json()
        assert body["sign"] == "Leo"
        assert "bodies" in body

    def test_zodiac_sign_case_insensitive(self, client: TestClient) -> None:
        body = client.get("/api/v3/cosmic/zodiac/CANCER").json()
        assert body["sign"] == "Cancer"

    def test_zodiac_invalid_sign(self, client: TestClient) -> None:
        r = client.get("/api/v3/cosmic/zodiac/Galactican")
        assert r.status_code == 400
