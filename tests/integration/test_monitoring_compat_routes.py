# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Monitoring Compat Routes Tests
"""Integration tests for the /api/v2/monitoring/* operator routes."""

from __future__ import annotations

from types import SimpleNamespace
from typing import cast

import pytest
from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from fluctara.api.v1.monitoringcompat import get_metrics
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(autouse=True)
def _operator_env(monkeypatch: pytest.MonkeyPatch) -> None:
    # ``test_user`` (the operator client's identity) holds the operator role;
    # the middleware reads this allowlist fresh per request.
    monkeypatch.setenv("FLUCTARA_OPERATOR_USERS", "test_user")


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(scope="module")
def non_operator() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('civilian', _AUTH_SECRET)}"
    return c


@pytest.fixture
def metrics_client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    """Return a client whose application records HTTP metrics into a real registry."""
    monkeypatch.setenv("FLUCTARA_METRICS_ENABLED", "1")
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


class TestHealth:
    def test_health_reports_the_measured_service_state(self, client: TestClient) -> None:
        from fluctara import __version__

        r = client.get("/api/v2/monitoring/health")
        assert r.status_code == 200
        body = r.json()
        assert body["api"] == "ok"
        assert body["version"] == __version__
        assert body["database"] in {"ok", "unavailable"}
        assert body["status"] == ("ok" if body["database"] == "ok" else "degraded")
        assert body["uptime_seconds"] >= 0
        assert "timestamp" in body

    def test_health_matches_the_public_health_route(self, client: TestClient) -> None:
        public = client.get("/health").json()
        monitoring = client.get("/api/v2/monitoring/health").json()
        assert {k: monitoring[k] for k in public} == public

    def test_health_open_to_non_operator(self, non_operator: TestClient) -> None:
        assert non_operator.get("/api/v2/monitoring/health").status_code == 200


class TestOperatorGate:
    def test_metrics_requires_operator(self, non_operator: TestClient) -> None:
        r = non_operator.get("/api/v2/monitoring/metrics")
        assert r.status_code == 403
        assert r.json()["detail"] == "Operator role required"

    def test_logs_requires_operator(self, non_operator: TestClient) -> None:
        r = non_operator.get("/api/v2/monitoring/logs")
        assert r.status_code == 403
        assert r.json()["detail"] == "Operator role required"

    def test_metrics_unauthenticated_is_401(self) -> None:
        anon = TestClient(create_app())
        assert anon.get("/api/v2/monitoring/metrics").status_code == 401


class TestMetrics:
    def test_metrics_refuse_when_nothing_records_them(self, client: TestClient) -> None:
        r = client.get("/api/v2/monitoring/metrics")
        assert r.status_code == 501
        detail = r.json()["detail"]
        assert detail["detail"] == "request metrics are not recorded"
        assert "FLUCTARA_METRICS_ENABLED=1" in detail["requirement"]

    def test_metrics_count_the_requests_the_middleware_saw(
        self, metrics_client: TestClient
    ) -> None:
        before = metrics_client.get("/api/v2/monitoring/metrics")
        assert before.status_code == 200
        first = before.json()
        assert first["source"] == "prometheus_registry"
        metrics_client.get("/api/v2/monitoring/health")
        metrics_client.get("/api/v2/monitoring/health")
        after = metrics_client.get("/api/v2/monitoring/metrics").json()
        assert after["total_requests"] >= first["total_requests"] + 2
        assert after["server_errors"] == 0
        assert after["server_error_rate_percent"] == 0.0
        assert after["mean_response_time_ms"] >= 0.0
        assert after["uptime_seconds"] >= 0.0

    def test_an_untouched_registry_reports_no_rate_and_no_mean(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # A registry that has observed nothing yet must not answer with a rate of zero.
        monkeypatch.setenv("FLUCTARA_METRICS_ENABLED", "1")
        app = create_app()
        body = get_metrics(cast(Request, SimpleNamespace(app=app)), _operator="test_user")
        assert body["total_requests"] == 0
        assert body["server_error_rate_percent"] is None
        assert body["mean_response_time_ms"] is None

    def test_server_errors_are_counted_and_rated(self, metrics_client: TestClient) -> None:
        metrics_client.get("/api/v2/monitoring/metrics")
        app = metrics_client.app
        assert isinstance(app, FastAPI)
        registry = app.state.metrics
        registry.observe(method="GET", route="/boom", status=500, duration_s=0.25)
        body = metrics_client.get("/api/v2/monitoring/metrics").json()
        assert body["server_errors"] == 1
        assert body["server_error_rate_percent"] > 0.0
        assert body["mean_response_time_ms"] > 0.0


class TestLogs:
    def test_logs_refuse_and_name_where_the_records_are(self, client: TestClient) -> None:
        r = client.get("/api/v2/monitoring/logs")
        assert r.status_code == 501
        detail = r.json()["detail"]
        assert detail["detail"] == "request logs are not queryable here"
        assert "access log" in detail["records"]
