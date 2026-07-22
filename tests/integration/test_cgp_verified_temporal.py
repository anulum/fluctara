# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test CGP verified temporal endpoints
"""Temporal CGP routes backed by the astrology and space-weather engines."""

from __future__ import annotations

import time
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from tests.unit._perf_budget import perf_budget


def _iso(dt: datetime) -> str:
    return dt.isoformat()


NATAL = datetime(2026, 4, 21, 12, 0, tzinfo=UTC)
BIRTH = datetime(1994, 6, 15, 12, 0, tzinfo=UTC)
START = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
TARGET = datetime(2026, 5, 21, 12, 0, tzinfo=UTC)


class TestNatalChart:
    @pytest.mark.parametrize("house_system", ["whole_sign", "equal"])
    def test_returns_chart_payload(self, client: TestClient, house_system: str) -> None:
        r = client.post(
            "/api/v1/cgp/temporal/natal-chart",
            json={
                "natal_datetime": _iso(NATAL),
                "latitude": 46.95,
                "longitude": 7.45,
                "house_system": house_system,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["datetime"] == _iso(NATAL)
        assert body["house_system"] == house_system
        assert len(body["houses"]) == 12
        assert isinstance(body["aspects"], list)
        assert isinstance(body["patterns"], list)
        assert isinstance(body["fixed_stars"], list)

    def test_equal_and_whole_sign_diverge(self, client: TestClient) -> None:
        whole = client.post(
            "/api/v1/cgp/temporal/natal-chart",
            json={
                "natal_datetime": _iso(NATAL),
                "latitude": 46.95,
                "longitude": 7.45,
                "house_system": "whole_sign",
            },
        ).json()
        equal = client.post(
            "/api/v1/cgp/temporal/natal-chart",
            json={
                "natal_datetime": _iso(NATAL),
                "latitude": 46.95,
                "longitude": 7.45,
                "house_system": "equal",
            },
        ).json()
        assert whole["houses"][0]["cusp"] != equal["houses"][0]["cusp"]

    def test_missing_latitude_returns_422(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/cgp/temporal/natal-chart",
            json={
                "natal_datetime": _iso(NATAL),
                "longitude": 7.45,
                "house_system": "whole_sign",
            },
        )
        assert r.status_code == 422

    def test_bad_house_system_returns_422(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/cgp/temporal/natal-chart",
            json={
                "natal_datetime": _iso(NATAL),
                "latitude": 46.95,
                "longitude": 7.45,
                "house_system": "pluto_ring",
            },
        )
        assert r.status_code == 422


class TestTransits:
    def test_returns_cross_aspects(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/cgp/temporal/transits",
            json={
                "natal_datetime": _iso(BIRTH),
                "transit_datetime": _iso(TARGET),
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["natal_datetime"] == _iso(BIRTH)
        assert body["transit_datetime"] == _iso(TARGET)
        assert isinstance(body["transits"], list)
        if body["transits"]:
            first = body["transits"][0]
            assert first["natal_body"]
            assert first["transit_body"]
            assert first["aspect_type"]
            assert first["orb"] >= 0
            assert first["strength"] >= 0

    def test_missing_target_datetime_returns_422(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/cgp/temporal/transits",
            json={"natal_datetime": _iso(BIRTH)},
        )
        assert r.status_code == 422

    def test_empty_body_returns_422(self, client: TestClient) -> None:
        r = client.post("/api/v1/cgp/temporal/transits", json={})
        assert r.status_code == 422


class TestProgressions:
    @pytest.mark.parametrize(
        ("age_years", "expected"),
        [
            (0.0, BIRTH),
            (30.0, BIRTH + timedelta(days=30)),
        ],
    )
    def test_returns_progressed_chart(
        self,
        client: TestClient,
        age_years: float,
        expected: datetime,
    ) -> None:
        r = client.post(
            "/api/v1/cgp/temporal/progressions",
            json={
                "natal_datetime": _iso(BIRTH),
                "latitude": 46.95,
                "longitude": 7.45,
                "age_years": age_years,
                "house_system": "whole_sign",
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["natal_datetime"] == _iso(BIRTH)
        assert body["progressed_datetime"] == _iso(expected)
        assert body["natal_chart"]["datetime"] == _iso(BIRTH)
        assert body["progressed_chart"]["datetime"] == _iso(expected)
        assert isinstance(body["natal_to_progressed_aspects"], list)

    def test_negative_age_returns_422(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/cgp/temporal/progressions",
            json={
                "natal_datetime": _iso(BIRTH),
                "latitude": 46.95,
                "longitude": 7.45,
                "age_years": -1.0,
                "house_system": "whole_sign",
            },
        )
        assert r.status_code == 422


class TestReturns:
    @pytest.mark.parametrize("step_hours", [6, 12])
    def test_scans_solar_and_lunar_returns(
        self,
        client: TestClient,
        step_hours: int,
    ) -> None:
        r = client.post(
            "/api/v1/cgp/temporal/returns",
            json={
                "natal_datetime": _iso(BIRTH),
                "scan_days": 366,
                "step_hours": step_hours,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["scan_days"] == 366
        assert body["step_hours"] == step_hours
        assert body["solar_return"]["body"] == "sun"
        assert body["lunar_return"]["body"] == "moon"
        assert body["solar_return"]["orb"] >= 0
        assert body["lunar_return"]["orb"] >= 0

    def test_step_hours_zero_returns_422(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/cgp/temporal/returns",
            json={
                "natal_datetime": _iso(BIRTH),
                "scan_days": 30,
                "step_hours": 0,
            },
        )
        assert r.status_code == 422


class TestFutureAspects:
    @pytest.mark.parametrize("include_minor", [True, False])
    def test_returns_future_aspect_events(
        self,
        client: TestClient,
        include_minor: bool,
    ) -> None:
        r = client.get(
            "/api/v1/cgp/temporal/future-aspects",
            params={
                "start_datetime": _iso(START),
                "horizon_days": 30,
                "step_hours": 12,
                "include_minor": str(include_minor).lower(),
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["start_datetime"] == _iso(START)
        assert body["include_minor"] is include_minor
        assert isinstance(body["events"], list)
        if body["events"]:
            first = body["events"][0]
            assert first["planet1"]
            assert first["planet2"]
            assert first["aspect_type"]
            assert first["orb"] >= 0

    def test_invalid_horizon_returns_422(self, client: TestClient) -> None:
        r = client.get(
            "/api/v1/cgp/temporal/future-aspects",
            params={
                "start_datetime": _iso(START),
                "horizon_days": 0,
                "step_hours": 12,
            },
        )
        assert r.status_code == 422


class TestSignificantDates:
    @pytest.mark.parametrize("horizon_days", [30, 60])
    def test_returns_new_and_full_moons(
        self,
        client: TestClient,
        horizon_days: int,
    ) -> None:
        r = client.get(
            "/api/v1/cgp/temporal/significant-dates",
            params={
                "start_datetime": _iso(START),
                "horizon_days": horizon_days,
                "step_hours": 6,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["horizon_days"] == horizon_days
        assert isinstance(body["events"], list)
        if body["events"]:
            for event in body["events"]:
                assert event["event"] in {"new_moon", "full_moon"}
                assert event["orb"] >= 0

    def test_invalid_step_returns_422(self, client: TestClient) -> None:
        r = client.get(
            "/api/v1/cgp/temporal/significant-dates",
            params={
                "start_datetime": _iso(START),
                "horizon_days": 30,
                "step_hours": 0,
            },
        )
        assert r.status_code == 422


class TestRealtimeSpaceWeather:
    def test_proxy_returns_snapshot(self, client: TestClient) -> None:
        r = client.get("/api/v1/cgp/realtime/space-weather")
        assert r.status_code == 200
        body = r.json()
        assert "kp" in body
        assert "solar_wind" in body
        assert "schumann" in body
        assert "recommendations" in body


class TestTemporalPipeline:
    def test_natal_to_transits_roundtrip(self, client: TestClient) -> None:
        natal = client.post(
            "/api/v1/cgp/temporal/natal-chart",
            json={
                "natal_datetime": _iso(NATAL),
                "latitude": 46.95,
                "longitude": 7.45,
                "house_system": "whole_sign",
            },
        ).json()
        transits = client.post(
            "/api/v1/cgp/temporal/transits",
            json={
                "natal_datetime": natal["datetime"],
                "transit_datetime": _iso(TARGET),
            },
        )
        assert transits.status_code == 200
        assert isinstance(transits.json()["transits"], list)

    def test_temporal_routes_finish_within_budget(self, client: TestClient) -> None:
        start = time.perf_counter()
        client.post(
            "/api/v1/cgp/temporal/natal-chart",
            json={
                "natal_datetime": _iso(NATAL),
                "latitude": 46.95,
                "longitude": 7.45,
                "house_system": "whole_sign",
            },
        )
        client.post(
            "/api/v1/cgp/temporal/returns",
            json={
                "natal_datetime": _iso(BIRTH),
                "scan_days": 366,
                "step_hours": 12,
            },
        )
        client.get(
            "/api/v1/cgp/temporal/future-aspects",
            params={
                "start_datetime": _iso(START),
                "horizon_days": 30,
                "step_hours": 12,
            },
        )
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(24.0), f"temporal routes took {elapsed:.2f}s"
