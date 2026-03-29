# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Integration tests for /api/v1/discovery/* endpoints."""

from __future__ import annotations

import os

from fastapi.testclient import TestClient

from fluctara.server import create_app


def _client() -> TestClient:
    os.environ["FLUCTARA_AUTH_SECRET"] = "test-secret"
    os.environ["FLUCTARA_DEV_MODE"] = "1"
    from fluctara.platform.auth import create_token

    app = create_app()
    c = TestClient(app)
    tok = create_token("test-user", "test-secret")
    c.headers["Authorization"] = f"Bearer {tok}"
    return c


# --- Readiness endpoint ---


def test_readiness_returns_score():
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


def test_readiness_defaults():
    c = _client()
    r = c.post("/api/v1/discovery/readiness", json={})
    assert r.status_code == 200
    assert "readiness_score" in r.json()


# --- Reproducibility endpoint ---


def test_reproducibility():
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


def test_reproducibility_low():
    c = _client()
    r = c.post(
        "/api/v1/discovery/reproducibility",
        json={"evs_scores": [20, 80, 15, 85, 30]},
    )
    assert r.status_code == 200
    assert r.json()["should_rotate"] is True


# --- Polyvagal endpoint ---


def test_polyvagal_sympathetic():
    c = _client()
    r = c.post(
        "/api/v1/discovery/polyvagal",
        json={"rmssd_ms": 15, "hf_power": 0.05, "respiratory_rate": 20},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["state"] == "sympathetic"
    assert data["recommended_protocol"] == "coherence_breathing"


def test_polyvagal_ventral():
    c = _client()
    r = c.post(
        "/api/v1/discovery/polyvagal",
        json={"rmssd_ms": 50, "hf_power": 0.3, "respiratory_rate": 14},
    )
    assert r.status_code == 200
    assert r.json()["state"] == "ventral_vagal"


# --- Dose-response endpoints ---


def test_dose_add_and_get():
    c = _client()
    r = c.post(
        "/api/v1/discovery/dose/u1",
        json={"evs_score": 70, "duration_min": 30},
    )
    assert r.status_code == 200
    data = r.json()
    assert data["session_count"] == 1
    assert data["cumulative_dose"] > 0

    r2 = c.get("/api/v1/discovery/dose/u1")
    assert r2.status_code == 200
    assert r2.json()["session_count"] == 1


def test_dose_optimal_timing():
    c = _client()
    c.post("/api/v1/discovery/dose/u2", json={"evs_score": 60, "duration_min": 20})
    r = c.get("/api/v1/discovery/dose/u2/optimal-timing")
    assert r.status_code == 200
    assert r.json()["optimal_next_session_hours"] > 0


# --- Washout endpoints ---


def test_washout_flow():
    c = _client()
    r = c.post("/api/v1/discovery/washout/u1/peak?peak_evs=80")
    assert r.status_code == 200

    r = c.post(
        "/api/v1/discovery/washout/u1/baseline",
        json={"measured_effect": 60, "hours_since_session": 2},
    )
    assert r.status_code == 200

    r = c.post(
        "/api/v1/discovery/washout/u1/baseline",
        json={"measured_effect": 40, "hours_since_session": 6},
    )
    assert r.status_code == 200

    r = c.get("/api/v1/discovery/washout/u1/remaining?hours_since=12")
    assert r.status_code == 200
    assert "effect_remaining" in r.json()


# --- Discovery insights ---


def test_insights_empty_user():
    c = _client()
    r = c.get("/api/v1/discovery/insights/unknown_user")
    assert r.status_code == 200
    insights = r.json()["insights"]
    assert len(insights) >= 1
    assert insights[0]["dimension"] == "insufficient_data"
