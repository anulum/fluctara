# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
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
    client.post(
        "/api/v1/analytics/sessions/record",
        json={
            "user_id": "u1",
            "duration_seconds": 600,
            "completed": True,
        },
    )
    r = client.get("/api/v1/analytics/metrics/u1")
    assert r.status_code == 200
    data = r.json()
    assert data["total_sessions"] >= 1


def test_get_metrics_empty(client):
    r = client.get("/api/v1/analytics/metrics/nobody")
    assert r.status_code == 200
    assert r.json()["total_sessions"] == 0


def test_get_history(client):
    r = client.get("/api/v1/analytics/history/u1")
    assert r.status_code == 200
    assert "sessions" in r.json()


def test_get_trends(client):
    r = client.get("/api/v1/analytics/trends/u1")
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
    r = client.get("/api/v1/analytics/goals/u1")
    assert r.status_code == 200
    assert "goals" in r.json()


def test_get_insights(client):
    r = client.get("/api/v1/analytics/insights/u1")
    assert r.status_code == 200
    assert "insights" in r.json()
