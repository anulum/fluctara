# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — CGM Reports Route Contract Tests
"""Route-level contract for the CGM report surface at ``/api/v1/cgm``.

Real end-to-end tests against ``create_app()`` — no mocks of the business logic;
the routes run the real ``CGMReportBuilder``. The glucose-adaptation banner and
the demo-reading stream are intentionally randomised (documented in the module
as a simulated demo, not a physical sensor), so the adaptation branch matrix is
exercised by seeding the module's ``random`` with deterministic gauss/choice
stubs — the branch logic under test is real, only the demo input is pinned.

Covers: the glucose-adaptation recommendation across all three glucose bands
(hypo / hyper / in-range) and all three trend windows (falling / stable /
rising), the demo-reading generator, the summary (with readings + the
no-readings error), the hourly profile, and the CSV export.
"""

from __future__ import annotations

import random as _random
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/cgm"


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('cgm-user', _AUTH_SECRET)}"
    return c


def _seed_adaptation(monkeypatch: pytest.MonkeyPatch, glucose: float, trend: str) -> None:
    # ``cgmreports`` does ``import random`` and calls ``random.gauss``/``random.choice``
    # on the shared module object, so patching the global ``random`` seeds the route
    # deterministically. The branch logic is real; only the simulated demo input is pinned.
    def _gauss(mu: float, sigma: float) -> float:
        return glucose

    def _choice(seq: Any) -> str:
        return trend

    monkeypatch.setattr(_random, "gauss", _gauss)
    monkeypatch.setattr(_random, "choice", _choice)


class TestAdaptation:
    def test_hypoglycaemia_falling(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _seed_adaptation(monkeypatch, glucose=55.0, trend="falling")
        body = client.get(f"{_BASE}/adaptation").json()
        assert body["severity"] == "critical"
        assert body["protocol_action"] == "pause"
        assert body["optimal_session_window"] == "post-meal 60–90 min"

    def test_hyperglycaemia_stable(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        _seed_adaptation(monkeypatch, glucose=210.0, trend="stable")
        body = client.get(f"{_BASE}/adaptation").json()
        assert body["severity"] == "warning"
        assert body["protocol_action"] == "shift_alpha"
        assert body["optimal_session_window"] == "anytime"

    def test_in_range_rising(self, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
        _seed_adaptation(monkeypatch, glucose=105.0, trend="rising")
        body = client.get(f"{_BASE}/adaptation").json()
        assert body["severity"] == "normal"
        assert body["protocol_action"] == "continue"
        assert body["optimal_session_window"] == "wait 30 min"


class TestDemoReadings:
    def test_generates_a_full_day(self, client: TestClient) -> None:
        body = client.post(f"{_BASE}/demo-readings").json()
        assert body["count"] == 24 * 4  # 15-minute cadence over 24 hours
        assert len(body["readings"]) == body["count"]
        assert all(r["device"] == "demo_cgm" for r in body["readings"])


class TestSummary:
    def test_summary_with_readings(self, client: TestClient) -> None:
        r = client.post(
            f"{_BASE}/summary",
            json={"readings": [{"value_mg_dl": 100}, {"value_mg_dl": 110}]},
        )
        assert r.status_code == 200
        body = r.json()
        assert "error" not in body
        assert isinstance(body, dict)

    def test_summary_without_readings_is_an_error(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/summary", json={"readings": []})
        assert r.status_code == 200
        assert r.json() == {"error": "No readings"}


class TestHourlyAndExport:
    def test_hourly_profile(self, client: TestClient) -> None:
        demo = client.post(f"{_BASE}/demo-readings").json()["readings"]
        r = client.post(f"{_BASE}/hourly", json={"readings": demo})
        assert r.status_code == 200
        assert isinstance(r.json(), dict)

    def test_csv_export(self, client: TestClient) -> None:
        demo = client.post(f"{_BASE}/demo-readings").json()["readings"]
        r = client.post(f"{_BASE}/export/csv", json={"readings": demo})
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/csv")
        assert r.text  # a non-empty CSV body
