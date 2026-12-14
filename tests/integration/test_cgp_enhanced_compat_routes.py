# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGP Enhanced Compat Routes Tests
"""Integration tests for the 9 /api/v2/cgp-enhanced/* compat routes."""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from fluctara.api.v1 import cgpenhancedcompat as cgp_enhanced
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Return an authenticated TestClient targeting the full FastAPI application."""
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


class TestStatus:
    """Contract tests for the CGP enhanced status endpoint."""

    def test_status_shape(self, client: TestClient) -> None:
        """Status returns supported planets, aspects, recommendations, and tradition disclaimer."""
        body = client.get("/api/v2/cgp-enhanced/status").json()
        assert body["service"] == "cgp_enhanced_interpretations"
        assert "cultural tradition" in body["disclaimer"]
        assert "status" not in body
        assert "sun" in body["planets_supported"]
        assert "trine" in body["aspects_supported"]
        assert "deep_meditation" in body["ccw_recommendations"]
        assert len(body["planets_supported"]) == 10


class TestInterpret:
    """Contract tests for transit interpretation lookups and parameter parsing."""

    def test_interpret_valid(self, client: TestClient) -> None:
        """Valid transit planet, natal planet, and aspect return the expected reading."""
        body = client.get("/api/v2/cgp-enhanced/interpret/sun/moon/conjunction").json()
        assert body["transit_planet"] == "sun"
        assert body["natal_planet"] == "moon"
        assert body["aspect"] == "conjunction"
        assert body["aspect_nature"] == "intensifying"
        assert "ccw_recommendation" in body
        assert "Sun" in body["summary"]

    def test_interpret_case_insensitive(self, client: TestClient) -> None:
        """Planet and aspect path parameters are matched case-insensitively."""
        r = client.get("/api/v2/cgp-enhanced/interpret/SUN/Moon/Trine")
        assert r.status_code == 200
        assert r.json()["aspect"] == "trine"

    def test_interpret_trims_outer_whitespace_and_rejects_blank_segments(
        self, client: TestClient
    ) -> None:
        """Outer whitespace around path tokens is trimmed while blank tokens return 400."""
        trimmed = client.get("/api/v2/cgp-enhanced/interpret/%20SUN%20/%20Moon%20/%20Trine%20")
        assert trimmed.status_code == 200
        body = trimmed.json()
        assert body["transit_planet"] == "sun"
        assert body["natal_planet"] == "moon"
        assert body["aspect"] == "trine"
        assert client.get("/api/v2/cgp-enhanced/interpret/%20%20/moon/trine").status_code == 400

    def test_interpret_invalid_transit_planet(self, client: TestClient) -> None:
        """An unrecognised transit planet returns HTTP 400."""
        r = client.get("/api/v2/cgp-enhanced/interpret/galactica/moon/conjunction")
        assert r.status_code == 400

    def test_interpret_invalid_natal_planet(self, client: TestClient) -> None:
        """An unrecognised natal planet returns HTTP 400."""
        r = client.get("/api/v2/cgp-enhanced/interpret/sun/eris/square")
        assert r.status_code == 400

    def test_interpret_invalid_aspect(self, client: TestClient) -> None:
        """An unrecognised aspect returns HTTP 400."""
        r = client.get("/api/v2/cgp-enhanced/interpret/sun/moon/parallel")
        assert r.status_code == 400

    def test_interpret_all_aspects_have_recommendations(self, client: TestClient) -> None:
        """Every supported transit aspect maps to a valid CCW recommendation preset."""
        for aspect in (
            "conjunction",
            "sextile",
            "square",
            "trine",
            "opposition",
            "quincunx",
        ):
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
    """Contract tests for retrograde information endpoints."""

    def test_retrograde_mercury(self, client: TestClient) -> None:
        """Querying Mercury returns its traditional retrograde schedule and themes."""
        body = client.get("/api/v2/cgp-enhanced/retrograde/mercury").json()
        assert body["planet"] == "mercury"
        assert body["frequency_per_year"] == 3
        assert "common_themes" in body

    def test_retrograde_invalid_planet(self, client: TestClient) -> None:
        """An unrecognised planet returns HTTP 400 on retrograde lookup."""
        r = client.get("/api/v2/cgp-enhanced/retrograde/galactica")
        assert r.status_code == 400

    def test_retrograde_no_info(self, client: TestClient) -> None:
        """The Sun has no retrograde entry in the catalogue and returns HTTP 404."""
        r = client.get("/api/v2/cgp-enhanced/retrograde/sun")
        assert r.status_code == 404

    def test_retrograde_excludes_moon_and_trims_valid_planet(self, client: TestClient) -> None:
        """The Moon returns 404 while padded mixed-case retrograde planets trim cleanly."""
        moon = client.get("/api/v2/cgp-enhanced/retrograde/MOON")
        assert moon.status_code == 404
        assert moon.json()["detail"] == "No retrograde info for moon"
        mercury = client.get("/api/v2/cgp-enhanced/retrograde/%20MERCURY%20")
        assert mercury.status_code == 200
        assert mercury.json()["planet"] == "mercury"

    def test_all_retrogrades(self, client: TestClient) -> None:
        """Listing all retrogrades returns the eight planets and excludes the Sun."""
        body = client.get("/api/v2/cgp-enhanced/retrogrades").json()
        assert "mercury" in body["retrogrades"]
        assert "saturn" in body["retrogrades"]
        assert "sun" not in body["retrogrades"]
        assert "cultural tradition" in body["disclaimer"]


class TestDailyForecast:
    """Contract tests for daily transit forecast generation and strict validation."""

    def test_forecast_empty(self, client: TestClient) -> None:
        """An empty transit list with no retrogrades recommends balancing."""
        r = client.post(
            "/api/v2/cgp-enhanced/daily-forecast",
            json={"transits": []},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["transit_count"] == 0
        assert body["primary_recommendation"] == "balancing"

    def test_forecast_with_transits(self, client: TestClient) -> None:
        """Supplied transits update ``transit_count`` and cap recommended sessions."""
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
        """Valid retrograde planets switch the primary recommendation to grounding."""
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
        """Unknown retrograde names are filtered out while valid planets remain."""
        body = client.post(
            "/api/v2/cgp-enhanced/daily-forecast",
            json={
                "transits": [],
                "current_retrogrades": ["mercury", "galactica"],
            },
        ).json()
        assert body["current_retrogrades"] == ["mercury"]

    def test_forecast_excludes_non_retrograde_luminaries_trims_and_deduplicates(
        self, client: TestClient
    ) -> None:
        """Sun/Moon and blanks are excluded while valid retrograde names trim and deduplicate."""
        empty_list = client.post(
            "/api/v2/cgp-enhanced/daily-forecast",
            json={"transits": [], "current_retrogrades": []},
        ).json()
        assert empty_list["current_retrogrades"] == []
        assert empty_list["primary_recommendation"] == "balancing"

        luminaries = client.post(
            "/api/v2/cgp-enhanced/daily-forecast",
            json={"transits": [], "current_retrogrades": ["sun", "moon", "   "]},
        ).json()
        assert luminaries["current_retrogrades"] == []
        assert luminaries["primary_recommendation"] == "balancing"

        deduped = client.post(
            "/api/v2/cgp-enhanced/daily-forecast",
            json={
                "transits": [],
                "current_retrogrades": ["  MERCURY  ", "mercury", "Saturn", "sun"],
            },
        ).json()
        assert deduped["current_retrogrades"] == ["mercury", "saturn"]
        assert deduped["primary_recommendation"] == "grounding"
        assert "2 retrograde planets" in deduped["summary"]

    def test_forecast_rejects_unknown_fields_and_non_strict_types(self, client: TestClient) -> None:
        """Unknown fields and non-strict JSON types return HTTP 422 on daily forecast."""
        bad_payloads: tuple[dict[str, Any], ...] = (
            {"transits": [], "unexpected": 1},
            {"transits": "none"},
            {"transits": ["sun"]},
            {"transits": [], "current_retrogrades": [123]},
            {"transits": [], "current_retrogrades": [True]},
        )
        for payload in bad_payloads:
            assert (
                client.post("/api/v2/cgp-enhanced/daily-forecast", json=payload).status_code == 422
            )


class TestCCWSession:
    """Contract tests for transit-to-CCW-session recommendation lookups."""

    def test_ccw_session_valid(self, client: TestClient) -> None:
        """Valid planets and aspect return the mapped recommendation, frequency, and preset."""
        body = client.get("/api/v2/cgp-enhanced/ccw-session/jupiter/sun/trine").json()
        assert body["transit_planet"] == "jupiter"
        assert body["aspect"] == "trine"
        assert body["recommendation"] == "balancing"
        assert body["frequency_hz"] == 10.0
        assert body["preset"] == "alpha_calm"

    def test_ccw_session_invalid_planet(self, client: TestClient) -> None:
        """An unrecognised transit planet returns HTTP 400 on session lookup."""
        r = client.get("/api/v2/cgp-enhanced/ccw-session/galactica/sun/trine")
        assert r.status_code == 400

    def test_ccw_session_invalid_natal(self, client: TestClient) -> None:
        """An unrecognised natal planet returns HTTP 400 on session lookup."""
        r = client.get("/api/v2/cgp-enhanced/ccw-session/sun/eris/trine")
        assert r.status_code == 400

    def test_ccw_session_invalid_aspect(self, client: TestClient) -> None:
        """An unrecognised aspect returns HTTP 400 on session lookup."""
        r = client.get("/api/v2/cgp-enhanced/ccw-session/sun/moon/parallel")
        assert r.status_code == 400


class TestCatalogues:
    """Contract tests for static CGP reference catalogues, immutability, and OpenAPI."""

    def test_ccw_frequencies(self, client: TestClient) -> None:
        """The CCW frequency table lists all presets with expected frequencies."""
        body = client.get("/api/v2/cgp-enhanced/ccw-frequencies").json()
        assert "deep_meditation" in body
        assert body["balancing"]["hz"] == 10.0

    def test_aspect_properties(self, client: TestClient) -> None:
        """The aspect-properties catalogue includes angles and keyword lists."""
        body = client.get("/api/v2/cgp-enhanced/aspect-properties").json()
        assert body["conjunction"]["angle"] == 0
        assert body["trine"]["angle"] == 120
        assert "keywords" in body["square"]

    def test_planet_meanings(self, client: TestClient) -> None:
        """The planet-meanings catalogue covers all ten supported bodies."""
        body = client.get("/api/v2/cgp-enhanced/planet-meanings").json()
        assert body["sun"]["domain"] == "core self"
        assert body["pluto"]["transit_speed"] == "very_slow"
        assert len(body) == 10

    def test_catalogue_helpers_return_detached_deep_copies(self) -> None:
        """Mutating nested collections on returned catalogue snapshots leaves store intact."""
        mercury = cgp_enhanced.get_retrograde_info("mercury")
        mercury["common_themes"].clear()
        assert cgp_enhanced.get_retrograde_info("mercury")["common_themes"]

        retrogrades = cgp_enhanced.get_all_retrograde_info()
        retrogrades["retrogrades"]["mercury"]["common_themes"].clear()
        assert cgp_enhanced.get_all_retrograde_info()["retrogrades"]["mercury"]["common_themes"]

        aspects = cgp_enhanced.get_aspect_properties()
        aspects["conjunction"]["keywords"].clear()
        assert cgp_enhanced.get_aspect_properties()["conjunction"]["keywords"]

        planets = cgp_enhanced.get_planet_meanings()
        planets["sun"]["keywords"].clear()
        assert cgp_enhanced.get_planet_meanings()["sun"]["keywords"]

        freqs = cgp_enhanced.get_all_ccw_frequencies()
        freqs["balancing"]["hz"] = -1.0
        assert cgp_enhanced.get_all_ccw_frequencies()["balancing"]["hz"] == 10.0

    def test_openapi_publishes_strict_daily_forecast_schema(self) -> None:
        """The CGP enhanced router OpenAPI schema forbids extra fields on DailyForecastRequest."""
        schema_app = FastAPI()
        schema_app.include_router(cgp_enhanced.router)
        forecast_schema = schema_app.openapi()["components"]["schemas"]["DailyForecastRequest"]
        assert forecast_schema["additionalProperties"] is False
