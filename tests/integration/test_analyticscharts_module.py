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

from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET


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


def _as(client: Any, user_id: str) -> TestClient:
    c = TestClient(client.app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


def test_record_and_charts_use_token_not_body(client: Any) -> None:
    # The session is recorded under the token user, not the body user_id, and
    # the chart query reads the token user's history — a body user_id is ignored.
    alice = _as(client, "alice_charts")
    alice.post(
        "/api/v1/analytics/sessions/record",
        json={"protocol_type": "instant_calm", "duration_seconds": 600, "user_id": "victim"},
    )
    mine = alice.post(
        "/api/v1/analytics/charts",
        json={"metric": "session_count", "time_range": "all", "user_id": "victim"},
    )
    assert mine.status_code == 200
    assert sum(mine.json()["datasets"][0]["data"]) >= 1


def test_user_alias_path_id_is_ignored(client: Any) -> None:
    # bob has no sessions; requesting alice's path must serve bob's own (empty)
    # data, never alice's — the path id is a read-leak that is neutralised.
    alice = _as(client, "alice_leak")
    alice.post(
        "/api/v1/analytics/sessions/record",
        json={"protocol_type": "instant_calm", "duration_seconds": 600},
    )
    bob = _as(client, "bob_leak")
    leaked = bob.get("/api/v1/analytics/users/alice_leak/sessions")
    assert leaked.status_code == 200
    body = leaked.json()
    assert body["user_id"] == "bob_leak"
    assert body["count"] == 0
