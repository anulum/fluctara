# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGM Compat Routes Tests
"""Integration tests for the 13 CGM standalone-compat routes.

Only a simulated stream exists: it starts with ``connect/simulated``, every view of it is
labelled, and without it the views report no readings. Pattern detection is 501.
"""

from __future__ import annotations

import time
from datetime import UTC, datetime
from statistics import median, quantiles

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.cgmcompat as cgm_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Return a client authenticated as ``test_user``."""
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    """Start every test without sessions."""
    cgm_module._sessions.clear()


class TestSimulatedStream:
    """Views of a connected simulated stream are computed from it and labelled."""

    def test_status_before_and_after_connecting(self, client: TestClient) -> None:
        """Status reports no sensor integration and the simulated connection."""
        before = client.get("/api/v2/cgm/status").json()
        assert before["available"] is True
        assert before["connected"] is False
        assert before["reading_count"] == 0
        assert before["sensor_integration"] == "not_integrated"
        client.post("/api/v2/cgm/connect/simulated")
        after = client.get("/api/v2/cgm/status").json()
        assert after["device_type"] == "simulated"
        assert after["reading_count"] == 288

    def test_connect_simulated_seeds_once(self, client: TestClient) -> None:
        """Connecting seeds 24 hours of labelled readings and a reconnect keeps them."""
        body = client.post("/api/v2/cgm/connect/simulated").json()
        assert body == {"connected": True, "device_type": "simulated", "readings_seeded": 288}
        first = cgm_module._sessions["test_user"]["readings"]
        assert all(r["simulated"] is True for r in first)
        client.post("/api/v2/cgm/connect/simulated")
        assert cgm_module._sessions["test_user"]["readings"] is first

    def test_current_and_readings(self, client: TestClient) -> None:
        """The latest reading and a limited list come from the stream."""
        client.post("/api/v2/cgm/connect/simulated")
        stream = cgm_module._sessions["test_user"]["readings"]
        current = client.get("/api/v2/cgm/current").json()
        assert current == {
            "timestamp": stream[-1]["timestamp"],
            "value_mg_dl": stream[-1]["value_mg_dl"],
            "simulated": True,
        }
        listed = client.get("/api/v2/cgm/readings?limit=24").json()
        assert listed["count"] == 24
        assert listed["readings"] == stream[-24:]

    def test_readings_limit_is_validated(self, client: TestClient) -> None:
        """A zero or negative limit is 422."""
        assert client.get("/api/v2/cgm/readings?limit=0").status_code == 422
        assert client.get("/api/v2/cgm/readings?limit=-5").status_code == 422

    def test_statistics_use_the_glucose_management_indicator(self, client: TestClient) -> None:
        """Statistics report the GMI of the stream's mean."""
        client.post("/api/v2/cgm/connect/simulated")
        values = [r["value_mg_dl"] for r in cgm_module._sessions["test_user"]["readings"]]
        body = client.get("/api/v2/cgm/statistics").json()
        mean = sum(values) / len(values)
        assert body["mean_mg_dl"] == round(mean, 2)
        assert body["gmi_percent"] == round(3.31 + 0.02392 * mean, 2)
        assert body["samples"] == 288
        assert body["simulated"] is True
        assert "estimated_a1c" not in body

    def test_chart_filters_by_hours(self, client: TestClient) -> None:
        """A 12-hour chart holds only readings from the last 12 hours."""
        client.post("/api/v2/cgm/connect/simulated")
        asked = time.time()
        body = client.get("/api/v2/cgm/chart?hours=12").json()
        assert body["hours"] == 12
        assert body["simulated"] is True
        assert 140 <= len(body["points"]) <= 145
        assert min(p["t"] for p in body["points"]) >= asked - 12 * 3600 - 5

    def test_agp_is_computed_from_the_readings(self, client: TestClient) -> None:
        """Each hour's median and quartiles are those of that hour's readings."""
        client.post("/api/v2/cgm/connect/simulated")
        readings = cgm_module._sessions["test_user"]["readings"]
        body = client.get("/api/v2/cgm/agp").json()
        hour = time.gmtime(readings[-1]["timestamp"]).tm_hour
        values = [r["value_mg_dl"] for r in readings if time.gmtime(r["timestamp"]).tm_hour == hour]
        q1, _, q3 = quantiles(values, n=4, method="inclusive")
        assert body["median_curve"][hour] == round(median(values), 2)
        assert body["p25_curve"][hour] == round(q1, 2)
        assert body["p75_curve"][hour] == round(q3, 2)
        assert body["sample_count"] == 288
        assert body["agp_window_days"] == round(287 * 300 / 86400.0, 2)
        assert body["time_zone"] == "UTC"
        assert body["simulated"] is True

    def test_agp_groups_readings_by_local_hour_across_daylight_saving(
        self, client: TestClient
    ) -> None:
        """In Europe/Zurich a 07:30 UTC reading is hour 8 in winter and hour 9 in summer."""
        winter = datetime(2026, 1, 15, 7, 30, tzinfo=UTC).timestamp()
        summer = datetime(2026, 7, 15, 7, 30, tzinfo=UTC).timestamp()
        session = cgm_module._session_for("test_user")
        session["readings"] = [
            {"timestamp": winter, "value_mg_dl": 100.0, "simulated": True},
            {"timestamp": summer, "value_mg_dl": 140.0, "simulated": True},
        ]
        local = client.get("/api/v2/cgm/agp", params={"tz": "Europe/Zurich"}).json()
        assert local["time_zone"] == "Europe/Zurich"
        assert local["median_curve"][8] == 100.0
        assert local["median_curve"][9] == 140.0
        assert local["median_curve"][7] is None
        utc = client.get("/api/v2/cgm/agp").json()
        assert utc["median_curve"][7] == 120.0
        assert utc["median_curve"][8] is None

    @pytest.mark.parametrize("tz", ["Nowhere/City", "../etc/passwd", "", "Europe/" + "x" * 60])
    def test_agp_refuses_an_unknown_time_zone(self, client: TestClient, tz: str) -> None:
        """A time zone that is not an IANA name is refused with 422."""
        assert client.get("/api/v2/cgm/agp", params={"tz": tz}).status_code == 422

    def test_agp_hours_with_one_or_no_reading(self, client: TestClient) -> None:
        """An hour with one reading has only a median; an hour with none is null."""
        session = cgm_module._session_for("test_user")
        session["readings"] = [{"timestamp": 3 * 3600.0, "value_mg_dl": 99.0, "simulated": True}]
        body = client.get("/api/v2/cgm/agp").json()
        assert body["median_curve"][3] == 99.0
        assert body["p25_curve"][3] is None
        assert body["median_curve"][4] is None
        assert body["agp_window_days"] == 0.0

    def test_overlay_and_daily_report(self, client: TestClient) -> None:
        """The overlay holds the last hour and the report counts the last day."""
        client.post("/api/v2/cgm/connect/simulated")
        values = [r["value_mg_dl"] for r in cgm_module._sessions["test_user"]["readings"]]
        overlay = client.get("/api/v2/cgm/overlay").json()
        assert len(overlay["points"]) == 12
        assert overlay["simulated"] is True
        report = client.get("/api/v2/cgm/daily-report").json()
        in_range = sum(1 for v in values if 70 <= v <= 180)
        assert report["samples"] == 288
        assert report["time_in_range_pct"] == round(100.0 * in_range / 288, 1)
        assert report["simulated"] is True
        assert "date" not in report

    def test_daily_report_names_the_window_of_the_readings_it_used(
        self, client: TestClient
    ) -> None:
        """With more than 288 readings the window starts at the 288th from last, in UTC."""
        start = datetime(2026, 9, 1, 0, 0, tzinfo=UTC).timestamp()
        session = cgm_module._session_for("test_user")
        session["readings"] = [
            {"timestamp": start + i * 300, "value_mg_dl": 100.0 + i % 3, "simulated": True}
            for i in range(300)
        ]
        report = client.get("/api/v2/cgm/daily-report").json()
        assert report["samples"] == 288
        assert report["window_start"] == "2026-09-01T01:00:00+00:00"
        assert report["window_end"] == "2026-09-02T00:55:00+00:00"

    def test_patterns_are_not_implemented(self, client: TestClient) -> None:
        """Pattern detection answers 501 instead of fixed findings."""
        client.post("/api/v2/cgm/connect/simulated")
        r = client.get("/api/v2/cgm/patterns")
        assert r.status_code == 501
        assert r.json() == {"detail": "Glucose pattern detection is not implemented."}

    def test_disconnect_discards_the_stream(self, client: TestClient) -> None:
        """After disconnecting, no readings remain."""
        client.post("/api/v2/cgm/connect/simulated")
        assert client.post("/api/v2/cgm/disconnect").json() == {"disconnected": True}
        assert client.get("/api/v2/cgm/current").status_code == 404
        assert client.get("/api/v2/cgm/status").json()["reading_count"] == 0

    def test_settings_update(self, client: TestClient) -> None:
        """Thresholds and volume are replaced, and account erasure clears process memory."""
        r = client.put(
            "/api/v2/cgm/settings",
            json={"low_threshold_mg_dl": 75, "high_threshold_mg_dl": 175, "alert_volume": 0.5},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["updated"] is True
        assert body["settings"]["low_threshold_mg_dl"] == 75
        assert cgm_module.erase_user_data("erase_absent_cgm") == 0
        assert cgm_module.erase_user_data("test_user") == 1
        assert "test_user" not in cgm_module._sessions
        assert cgm_module.erase_user_data("test_user") == 0


class TestWithoutAStream:
    """Without connecting, no reading is invented."""

    def test_views_report_no_readings(self, client: TestClient) -> None:
        """Current is 404 and every other view is empty and unlabelled."""
        assert client.get("/api/v2/cgm/current").status_code == 404
        assert client.get("/api/v2/cgm/readings").json() == {"readings": [], "count": 0}
        assert client.get("/api/v2/cgm/statistics").json() == {"available": False}
        chart = client.get("/api/v2/cgm/chart").json()
        assert chart == {"hours": 24, "points": [], "simulated": False}
        agp = client.get("/api/v2/cgm/agp").json()
        assert agp["median_curve"] == [None] * 24
        assert agp["sample_count"] == 0
        assert agp["simulated"] is False
        assert client.get("/api/v2/cgm/overlay").json()["points"] == []
        report = client.get("/api/v2/cgm/daily-report").json()
        assert report["samples"] == 0
        assert report["window_start"] is None
        assert report["window_end"] is None
        assert report["time_in_range_pct"] is None
        assert report["simulated"] is False


class TestCGMAlertAcknowledge:
    """Alert acknowledgement against the caller's own alert list."""

    def test_acknowledge_existing_alert(self, client: TestClient) -> None:
        """An existing alert is acknowledged."""
        session = cgm_module._session_for("test_user")
        session["alerts"].append({"id": "alert_1", "severity": "warning", "acknowledged": False})
        r = client.post("/api/v2/cgm/alerts/0/acknowledge")
        assert r.status_code == 200
        body = r.json()
        assert body["acknowledged"] is True
        assert body["alert"]["acknowledged"] is True

    @pytest.mark.parametrize("index", [-1, 999])
    def test_acknowledge_out_of_range(self, client: TestClient, index: int) -> None:
        """An index outside the list is not acknowledged."""
        r = client.post(f"/api/v2/cgm/alerts/{index}/acknowledge")
        assert r.status_code == 200
        assert r.json()["acknowledged"] is False
