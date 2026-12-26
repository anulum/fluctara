# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Analytics Routes
"""Route-level tests for /api/v1/analytics — ORM-backed endpoints."""

from __future__ import annotations

from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET

pytestmark = pytest.mark.usefixtures("pro_members")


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

    # Chronological trend direction must match the actual progression on SQLite ORM.
    rising = _as(client, f"trend_up_{uuid4().hex[:8]}")
    for dur in (60, 120, 900, 1800):
        assert (
            rising.post(
                "/api/v1/analytics/sessions/record",
                json={"protocol_type": "focus", "duration_seconds": dur, "completed": True},
            ).status_code
            == 200
        )
    up_resp = rising.get("/api/v1/analytics/trends")
    assert up_resp.status_code == 200
    assert up_resp.json() == {"metric": "duration", "direction": "improving", "data_points": 4}

    falling = _as(client, f"trend_down_{uuid4().hex[:8]}")
    for dur in (1800, 900, 120, 60):
        assert (
            falling.post(
                "/api/v1/analytics/sessions/record",
                json={"protocol_type": "focus", "duration_seconds": dur, "completed": True},
            ).status_code
            == 200
        )
    down_resp = falling.get("/api/v1/analytics/trends")
    assert down_resp.status_code == 200
    assert down_resp.json() == {"metric": "duration", "direction": "declining", "data_points": 4}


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

    # Non-finite goal progress query values must be refused with 422.
    for bad in ("nan", "inf", "-inf"):
        bad_resp = client.patch(f"/api/v1/analytics/goals/{goal_id}", params={"current": bad})
        assert bad_resp.status_code == 422
        assert any(err["type"] == "finite_number" for err in bad_resp.json()["detail"])


def test_update_unknown_goal_is_404(client: TestClient) -> None:
    r = client.patch("/api/v1/analytics/goals/does-not-exist", params={"current": 1.0})
    assert r.status_code == 404


def test_dismiss_unknown_insight_is_404(client: TestClient) -> None:
    r = client.post("/api/v1/analytics/insights/does-not-exist/dismiss")
    assert r.status_code == 404


def _as(client: TestClient, user_id: str) -> TestClient:
    c = TestClient(client.app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


def test_insights_generate_and_dismiss_through_the_route(client: TestClient) -> None:
    # End-to-end life of an insight: five recorded sessions trigger the
    # milestone insight in the ORM engine, the caller lists it, a FOREIGN
    # caller cannot dismiss it (404, indistinguishable from nonexistent),
    # the owner dismisses it (the previously-dead success branch,
    # api/v1/analytics.py:212), and a repeat dismiss is 404.
    # uuid-fresh user: the ORM store persists across runs.
    owner = _as(client, f"insight_owner_{uuid4().hex[:8]}")
    for _ in range(5):
        r = owner.post(
            "/api/v1/analytics/sessions/record",
            json={"protocol_type": "instant_calm", "duration_seconds": 600},
        )
        assert r.status_code == 200

    insights = owner.get("/api/v1/analytics/insights").json()["insights"]
    assert len(insights) == 1
    assert insights[0]["title"] == "5 Sessions Milestone"
    insight_id = insights[0]["insight_id"]

    intruder = _as(client, f"intruder_{uuid4().hex[:8]}")
    assert intruder.post(f"/api/v1/analytics/insights/{insight_id}/dismiss").status_code == 404
    assert len(owner.get("/api/v1/analytics/insights").json()["insights"]) == 1

    r = owner.post(f"/api/v1/analytics/insights/{insight_id}/dismiss")
    assert r.status_code == 200
    assert r.json() == {"dismissed": True}
    assert owner.get("/api/v1/analytics/insights").json()["insights"] == []
    assert owner.post(f"/api/v1/analytics/insights/{insight_id}/dismiss").status_code == 404


def test_update_foreign_goal_is_404(client: TestClient) -> None:
    owner = _as(client, f"goal_owner_{uuid4().hex[:8]}")
    goal = owner.post(
        "/api/v1/analytics/goals",
        json={"goal_type": "focus", "target_value": 10.0},
    ).json()

    intruder = _as(client, f"intruder_{uuid4().hex[:8]}")
    r = intruder.patch(f"/api/v1/analytics/goals/{goal['goal_id']}", params={"current": 9.0})
    assert r.status_code == 404
    # the owner's goal is untouched
    goals = owner.get("/api/v1/analytics/goals").json()["goals"]
    assert goals[0]["current_value"] == 0.0
