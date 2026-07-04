# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGM Compat Routes Tests
"""Integration tests for the 13 cgm standalone-compat routes (Batch B)."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.cgmcompat as cgm_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    cgm_module._sessions.clear()


class TestCGMCompat:
    def test_status(self, client: TestClient) -> None:
        r = client.get("/api/v2/cgm/status")
        assert r.status_code == 200
        assert r.json()["available"] is True

    def test_connect_simulated(self, client: TestClient) -> None:
        r = client.post("/api/v2/cgm/connect/simulated")
        assert r.status_code == 200
        body = r.json()
        assert body["connected"] is True
        assert body["device_type"] == "simulated"
        assert body["readings_seeded"] > 0

    def test_current(self, client: TestClient) -> None:
        client.post("/api/v2/cgm/connect/simulated")
        r = client.get("/api/v2/cgm/current")
        assert r.status_code == 200
        body = r.json()
        assert "value_mg_dl" in body
        assert body["value_mg_dl"] > 0

    def test_readings(self, client: TestClient) -> None:
        client.post("/api/v2/cgm/connect/simulated")
        r = client.get("/api/v2/cgm/readings?limit=24")
        assert r.status_code == 200
        body = r.json()
        assert body["count"] <= 24
        assert len(body["readings"]) == body["count"]

    def test_statistics(self, client: TestClient) -> None:
        client.post("/api/v2/cgm/connect/simulated")
        r = client.get("/api/v2/cgm/statistics")
        assert r.status_code == 200
        body = r.json()
        assert body["available"] is True
        assert body["mean_mg_dl"] > 0

    def test_chart(self, client: TestClient) -> None:
        client.post("/api/v2/cgm/connect/simulated")
        r = client.get("/api/v2/cgm/chart?hours=12")
        assert r.status_code == 200
        body = r.json()
        assert body["hours"] == 12
        assert len(body["points"]) > 0

    def test_agp(self, client: TestClient) -> None:
        client.post("/api/v2/cgm/connect/simulated")
        r = client.get("/api/v2/cgm/agp")
        assert r.status_code == 200
        body = r.json()
        assert len(body["median_curve"]) == 24

    def test_overlay(self, client: TestClient) -> None:
        client.post("/api/v2/cgm/connect/simulated")
        r = client.get("/api/v2/cgm/overlay")
        assert r.status_code == 200
        assert "points" in r.json()

    def test_daily_report(self, client: TestClient) -> None:
        client.post("/api/v2/cgm/connect/simulated")
        r = client.get("/api/v2/cgm/daily-report")
        assert r.status_code == 200
        body = r.json()
        assert "time_in_range_pct" in body
        assert 0 <= body["time_in_range_pct"] <= 100

    def test_patterns(self, client: TestClient) -> None:
        client.post("/api/v2/cgm/connect/simulated")
        r = client.get("/api/v2/cgm/patterns")
        assert r.status_code == 200
        assert len(r.json()["patterns"]) >= 3

    def test_alert_acknowledge_out_of_range(self, client: TestClient) -> None:
        r = client.post("/api/v2/cgm/alerts/999/acknowledge")
        assert r.status_code == 200
        assert r.json()["acknowledged"] is False

    def test_settings_update(self, client: TestClient) -> None:
        r = client.put(
            "/api/v2/cgm/settings",
            json={"low_threshold_mg_dl": 75, "high_threshold_mg_dl": 175, "alert_volume": 0.5},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["updated"] is True
        assert body["settings"]["low_threshold_mg_dl"] == 75

    def test_disconnect(self, client: TestClient) -> None:
        client.post("/api/v2/cgm/connect/simulated")
        r = client.post("/api/v2/cgm/disconnect")
        assert r.status_code == 200
        assert r.json()["disconnected"] is True


class TestCGMEmptyState:
    """Cover the empty-readings branches by clearing the in-memory store."""

    def test_current_no_readings(self, client: TestClient) -> None:
        session = cgm_module._session_for("test_user")
        session["readings"].clear()
        # Bypass _seed_readings by patching it temporarily
        original = cgm_module._seed_readings
        cgm_module._seed_readings = lambda session, hours=24: None
        try:
            r = client.get("/api/v2/cgm/current")
            assert r.status_code == 404
        finally:
            cgm_module._seed_readings = original

    def test_statistics_empty(self, client: TestClient) -> None:
        session = cgm_module._session_for("test_user")
        session["readings"].clear()
        original = cgm_module._seed_readings
        cgm_module._seed_readings = lambda session, hours=24: None
        try:
            r = client.get("/api/v2/cgm/statistics")
            assert r.status_code == 200
            assert r.json()["available"] is False
        finally:
            cgm_module._seed_readings = original


class TestCGMAlertAcknowledge:
    """Cover the successful-acknowledge branch by injecting an alert."""

    def test_acknowledge_existing_alert(self, client: TestClient) -> None:
        session = cgm_module._session_for("test_user")
        session["alerts"].append({"id": "alert_1", "severity": "warning", "acknowledged": False})
        try:
            r = client.post(f"/api/v2/cgm/alerts/{len(session['alerts']) - 1}/acknowledge")
            assert r.status_code == 200
            body = r.json()
            assert body["acknowledged"] is True
            assert body["alert"]["acknowledged"] is True
        finally:
            session["alerts"].clear()

    def test_acknowledge_negative_index(self, client: TestClient) -> None:
        r = client.post("/api/v2/cgm/alerts/-1/acknowledge")
        assert r.status_code == 200
        assert r.json()["acknowledged"] is False
