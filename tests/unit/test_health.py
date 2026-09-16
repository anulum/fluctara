# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Health
"""Tests for the /health endpoint (expanded with subsystem checks)."""

from __future__ import annotations

from typing import Any

import pytest

import fluctara.db.engine as engine_module
from fluctara.ops.service_health import service_health, service_health_report, uptime_seconds


def test_health_returns_ok(client: Any) -> None:
    resp = client.get("/health")
    assert resp.status_code == 200
    data = resp.json()
    assert "status" in data
    assert "version" in data


def test_health_has_api_field(client: Any) -> None:
    resp = client.get("/health")
    data = resp.json()
    assert data.get("api") == "ok"


def test_health_has_database_field(client: Any) -> None:
    resp = client.get("/health")
    data = resp.json()
    assert "database" in data


def test_health_is_degraded_when_the_database_cannot_be_reached(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def _no_engine() -> Any:
        raise RuntimeError("no database configured")

    monkeypatch.setattr(engine_module, "get_engine", _no_engine)
    checks = service_health()
    assert checks["database"] == "unavailable"
    assert checks["status"] == "degraded"
    assert checks["api"] == "ok"


def test_health_report_adds_the_observation_time_and_uptime() -> None:
    report = service_health_report()
    assert report["timestamp"]
    assert report["uptime_seconds"] >= 0
    assert report["uptime_seconds"] <= uptime_seconds()
