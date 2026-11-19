# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Monitor Compatibility Tests
"""Focused coverage for standalone-compatible continuous monitor routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.intelligence import continuous_monitor_compat


@pytest.fixture(autouse=True)
def _biometric_choice_given(monkeypatch: pytest.MonkeyPatch) -> None:
    """These tests exercise monitoring itself; the biometric choice has its own tests."""
    monkeypatch.setattr(
        "fluctara.api.v1.monitorcompat._require_biometric_choice", lambda user_id: None
    )


def test_monitor_routes_support_baselines_session_alerts_and_summary(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Baselines, a session with alerts, acknowledgement and a summary work end to end."""
    monkeypatch.setattr(continuous_monitor_compat, "_service", None)
    status = client.get("/api/v2/monitor/status")
    assert status.status_code == 200
    assert status.json()["service"] == "continuous_monitor"

    baseline = client.post(
        "/api/v2/monitor/baseline",
        json={
            "user_id": "monitor_user",
            "avg_hrv_sdnn": 40.0,
            "avg_hrv_rmssd": 32.0,
            "avg_heart_rate": 70.0,
            "avg_stress": 35.0,
            "hrv_std": 8.0,
            "hr_std": 8.0,
        },
    )
    assert baseline.status_code == 200
    assert baseline.json()["avg_hrv_sdnn"] == 40.0

    calculated = client.post(
        "/api/v2/monitor/baseline/calculate",
        json={
            "user_id": "calc_user",
            "samples": [
                {"hrv_sdnn": 45.0, "heart_rate": 68.0, "stress_level": 32.0},
                {"hrv_sdnn": 48.0, "heart_rate": 66.0, "stress_level": 28.0},
                {"hrv_sdnn": 42.0, "heart_rate": 70.0, "stress_level": 35.0},
            ],
        },
    )
    assert calculated.status_code == 200
    assert calculated.json()["sample_count"] == 3

    # The baseline owner is the bearer-token user; the path id is ignored.
    fetched_baseline = client.get("/api/v2/monitor/baseline/monitor_user")
    assert fetched_baseline.status_code == 200
    assert fetched_baseline.json()["user_id"] == "test_user"

    started = client.post(
        "/api/v2/monitor/session/start",
        json={
            "user_id": "monitor_user",
            "sources": ["apple_watch", "whoop", "manual"],
            "ccw_session_id": "ccw_session_1",
        },
    )
    assert started.status_code == 200
    session_id = started.json()["session_id"]
    assert started.json()["has_baseline"] is True

    samples = [
        {
            "source": "apple_watch",
            "hrv_sdnn": 18.0,
            "hrv_rmssd": 14.0,
            "heart_rate": 108.0,
            "stress_level": 75.0,
            "coherence": 28.0,
            "respiratory_rate": 12.0,
        },
        {
            "source": "whoop",
            "hrv_sdnn": 24.0,
            "hrv_rmssd": 19.0,
            "heart_rate": 95.0,
            "stress_level": 60.0,
            "coherence": 45.0,
            "respiratory_rate": 9.0,
        },
        {
            "source": "manual",
            "hrv_sdnn": 32.0,
            "hrv_rmssd": 26.0,
            "heart_rate": 82.0,
            "stress_level": 42.0,
            "coherence": 68.0,
            "respiratory_rate": 7.0,
        },
        {
            "source": "manual",
            "hrv_sdnn": 38.0,
            "hrv_rmssd": 30.0,
            "heart_rate": 72.0,
            "stress_level": 30.0,
            "coherence": 82.0,
            "respiratory_rate": 6.0,
        },
    ]

    first_alert_id = None
    for index, sample in enumerate(samples, start=1):
        added = client.post(f"/api/v2/monitor/session/{session_id}/sample", json=sample)
        assert added.status_code == 200
        assert added.json()["sample_count"] == index
        if first_alert_id is None and added.json()["alerts"]:
            first_alert_id = added.json()["alerts"][0]["alert_id"]

    assert first_alert_id is not None

    state = client.get(f"/api/v2/monitor/session/{session_id}/state")
    assert state.status_code == 200
    state_data = state.json()
    assert state_data["session"]["sample_count"] == 4
    assert state_data["current_metrics"]["heart_rate"] is not None
    assert state_data["trends"]["hrv"]["direction"] == "improving"
    assert state_data["trends"]["heart_rate"]["direction"] == "improving"
    assert state_data["trends"]["stress"]["direction"] == "improving"
    assert len(state_data["recent_alerts"]) >= 1

    acknowledged = client.post(
        f"/api/v2/monitor/session/{session_id}/alert/{first_alert_id}/acknowledge"
    )
    assert acknowledged.status_code == 200
    assert acknowledged.json()["acknowledged"] is True

    stopped = client.post(f"/api/v2/monitor/session/{session_id}/stop")
    assert stopped.status_code == 200
    stopped_data = stopped.json()
    assert stopped_data["state"] == "completed"
    assert stopped_data["summary"]["valid"] is True
    assert stopped_data["summary"]["effectiveness"]["rating"] in {
        "good",
        "excellent",
    }


def test_monitor_routes_refuse_undefined_or_implausible_values(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """NaN, out-of-range values and unknown sources are 422; history ignores unknown fields.

    A history value of "nan" used to become a NaN baseline, which served invalid JSON and
    derived a stress of 100 for every later sample.
    """
    monkeypatch.setattr(continuous_monitor_compat, "_service", None)
    for path, body in (
        ("/api/v2/monitor/baseline/calculate", {"samples": [{"heart_rate": "nan"}]}),
        ("/api/v2/monitor/baseline/calculate", {"samples": [{"hrv_sdnn": -1.0}]}),
        ("/api/v2/monitor/baseline", {"avg_heart_rate": 1e308}),
        ("/api/v2/monitor/session/start", {"sources": []}),
        ("/api/v2/monitor/session/start", {"sources": ["fitbit"]}),
    ):
        assert client.post(path, json=body).status_code == 422, (path, body)
    session_id = client.post("/api/v2/monitor/session/start", json={"sources": ["manual"]}).json()[
        "session_id"
    ]
    refused = client.post(f"/api/v2/monitor/session/{session_id}/sample", json={"heart_rate": 900})
    assert refused.status_code == 422
    calculated = client.post(
        "/api/v2/monitor/baseline/calculate",
        json={"samples": [{"heart_rate": 64.0, "device": "strap"}, {"heart_rate": 66.0}]},
    )
    assert calculated.status_code == 200 and calculated.json()["avg_heart_rate"] == 65.0


def test_monitor_limits_and_completed_sessions_answer_409(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A fourth active session and a sample for a completed session are 409, not 500."""
    monkeypatch.setattr(continuous_monitor_compat, "_service", None)
    started = [
        client.post("/api/v2/monitor/session/start", json={"sources": ["manual"]}).json()[
            "session_id"
        ]
        for _ in range(3)
    ]
    fourth = client.post("/api/v2/monitor/session/start", json={"sources": ["manual"]})
    assert (fourth.status_code, fourth.json()) == (
        409,
        {"detail": "at most 3 monitoring sessions may be active at once"},
    )
    assert client.post(f"/api/v2/monitor/session/{started[0]}/stop").status_code == 200
    late = client.post(f"/api/v2/monitor/session/{started[0]}/sample", json={"heart_rate": 70.0})
    assert (late.status_code, late.json()) == (
        409,
        {"detail": "a completed monitoring session accepts no samples"},
    )
    assert (
        client.get(f"/api/v2/monitor/session/{started[0]}/state").json()["session"]["sample_count"]
        == 0
    )
