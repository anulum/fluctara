# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGP Enhanced Compat Routes Tests
"""Integration tests for the 9 /api/v2/cgp-enhanced/* compat routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


class TestStatus:
    def test_status_shape(self, client: TestClient) -> None:
        body = client.get("/api/v2/cgp-enhanced/status").json()
        assert body["service"] == "cgp_enhanced_interpretations"
        assert "cultural tradition" in body["disclaimer"]
        assert "status" not in body
        assert "sun" in body["planets_supported"]
        assert "trine" in body["aspects_supported"]
        assert "deep_meditation" in body["ccw_recommendations"]
        assert len(body["planets_supported"]) == 10


class TestInterpret:
    def test_interpret_valid(self, client: TestClient) -> None:
        body = client.get("/api/v2/cgp-enhanced/interpret/sun/moon/conjunction").json()
        assert body["transit_planet"] == "sun"
        assert body["natal_planet"] == "moon"
        assert body["aspect"] == "conjunction"
        assert body["aspect_nature"] == "intensifying"
        assert "ccw_recommendation" in body
        assert "Sun" in body["summary"]

    def test_interpret_case_insensitive(self, client: TestClient) -> None:
        r = client.get("/api/v2/cgp-enhanced/interpret/SUN/Moon/Trine")
        assert r.status_code == 200
        assert r.json()["aspect"] == "trine"

    def test_interpret_invalid_transit_planet(self, client: TestClient) -> None:
        r = client.get("/api/v2/cgp-enhanced/interpret/galactica/moon/conjunction")
        assert r.status_code == 400

    def test_interpret_invalid_natal_planet(self, client: TestClient) -> None:
        r = client.get("/api/v2/cgp-enhanced/interpret/sun/eris/square")
        assert r.status_code == 400

    def test_interpret_invalid_aspect(self, client: TestClient) -> None:
        r = client.get("/api/v2/cgp-enhanced/interpret/sun/moon/parallel")
        assert r.status_code == 400

    def test_interpret_all_aspects_have_recommendations(self, client: TestClient) -> None:
        for aspect in [
            "conjunction",
            "sextile",
            "square",
            "trine",
            "opposition",
            "quincunx",
        ]:
            body = client.get(f"/api/v2/cgp-enhanced/interpret/sun/moon/{aspect}").json()
            assert body["ccw_recommendation"] in {
                "deep_meditation",
                "creativity",
                "grounding",
                "balancing",
                "emotional_release",
                "healing",
            }


class TestRetrograde:
    def test_retrograde_mercury(self, client: TestClient) -> None:
        body = client.get("/api/v2/cgp-enhanced/retrograde/mercury").json()
        assert body["planet"] == "mercury"
        assert body["frequency_per_year"] == 3
        assert "common_themes" in body

    def test_retrograde_invalid_planet(self, client: TestClient) -> None:
        r = client.get("/api/v2/cgp-enhanced/retrograde/galactica")
        assert r.status_code == 400

    def test_retrograde_no_info(self, client: TestClient) -> None:
        # Sun has no retrograde info in the static catalogue
        r = client.get("/api/v2/cgp-enhanced/retrograde/sun")
        assert r.status_code == 404

    def test_all_retrogrades(self, client: TestClient) -> None:
        body = client.get("/api/v2/cgp-enhanced/retrogrades").json()
        assert "mercury" in body["retrogrades"]
        assert "saturn" in body["retrogrades"]
        # Sun should NOT be in the retrograde catalogue
        assert "sun" not in body["retrogrades"]
        assert "cultural tradition" in body["disclaimer"]


class TestDailyForecast:
    def test_forecast_empty(self, client: TestClient) -> None:
        r = client.post(
            "/api/v2/cgp-enhanced/daily-forecast",
            json={"transits": []},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["transit_count"] == 0
        assert body["primary_recommendation"] == "balancing"

    def test_forecast_with_transits(self, client: TestClient) -> None:
        body = client.post(
            "/api/v2/cgp-enhanced/daily-forecast",
            json={
                "transits": [
                    {"planet": "sun", "natal": "moon", "aspect": "trine"},
                    {"planet": "mars", "natal": "venus", "aspect": "square"},
                ],
            },
        ).json()
        assert body["transit_count"] == 2
        assert body["session_count_recommended"] == 3

    def test_forecast_with_retrogrades(self, client: TestClient) -> None:
        body = client.post(
            "/api/v2/cgp-enhanced/daily-forecast",
            json={
                "transits": [],
                "current_retrogrades": ["mercury", "saturn"],
            },
        ).json()
        assert "mercury" in body["current_retrogrades"]
        assert body["primary_recommendation"] == "grounding"

    def test_forecast_filters_invalid_retrogrades(self, client: TestClient) -> None:
        body = client.post(
            "/api/v2/cgp-enhanced/daily-forecast",
            json={
                "transits": [],
                "current_retrogrades": ["mercury", "galactica"],
            },
        ).json()
        assert body["current_retrogrades"] == ["mercury"]


class TestCCWSession:
    def test_ccw_session_valid(self, client: TestClient) -> None:
        body = client.get("/api/v2/cgp-enhanced/ccw-session/jupiter/sun/trine").json()
        assert body["transit_planet"] == "jupiter"
        assert body["aspect"] == "trine"
        assert body["recommendation"] == "balancing"
        assert body["frequency_hz"] == 10.0
        assert body["preset"] == "alpha_calm"

    def test_ccw_session_invalid_planet(self, client: TestClient) -> None:
        r = client.get("/api/v2/cgp-enhanced/ccw-session/galactica/sun/trine")
        assert r.status_code == 400

    def test_ccw_session_invalid_natal(self, client: TestClient) -> None:
        r = client.get("/api/v2/cgp-enhanced/ccw-session/sun/eris/trine")
        assert r.status_code == 400

    def test_ccw_session_invalid_aspect(self, client: TestClient) -> None:
        r = client.get("/api/v2/cgp-enhanced/ccw-session/sun/moon/parallel")
        assert r.status_code == 400


class TestCatalogues:
    def test_ccw_frequencies(self, client: TestClient) -> None:
        body = client.get("/api/v2/cgp-enhanced/ccw-frequencies").json()
        assert "deep_meditation" in body
        assert body["balancing"]["hz"] == 10.0

    def test_aspect_properties(self, client: TestClient) -> None:
        body = client.get("/api/v2/cgp-enhanced/aspect-properties").json()
        assert body["conjunction"]["angle"] == 0
        assert body["trine"]["angle"] == 120
        assert "keywords" in body["square"]

    def test_planet_meanings(self, client: TestClient) -> None:
        body = client.get("/api/v2/cgp-enhanced/planet-meanings").json()
        assert body["sun"]["domain"] == "core self"
        assert body["pluto"]["transit_speed"] == "very_slow"
        assert len(body) == 10
