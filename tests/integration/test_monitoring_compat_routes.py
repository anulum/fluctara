# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Monitoring Compat Routes Tests
"""Integration tests for the 3 /api/v2/monitoring/* compat routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.monitoringcompat as mon_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    mon_module._request_logs.clear()
    mon_module._counters["request_count"] = 0
    mon_module._counters["error_count"] = 0
    mon_module._counters["rate_limit_hits"] = 0


class TestHealth:
    def test_health_shape(self, client: TestClient) -> None:
        r = client.get("/api/v2/monitoring/health")
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "healthy"
        assert "timestamp" in body
        assert body["version"] == "1.0.0"
        assert isinstance(body["uptime_seconds"], (int, float))
        assert body["uptime_seconds"] >= 0


class TestMetrics:
    def test_metrics_shape(self, client: TestClient) -> None:
        r = client.get("/api/v2/monitoring/metrics")
        assert r.status_code == 200
        body = r.json()
        assert {
            "status",
            "timestamp",
            "uptime_seconds",
            "total_requests",
            "total_errors",
            "requests_per_minute",
            "error_rate_percent",
            "avg_response_time_ms",
            "rate_limit_hits",
            "active_users",
            "active_api_keys",
        } <= set(body.keys())

    def test_metrics_reflect_counters(self, client: TestClient) -> None:
        mon_module._counters["request_count"] = 42
        mon_module._counters["error_count"] = 3
        mon_module._counters["rate_limit_hits"] = 5
        body = client.get("/api/v2/monitoring/metrics").json()
        assert body["total_requests"] == 42
        assert body["total_errors"] == 3
        assert body["rate_limit_hits"] == 5


class TestLogs:
    def test_logs_empty(self, client: TestClient) -> None:
        body = client.get("/api/v2/monitoring/logs").json()
        assert body["total"] == 0
        assert body["logs"] == []
        assert body["offset"] == 0
        assert body["limit"] == 100

    def test_logs_pagination(self, client: TestClient) -> None:
        for i in range(10):
            mon_module._request_logs.append({"id": i, "status_code": 200 if i % 2 == 0 else 500})
        body = client.get("/api/v2/monitoring/logs", params={"limit": 3, "offset": 2}).json()
        assert body["total"] == 10
        assert len(body["logs"]) == 3
        assert body["offset"] == 2
        assert body["limit"] == 3

    def test_logs_filter_by_status(self, client: TestClient) -> None:
        for i in range(10):
            mon_module._request_logs.append({"id": i, "status_code": 200 if i % 2 == 0 else 500})
        body = client.get("/api/v2/monitoring/logs", params={"status_code": 500}).json()
        assert body["total"] == 5
        assert all(log["status_code"] == 500 for log in body["logs"])

    def test_logs_invalid_limit(self, client: TestClient) -> None:
        r = client.get("/api/v2/monitoring/logs", params={"limit": 0})
        assert r.status_code == 422

    def test_logs_invalid_offset(self, client: TestClient) -> None:
        r = client.get("/api/v2/monitoring/logs", params={"offset": -1})
        assert r.status_code == 422
