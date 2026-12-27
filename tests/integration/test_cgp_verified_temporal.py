# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test CGP verified temporal endpoints
"""Temporal CGP routes backed by the astrology and space-weather engines."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

from tests.request_cost_support import request_cost
from tests.unit._perf_budget import perf_budget


def _iso(dt: datetime) -> str:
    return dt.isoformat()


NATAL = datetime(2026, 4, 21, 12, 0, tzinfo=UTC)
BIRTH = datetime(1994, 6, 15, 12, 0, tzinfo=UTC)
START = datetime(2026, 4, 1, 12, 0, tzinfo=UTC)
TARGET = datetime(2026, 5, 21, 12, 0, tzinfo=UTC)


class TestTemporalScore:
    """CGP temporal scores over a time window."""

    def test_scores_one_per_step(self, client: TestClient) -> None:
        """One score is produced per step."""
        r = client.get("/api/v1/cgp/temporal", params={"hours": 6, "step": 2})
        assert r.status_code == 200
        assert len(r.json()) == 3

    @pytest.mark.parametrize(("hours", "step"), [(0, 1), (169, 1), (24, 0), (24, 25)])
    def test_bounds_the_scan(self, client: TestClient, hours: int, step: int) -> None:
        # An unbounded scan, or a zero step that raised inside range(), used to reach the service.
        """Out-of-range hours or steps answer 422."""
        r = client.get("/api/v1/cgp/temporal", params={"hours": hours, "step": step})
        assert r.status_code == 422


class TestNatalChart:
    """Natal chart route."""

    @pytest.mark.parametrize("house_system", ["whole_sign", "equal"])
    def test_returns_chart_payload(self, client: TestClient, house_system: str) -> None:
        """A natal chart returns positions and houses for the system."""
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
        assert body["ephemeris"]["source"] in {"jpl_spk", "approximate"}

    def test_equal_and_whole_sign_diverge(self, client: TestClient) -> None:
        """Equal and whole-sign houses give different cusps."""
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
        """A chart without latitude answers 422."""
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
        """An unknown house system answers 422."""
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
    """Transit route."""

    def test_returns_cross_aspects(self, client: TestClient) -> None:
        """Transits return aspects between transit and natal positions."""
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
        """Transits without a transit moment answer 422."""
        r = client.post(
            "/api/v1/cgp/temporal/transits",
            json={"natal_datetime": _iso(BIRTH)},
        )
        assert r.status_code == 422

    def test_empty_body_returns_422(self, client: TestClient) -> None:
        """An empty transit request answers 422."""
        r = client.post("/api/v1/cgp/temporal/transits", json={})
        assert r.status_code == 422


class TestProgressions:
    """Secondary progression route."""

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
        """A progressed chart is cast for the progressed moment."""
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
        """A negative age answers 422."""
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
    """Solar and lunar return scan."""

    @pytest.mark.parametrize("step_hours", [6, 12])
    def test_scans_solar_and_lunar_returns(
        self,
        client: TestClient,
        step_hours: int,
    ) -> None:
        """Both returns are found within the scan."""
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

    def test_solar_return_is_a_year_after_birth(self, client: TestClient) -> None:
        # DE421 through Skyfield puts the 1995 solar return of this birth at 17:46:38 UT on
        # 1995-06-15. The scan used to include the birth moment itself, which matched with orb 0.
        """The solar return falls about one year after birth."""
        body = client.post(
            "/api/v1/cgp/temporal/returns",
            json={"natal_datetime": _iso(BIRTH), "scan_days": 366, "step_hours": 6},
        ).json()
        solar = body["solar_return"]
        found = datetime.fromisoformat(solar["best_datetime"])
        assert abs(found - datetime(1995, 6, 15, 17, 46, 38, tzinfo=UTC)) <= timedelta(hours=3)
        assert 0.0 < solar["orb"] < 0.2
        assert solar["ephemeris"]["source"] in {"jpl_spk", "approximate"}
        lunar = body["lunar_return"]
        assert datetime.fromisoformat(lunar["best_datetime"]) > BIRTH
        assert lunar["orb"] < 2.0

    def test_step_hours_zero_returns_422(self, client: TestClient) -> None:
        """A zero scan step answers 422."""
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
    """Future aspect events."""

    @pytest.mark.parametrize("include_minor", [True, False])
    def test_returns_future_aspect_events(
        self,
        client: TestClient,
        include_minor: bool,
    ) -> None:
        """Aspect events within the horizon are listed."""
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
        """A zero horizon answers 422."""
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
    """New and full moon dates."""

    @pytest.mark.parametrize("horizon_days", [30, 60])
    def test_returns_new_and_full_moons(
        self,
        client: TestClient,
        horizon_days: int,
    ) -> None:
        """New and full moons within the horizon are listed."""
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

    def test_finds_every_lunation_at_its_nearest_sample(self, client: TestClient) -> None:
        # Moon phases from DE421 through skyfield.almanac.moon_phases. Full moons were never
        # reported before: a full moon is a maximum of the Sun–Moon separation.
        """Each lunation is reported at the sample nearest its exact moment."""
        expected = [
            ("full_moon", datetime(2026, 4, 2, 2, 11, 58, tzinfo=UTC)),
            ("new_moon", datetime(2026, 4, 17, 11, 51, 48, tzinfo=UTC)),
            ("full_moon", datetime(2026, 5, 1, 17, 23, 11, tzinfo=UTC)),
            ("new_moon", datetime(2026, 5, 16, 20, 1, 3, tzinfo=UTC)),
            ("full_moon", datetime(2026, 5, 31, 8, 45, 12, tzinfo=UTC)),
        ]
        events = client.get(
            "/api/v1/cgp/temporal/significant-dates",
            params={"start_datetime": _iso(START), "horizon_days": 60, "step_hours": 6},
        ).json()["events"]
        assert [event["event"] for event in events] == [kind for kind, _ in expected]
        for event, (_, moment) in zip(events, expected, strict=True):
            assert abs(datetime.fromisoformat(event["datetime"]) - moment) <= timedelta(hours=3)
            assert event["orb"] <= 2.0

    def test_invalid_step_returns_422(self, client: TestClient) -> None:
        """A zero step answers 422."""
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
    """CGP space-weather proxy."""

    def test_proxy_returns_the_observation(self, client: TestClient) -> None:
        """The proxy answers with the observation shape and never a Schumann estimate."""
        r = client.get("/api/v1/cgp/realtime/space-weather")
        assert r.status_code == 200
        body = r.json()
        assert body["data_source"] in {"noaa_swpc", "unavailable"}
        assert {"kp", "solar_wind", "not_measured", "basis"} <= set(body)
        assert "schumann" not in body and "recommendations" not in body


class TestTemporalPipeline:
    """Natal chart, transits and timing budget together."""

    def test_natal_to_transits_roundtrip(self, client: TestClient) -> None:
        """A natal chart's moment feeds a transit request."""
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
        """The temporal routes answer within the processor-time budget and ask nobody else."""
        with request_cost() as cost:
            natal = client.post(
                "/api/v1/cgp/temporal/natal-chart",
                json={
                    "natal_datetime": _iso(NATAL),
                    "latitude": 46.95,
                    "longitude": 7.45,
                    "house_system": "whole_sign",
                },
            )
            returns = client.post(
                "/api/v1/cgp/temporal/returns",
                json={
                    "natal_datetime": _iso(BIRTH),
                    "scan_days": 366,
                    "step_hours": 12,
                },
            )
            aspects = client.get(
                "/api/v1/cgp/temporal/future-aspects",
                params={
                    "start_datetime": _iso(START),
                    "horizon_days": 30,
                    "step_hours": 12,
                },
            )
        assert [answer.status_code for answer in (natal, returns, aspects)] == [200, 200, 200]
        assert cost.waited_for == []
        assert cost.processor_seconds < perf_budget(24.0), (
            f"temporal routes used {cost.processor_seconds:.2f}s"
        )
