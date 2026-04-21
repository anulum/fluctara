# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Analytics Charts Module Tests
"""Integration tests for the analytics charts compatibility router."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any


def _session_payload(user_id: str = "dash_user") -> dict[str, Any]:
    now = datetime.now(UTC).isoformat()
    return {
        "user_id": user_id,
        "protocol_type": "instant_calm",
        "duration_seconds": 1200,
        "completed": True,
        "pre_rating": 4,
        "post_rating": 7,
        "biometrics": {"hrv": 55, "resting_hr": 65, "stress": 40},
        "tags": ["chart", "dashboard"],
        "protocol_id": "dash_proto",
        "started_at": now,
    }


def test_generate_chart_data(client: Any) -> None:
    client.post("/api/v1/analytics/sessions/record", json=_session_payload())
    resp = client.post(
        "/api/v1/analytics/charts",
        json={
            "user_id": "dash_user",
            "chart_type": "line",
            "metric": "session_count",
            "time_range": "month",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["chart_type"] == "line"
    assert body["datasets"][0]["label"] == "session_count"
    assert len(body["labels"]) >= 1


def test_charts_available(client: Any) -> None:
    resp = client.get("/api/v1/analytics/charts/available")
    assert resp.status_code == 200
    body = resp.json()
    assert "line" in body["chart_types"]
    assert "session_count" in body["metrics"]


def test_user_aliases(client: Any) -> None:
    client.post("/api/v1/analytics/sessions/record", json=_session_payload())
    metrics = client.get("/api/v1/analytics/users/dash_user/metrics")
    goals = client.get("/api/v1/analytics/users/dash_user/goals")
    sessions = client.get("/api/v1/analytics/users/dash_user/sessions")
    stats = client.get("/api/v1/analytics/users/dash_user/statistics")
    freq = client.get("/api/v1/analytics/users/dash_user/frequency-distribution")

    assert metrics.status_code == 200
    assert goals.status_code == 200
    assert sessions.status_code == 200
    assert stats.status_code == 200
    assert freq.status_code == 200
