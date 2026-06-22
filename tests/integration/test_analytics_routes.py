# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Analytics Routes
"""Route-level tests for /api/v1/analytics — ORM-backed endpoints."""

from __future__ import annotations


def test_record_session(client):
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


def test_get_metrics(client):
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


def test_get_metrics_structure(client):
    r = client.get("/api/v1/analytics/metrics")
    assert r.status_code == 200
    assert "total_sessions" in r.json()


def test_get_history(client):
    r = client.get("/api/v1/analytics/history")
    assert r.status_code == 200
    assert "sessions" in r.json()


def test_get_trends(client):
    r = client.get("/api/v1/analytics/trends")
    assert r.status_code == 200
    assert "direction" in r.json()


def test_create_goal(client):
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


def test_get_goals(client):
    r = client.get("/api/v1/analytics/goals")
    assert r.status_code == 200
    assert "goals" in r.json()


def test_get_insights(client):
    r = client.get("/api/v1/analytics/insights")
    assert r.status_code == 200
    assert "insights" in r.json()


def test_goal_ignores_body_user_id(client):
    # A user_id in the body cannot redirect the goal to another account: it is
    # created for the token's user (test_user) and shows up in their own goals.
    r = client.post(
        "/api/v1/analytics/goals",
        json={"user_id": "attacker", "goal_type": "sleep_quality", "target_value": 5.0},
    )
    assert r.status_code == 200
    goals = client.get("/api/v1/analytics/goals").json()["goals"]
    assert any(g["goal_type"] == "sleep_quality" for g in goals)


def test_cross_user_read_leak_routes_removed(client):
    # The dedicated /{user_id} read-leak variants (any authed user could read
    # another account's metrics/trends/goals/insights) are gone; only the
    # token-scoped routes remain.
    assert client.get("/api/v1/analytics/metrics/someone_else").status_code == 404
    assert client.get("/api/v1/analytics/trends/someone_else").status_code == 404
    assert client.get("/api/v1/analytics/insights/someone_else").status_code == 404
