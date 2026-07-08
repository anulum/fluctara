# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Analytics Routes
"""Route-level tests for /api/v1/analytics — ORM-backed endpoints."""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_record_session(client: TestClient) -> None:
    r = client.post(
        "/api/v1/analytics/sessions/record",
        json={
            "user_id": "u1",
            "protocol_type": "focus",
            "duration_seconds": 1800,
            "completed": True,
        },
    )
    assert r.status_code == 200
    assert r.json()["recorded"] is True


def test_get_metrics(client: TestClient) -> None:
    # Seed a session so in-memory backends return non-zero data.
    # The v1 ORM backend may NOT reflect the seed in CI (no DB) —
    # so we only assert the response structure, not data presence.
    client.post(
        "/api/v1/analytics/sessions/record",
        json={
            "user_id": "u1",
            "protocol_type": "focus",
            "duration_seconds": 600,
            "completed": True,
        },
    )
    r = client.get("/api/v1/analytics/metrics")
    assert r.status_code == 200
    data = r.json()
    assert "total_sessions" in data


def test_get_metrics_structure(client: TestClient) -> None:
    r = client.get("/api/v1/analytics/metrics")
    assert r.status_code == 200
    assert "total_sessions" in r.json()


def test_get_history(client: TestClient) -> None:
    r = client.get("/api/v1/analytics/history")
    assert r.status_code == 200
    assert "sessions" in r.json()


def test_get_trends(client: TestClient) -> None:
    r = client.get("/api/v1/analytics/trends")
    assert r.status_code == 200
    assert "direction" in r.json()


def test_create_goal(client: TestClient) -> None:
    r = client.post(
        "/api/v1/analytics/goals",
        json={
            "user_id": "u1",
            "goal_type": "focus",
            "target_value": 10.0,
        },
    )
    assert r.status_code == 200
    assert r.json()["goal_type"] == "focus"


def test_get_goals(client: TestClient) -> None:
    r = client.get("/api/v1/analytics/goals")
    assert r.status_code == 200
    assert "goals" in r.json()


def test_get_insights(client: TestClient) -> None:
    r = client.get("/api/v1/analytics/insights")
    assert r.status_code == 200
    assert "insights" in r.json()


def test_goal_ignores_body_user_id(client: TestClient) -> None:
    # A user_id in the body cannot redirect the goal to another account: it is
    # created for the token's user (test_user) and shows up in their own goals.
    r = client.post(
        "/api/v1/analytics/goals",
        json={"user_id": "attacker", "goal_type": "sleep_quality", "target_value": 5.0},
    )
    assert r.status_code == 200
    goals = client.get("/api/v1/analytics/goals").json()["goals"]
    assert any(g["goal_type"] == "sleep_quality" for g in goals)


def test_cross_user_read_path_aliases_are_token_scoped(client: TestClient) -> None:
    # The /{user_id} variants survive for the legacy SvelteKit client, but the
    # path id is ignored: each caller only ever sees their own analytics, so the
    # previous read-leak (any authed user reading another account's
    # metrics/trends/goals/insights) is closed.
    own_metrics = client.get("/api/v1/analytics/metrics").json()
    via_path = client.get("/api/v1/analytics/metrics/someone_else")
    assert via_path.status_code == 200
    # A path naming another account returns the token user's own metrics.
    assert via_path.json() == own_metrics

    for suffix in ("metrics", "trends", "goals", "insights"):
        r = client.get(f"/api/v1/analytics/{suffix}/someone_else")
        assert r.status_code == 200, suffix


def test_update_goal_marks_progress_and_achievement(client: TestClient) -> None:
    created = client.post(
        "/api/v1/analytics/goals",
        json={"goal_type": "focus", "target_value": 10.0},
    ).json()
    goal_id = created["goal_id"]

    r = client.patch(f"/api/v1/analytics/goals/{goal_id}", params={"current": 10.0})
    assert r.status_code == 200
    body = r.json()
    assert body["current_value"] == 10.0
    assert body["achieved"] is True


def test_update_unknown_goal_is_404(client: TestClient) -> None:
    r = client.patch("/api/v1/analytics/goals/does-not-exist", params={"current": 1.0})
    assert r.status_code == 404


def test_dismiss_unknown_insight_is_404(client: TestClient) -> None:
    # The ORM analytics surface never persists an insight (no route creates one),
    # so the only reachable dismiss outcome through the real surface is 404.
    r = client.post("/api/v1/analytics/insights/does-not-exist/dismiss")
    assert r.status_code == 404
