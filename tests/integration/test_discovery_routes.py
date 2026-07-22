# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Discovery Routes
"""Integration tests for /api/v1/discovery/* endpoints."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from fluctara.db.engine import init_db
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(autouse=True)
def _isolated_discovery_db(tmp_path_factory: pytest.TempPathFactory) -> Iterator[None]:
    """Bind the persistent dose/washout stores to a fresh per-test SQLite file.

    The discovery routes persist through the global ``get_db`` engine; without
    isolation ``test_dose_add_and_get`` reads the shared ``./fluctara.db`` and
    its session count accumulates across repeated local runs. A per-test tmp
    database keeps each test deterministic; the default engine is restored
    afterwards so no other module inherits this one.
    """
    db_path = tmp_path_factory.mktemp("discovery-db") / "discovery.sqlite"
    init_db(f"sqlite:///{db_path}")
    try:
        yield
    finally:
        init_db()


def _client() -> TestClient:
    os.environ["FLUCTARA_DEV_MODE"] = "1"
    app = create_app()
    c = TestClient(app)
    tok = create_token("test-user", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {tok}"
    return c


# --- Readiness endpoint ---


def test_readiness_returns_score() -> None:
    c = _client()
    r = c.post(
        "/api/v1/discovery/readiness",
        json={
            "prior_sleep_quality": 80,
            "pre_hrv_rmssd": 40,
            "chronotype_alignment": 0.9,
            "estimated_stress": 0.2,
            "days_since_last_session": 2.0,
            "total_session_count": 20,
            "hour_of_day": 10,
        },
    )
    assert r.status_code == 200
    data = r.json()
    assert "readiness_score" in data
    assert 0 <= data["readiness_score"] <= 100
    assert "recommendation" in data


def test_readiness_defaults() -> None:
    c = _client()
    r = c.post("/api/v1/discovery/readiness", json={})
    assert r.status_code == 200
    assert "readiness_score" in r.json()


# --- Reproducibility endpoint ---


def test_reproducibility() -> None:
    c = _client()
    r = c.post(
        "/api/v1/discovery/reproducibility",
        json={"evs_scores": [70, 72, 68, 71, 69]},
    )
    assert r.status_code == 200
    data = r.json()
    assert "coefficient" in data
    assert data["coefficient"] > 0.8
    assert data["level"] == "excellent"
    assert data["should_rotate"] is False


def test_reproducibility_low() -> None:
    c = _client()
    r = c.post(
        "/api/v1/discovery/reproducibility",
        json={"evs_scores": [20, 80, 15, 85, 30]},
    )
    assert r.status_code == 200
    assert r.json()["should_rotate"] is True


# --- Polyvagal endpoint ---


def test_polyvagal_sympathetic() -> None:
    c = _client()
    r = c.post(
        "/api/v1/discovery/polyvagal",
        json={"rmssd_ms": 15, "hf_power": 0.05, "respiratory_rate": 20},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["state"] == "sympathetic"
    assert data["recommended_protocol"] == "coherence_breathing"


def test_polyvagal_ventral() -> None:
    c = _client()
    r = c.post(
        "/api/v1/discovery/polyvagal",
        json={"rmssd_ms": 50, "hf_power": 0.3, "respiratory_rate": 14},
    )
    assert r.status_code == 200
    assert r.json()["state"] == "ventral_vagal"


# --- Dose-response endpoints ---


def test_dose_add_and_get() -> None:
    c = _client()
    r = c.post(
        "/api/v1/discovery/dose",
        json={"evs_score": 70, "duration_min": 30},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["session_count"] == 1
    assert data["cumulative_dose"] > 0

    r2 = c.get("/api/v1/discovery/dose")
    assert r2.status_code == 200
    assert r2.json()["session_count"] == 1


def test_dose_optimal_timing() -> None:
    c = _client()
    c.post("/api/v1/discovery/dose", json={"evs_score": 60, "duration_min": 20})
    r = c.get("/api/v1/discovery/dose/optimal-timing")
    assert r.status_code == 200
    assert r.json()["optimal_next_session_hours"] > 0


# --- Washout endpoints ---


def test_washout_flow() -> None:
    c = _client()
    r = c.post("/api/v1/discovery/washout/peak?peak_evs=80")
    assert r.status_code == 200

    r = c.post(
        "/api/v1/discovery/washout/baseline",
        json={"measured_effect": 60, "hours_since_session": 2},
    )
    assert r.status_code == 200

    r = c.post(
        "/api/v1/discovery/washout/baseline",
        json={"measured_effect": 40, "hours_since_session": 6},
    )
    assert r.status_code == 200

    r = c.get("/api/v1/discovery/washout/remaining?hours_since=12")
    assert r.status_code == 200
    assert "effect_remaining" in r.json()


# --- Discovery insights ---


def test_insights_empty_user() -> None:
    c = _client()
    r = c.get("/api/v1/discovery/insights")
    assert r.status_code == 200
    insights = r.json()["insights"]
    assert len(insights) >= 1
    assert insights[0]["dimension"] == "insufficient_data"


def test_insights_reuses_lazily_built_engine() -> None:
    # A second request must return the cached InsightMiner rather than
    # rebuilding it — exercises the lazy singleton cache-hit path.
    c = _client()
    first = c.get("/api/v1/discovery/insights")
    second = c.get("/api/v1/discovery/insights")
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
