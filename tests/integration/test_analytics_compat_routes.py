# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Analytics Compat Routes Tests
"""Integration tests for the 24 /api/v3/analytics/* standalone-compat routes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.analyticscompat as analytics_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    analytics_module._sessions.clear()
    analytics_module._goals.clear()
    analytics_module._insights.clear()


def _session_payload(
    user_id: str = "alice",
    protocol: str = "alpha_relax",
    minutes_ago: int = 0,
    duration_seconds: int = 1200,
    pre: int | None = 4,
    post: int | None = 7,
    completed: bool = True,
    biometrics: dict[str, float] | None = None,
) -> dict[str, object]:
    now = datetime.now(UTC)
    started = now - timedelta(minutes=minutes_ago)
    ended = started + timedelta(seconds=duration_seconds)
    return {
        "user_id": user_id,
        "protocol_type": protocol,
        "scpn_layers": [1, 5, 7],
        "started_at": started.isoformat(),
        "ended_at": ended.isoformat(),
        "duration_seconds": duration_seconds,
        "completed": completed,
        "pre_rating": pre,
        "post_rating": post,
        "biometrics": biometrics or {"hrv": 55, "resting_hr": 65, "stress": 40},
    }


class TestAnalyticsStatus:
    def test_status_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/analytics/status")
        assert r.status_code == 200
        body = r.json()
        assert body["service"] == "analytics-insights"
        assert body["total_sessions"] == 0


class TestSessionRecording:
    def test_record(self, client: TestClient) -> None:
        r = client.post("/api/v3/analytics/sessions/record", json=_session_payload())
        assert r.status_code == 200
        assert r.json()["recorded"] is True

    def test_history_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/analytics/sessions/history/ghost")
        assert r.status_code == 200
        assert r.json()["count"] == 0

    def test_history_with_data(self, client: TestClient) -> None:
        for i in range(3):
            client.post(
                "/api/v3/analytics/sessions/record",
                json=_session_payload(minutes_ago=i * 60),
            )
        r = client.get("/api/v3/analytics/sessions/history/alice?limit=10")
        assert r.json()["count"] == 3

    def test_history_invalid_range_defaults(self, client: TestClient) -> None:
        r = client.get("/api/v3/analytics/sessions/history/alice?time_range=BOGUS")
        assert r.status_code == 200


class TestMetrics:
    def test_metrics_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/analytics/metrics/ghost")
        body = r.json()
        assert body["metrics"]["total_sessions"] == 0

    def test_metrics_with_sessions(self, client: TestClient) -> None:
        for i in range(3):
            client.post(
                "/api/v3/analytics/sessions/record",
                json=_session_payload(minutes_ago=i * 60),
            )
        r = client.get("/api/v3/analytics/metrics/alice")
        m = r.json()["metrics"]
        assert m["total_sessions"] == 3
        assert m["avg_pre_rating"] == 4.0
        assert m["avg_post_rating"] == 7.0
        assert m["improvement_rate"] == 75.0  # (7-4)/4 * 100
        assert m["favorite_protocols"] == ["alpha_relax"]
        assert 1 in m["favorite_layers"]

    def test_metrics_invalid_time_range_defaults(self, client: TestClient) -> None:
        r = client.get("/api/v3/analytics/metrics/alice?time_range=BOGUS")
        assert r.status_code == 200

    def test_metrics_summary(self, client: TestClient) -> None:
        client.post("/api/v3/analytics/sessions/record", json=_session_payload())
        r = client.get("/api/v3/analytics/metrics/alice/summary")
        body = r.json()
        assert "today" in body["summary"]
        assert "month" in body["summary"]
        assert "all_time" in body["summary"]


class TestTrends:
    def test_trends_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/analytics/trends/ghost")
        body = r.json()
        assert body["trend"]["direction"] == "stable"
        assert body["trend"]["percent_change"] == 0.0

    def test_trends_increasing(self, client: TestClient) -> None:
        # Two sessions on different days
        now = datetime.now(UTC)
        day1 = (now - timedelta(days=5)).isoformat()
        day2 = now.isoformat()
        client.post(
            "/api/v3/analytics/sessions/record",
            json={
                **_session_payload(),
                "started_at": day1,
                "ended_at": day1,
            },
        )
        for _ in range(2):
            client.post(
                "/api/v3/analytics/sessions/record",
                json={
                    **_session_payload(),
                    "started_at": day2,
                    "ended_at": day2,
                },
            )
        r = client.get("/api/v3/analytics/trends/alice")
        body = r.json()
        assert body["trend"]["direction"] == "increasing"

    def test_trends_decreasing(self, client: TestClient) -> None:
        now = datetime.now(UTC)
        day1 = (now - timedelta(days=5)).isoformat()
        day2 = now.isoformat()
        for _ in range(3):
            client.post(
                "/api/v3/analytics/sessions/record",
                json={**_session_payload(), "started_at": day1, "ended_at": day1},
            )
        client.post(
            "/api/v3/analytics/sessions/record",
            json={**_session_payload(), "started_at": day2, "ended_at": day2},
        )
        r = client.get("/api/v3/analytics/trends/alice")
        assert r.json()["trend"]["direction"] == "decreasing"

    def test_trends_stable_single_day(self, client: TestClient) -> None:
        client.post("/api/v3/analytics/sessions/record", json=_session_payload())
        r = client.get("/api/v3/analytics/trends/alice")
        assert r.json()["trend"]["direction"] == "stable"

    def test_trends_invalid_metric_defaults(self, client: TestClient) -> None:
        r = client.get("/api/v3/analytics/trends/alice?metric=BOGUS")
        assert r.status_code == 200


class TestInsights:
    def test_insights_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/analytics/insights/ghost")
        assert r.json()["count"] == 0

    def test_generate_consistency_alert(self, client: TestClient) -> None:
        client.post("/api/v3/analytics/sessions/record", json=_session_payload())
        r = client.post("/api/v3/analytics/insights/alice/generate")
        body = r.json()
        assert body["generated"] >= 1
        types = [i["type"] for i in body["insights"]]
        assert "consistency_alert" in types

    def test_generate_improvement_insight(self, client: TestClient) -> None:
        # Two sessions with big improvement → effectiveness_trend
        client.post("/api/v3/analytics/sessions/record", json=_session_payload(pre=2, post=9))
        client.post("/api/v3/analytics/sessions/record", json=_session_payload(pre=3, post=9))
        r = client.post("/api/v3/analytics/insights/alice/generate")
        types = [i["type"] for i in r.json()["insights"]]
        assert "effectiveness_trend" in types

    def test_generate_streak_milestone(self, client: TestClient) -> None:
        """7+ day streak fires streak_milestone insight."""
        now = datetime.now(UTC)
        for d in range(8):
            ts = (now - timedelta(days=d)).isoformat()
            client.post(
                "/api/v3/analytics/sessions/record",
                json={**_session_payload(), "started_at": ts, "ended_at": ts},
            )
        r = client.post("/api/v3/analytics/insights/alice/generate")
        types = [i["type"] for i in r.json()["insights"]]
        assert "streak_milestone" in types

    def test_dismiss_insight(self, client: TestClient) -> None:
        client.post("/api/v3/analytics/sessions/record", json=_session_payload())
        gen = client.post("/api/v3/analytics/insights/alice/generate")
        insight_id = gen.json()["insights"][0]["insight_id"]
        r = client.post(f"/api/v3/analytics/insights/alice/dismiss/{insight_id}")
        assert r.status_code == 200

    def test_dismiss_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/analytics/insights/alice/dismiss/nonexistent")
        assert r.status_code == 404

    def test_insights_include_dismissed(self, client: TestClient) -> None:
        client.post("/api/v3/analytics/sessions/record", json=_session_payload())
        gen = client.post("/api/v3/analytics/insights/alice/generate")
        insight_id = gen.json()["insights"][0]["insight_id"]
        client.post(f"/api/v3/analytics/insights/alice/dismiss/{insight_id}")
        r = client.get("/api/v3/analytics/insights/alice?include_dismissed=true")
        assert r.json()["count"] >= 1


class TestGoals:
    def _create_goal(self, client: TestClient, user: str = "alice") -> str:
        future = (datetime.now(UTC) + timedelta(days=30)).isoformat()
        r = client.post(
            "/api/v3/analytics/goals",
            json={
                "user_id": user,
                "goal_type": "sessions_per_week",
                "target_value": 5.0,
                "unit": "sessions",
                "target_date": future,
            },
        )
        goal_id: str = r.json()["goal"]["goal_id"]
        return goal_id

    def test_create_goal(self, client: TestClient) -> None:
        gid = self._create_goal(client)
        assert gid.startswith("goal_")

    def test_create_invalid_goal_type(self, client: TestClient) -> None:
        future = (datetime.now(UTC) + timedelta(days=30)).isoformat()
        r = client.post(
            "/api/v3/analytics/goals",
            json={
                "user_id": "alice",
                "goal_type": "BOGUS",
                "target_value": 5.0,
                "unit": "x",
                "target_date": future,
            },
        )
        assert r.status_code == 400

    def test_get_goals_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/analytics/goals/ghost")
        assert r.json()["count"] == 0

    def test_get_goals_active_only(self, client: TestClient) -> None:
        gid = self._create_goal(client)
        # Make it inactive by exceeding target
        client.patch(
            f"/api/v3/analytics/goals/alice/{gid}",
            json={"current_value": 10.0},
        )
        r = client.get("/api/v3/analytics/goals/alice?active_only=true")
        assert r.json()["count"] == 0
        r2 = client.get("/api/v3/analytics/goals/alice?active_only=false")
        assert r2.json()["count"] == 1

    def test_update_goal_progress(self, client: TestClient) -> None:
        gid = self._create_goal(client)
        r = client.patch(
            f"/api/v3/analytics/goals/alice/{gid}",
            json={"current_value": 2.5},
        )
        assert r.status_code == 200
        assert r.json()["goal"]["current_value"] == 2.5

    def test_update_goal_unknown(self, client: TestClient) -> None:
        r = client.patch(
            "/api/v3/analytics/goals/alice/nonexistent",
            json={"current_value": 1.0},
        )
        assert r.status_code == 404


class TestCharts:
    def test_chart_data(self, client: TestClient) -> None:
        client.post("/api/v3/analytics/sessions/record", json=_session_payload())
        r = client.post(
            "/api/v3/analytics/charts",
            json={"user_id": "alice", "chart_type": "line", "metric": "session_count"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["chart_type"] == "line"
        assert len(body["labels"]) >= 1

    def test_chart_duration_metric(self, client: TestClient) -> None:
        client.post("/api/v3/analytics/sessions/record", json=_session_payload())
        r = client.post(
            "/api/v3/analytics/charts",
            json={
                "user_id": "alice",
                "chart_type": "bar",
                "metric": "total_duration",
            },
        )
        body = r.json()
        assert body["chart_type"] == "bar"
        assert body["datasets"][0]["data"][0] == 20.0  # 1200s / 60

    def test_chart_invalid_defaults(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/analytics/charts",
            json={
                "user_id": "alice",
                "chart_type": "BOGUS",
                "metric": "BOGUS",
                "time_range": "BOGUS",
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["chart_type"] == "line"

    def test_charts_available(self, client: TestClient) -> None:
        r = client.get("/api/v3/analytics/charts/available")
        body = r.json()
        assert "line" in body["chart_types"]
        assert "session_count" in body["metrics"]


class TestBiometrics:
    def test_biometrics_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/analytics/biometrics/ghost")
        body = r.json()
        assert body["biometrics"]["hrv_improvement_percent"] == 0.0

    def test_biometrics_improvement(self, client: TestClient) -> None:
        # Two sessions: second has better biometrics
        client.post(
            "/api/v3/analytics/sessions/record",
            json={
                **_session_payload(
                    minutes_ago=120,
                    biometrics={"hrv": 40, "resting_hr": 75, "stress": 60, "focus": 40},
                ),
            },
        )
        client.post(
            "/api/v3/analytics/sessions/record",
            json={
                **_session_payload(
                    minutes_ago=0,
                    biometrics={"hrv": 55, "resting_hr": 65, "stress": 40, "focus": 60},
                ),
            },
        )
        r = client.get("/api/v3/analytics/biometrics/alice")
        bio = r.json()["biometrics"]
        assert bio["hrv_improvement_percent"] > 0
        assert bio["stress_reduction_percent"] > 0

    def test_biometrics_zero_baseline_delta(self, client: TestClient) -> None:
        """Baseline biometric == 0 → delta returns 0.0 (safe divide)."""
        client.post(
            "/api/v3/analytics/sessions/record",
            json={**_session_payload(minutes_ago=120, biometrics={"hrv": 0})},
        )
        client.post(
            "/api/v3/analytics/sessions/record",
            json={**_session_payload(minutes_ago=0, biometrics={"hrv": 50})},
        )
        r = client.get("/api/v3/analytics/biometrics/alice")
        assert r.json()["biometrics"]["hrv_improvement_percent"] == 0.0


class TestLeaderboard:
    def test_leaderboard_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/analytics/leaderboard")
        assert r.json()["leaderboard"] == []

    def test_leaderboard_with_users(self, client: TestClient) -> None:
        for user in ("alice", "bob", "carol"):
            for _ in range(3):
                client.post(
                    "/api/v3/analytics/sessions/record",
                    json=_session_payload(user_id=user),
                )
        r = client.get("/api/v3/analytics/leaderboard?metric=session_count")
        assert len(r.json()["leaderboard"]) == 3

    def test_leaderboard_every_metric(self, client: TestClient) -> None:
        client.post("/api/v3/analytics/sessions/record", json=_session_payload())
        for metric in (
            "session_count",
            "total_duration",
            "effectiveness",
            "engagement",
            "consistency",
            "improvement_rate",
        ):
            r = client.get(f"/api/v3/analytics/leaderboard?metric={metric}")
            assert r.status_code == 200


class TestExport:
    def test_export(self, client: TestClient) -> None:
        client.post("/api/v3/analytics/sessions/record", json=_session_payload())
        r = client.get("/api/v3/analytics/export/alice?format=json")
        body = r.json()
        assert body["user_id"] == "alice"
        assert "sessions" in body


class TestUserAliases:
    def test_user_metrics_alias(self, client: TestClient) -> None:
        r = client.get("/api/v3/analytics/users/alice/metrics")
        assert r.status_code == 200

    def test_user_goals_alias(self, client: TestClient) -> None:
        r = client.get("/api/v3/analytics/users/alice/goals")
        assert r.status_code == 200

    def test_user_insights_alias(self, client: TestClient) -> None:
        r = client.get("/api/v3/analytics/users/alice/insights")
        assert r.status_code == 200

    def test_user_sessions_alias(self, client: TestClient) -> None:
        r = client.get("/api/v3/analytics/users/alice/sessions")
        assert r.status_code == 200

    def test_user_export_alias(self, client: TestClient) -> None:
        r = client.get("/api/v3/analytics/users/alice/export")
        assert r.status_code == 200

    def test_user_statistics_alias(self, client: TestClient) -> None:
        r = client.get("/api/v3/analytics/users/alice/statistics")
        assert r.status_code == 200
        assert "summary" in r.json()

    def test_frequency_distribution_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/analytics/users/ghost/frequency-distribution")
        body = r.json()
        assert body["distribution"]["total_sessions"] == 0

    def test_frequency_distribution_with_data(self, client: TestClient) -> None:
        for _ in range(3):
            client.post("/api/v3/analytics/sessions/record", json=_session_payload())
        r = client.get("/api/v3/analytics/users/alice/frequency-distribution")
        body = r.json()
        assert body["distribution"]["total_sessions"] == 3


class TestStreakCalculation:
    """Exercise the streak helper edge cases."""

    def test_streak_with_gap(self, client: TestClient) -> None:
        """Streak broken by >1 day gap → current=0."""
        now = datetime.now(UTC)
        old = (now - timedelta(days=10)).isoformat()
        client.post(
            "/api/v3/analytics/sessions/record",
            json={**_session_payload(), "started_at": old, "ended_at": old},
        )
        r = client.get("/api/v3/analytics/metrics/alice")
        assert r.json()["metrics"]["current_streak"] == 0

    def test_streak_direct_unit(self) -> None:
        """Direct helper test: empty and malformed sessions."""
        assert analytics_module._calc_streak([]) == (0, 0)
        # All malformed started_at → days_seen empty
        assert analytics_module._calc_streak([{"started_at": "garbage"}]) == (0, 0)

    def test_streak_with_datetime_objects(self) -> None:
        """_calc_streak accepts datetime objects directly (not just ISO strings)."""
        now = datetime.now(UTC)
        sessions = [
            {"started_at": now - timedelta(days=2)},
            {"started_at": now - timedelta(days=1)},
            {"started_at": now},
        ]
        current, longest = analytics_module._calc_streak(sessions)
        assert current == 3
        assert longest == 3

    def test_streak_broken_then_current(self) -> None:
        """Gap in the middle → run resets mid-sequence (line 200)."""
        now = datetime.now(UTC)
        sessions = [
            {"started_at": now - timedelta(days=10)},
            {"started_at": now - timedelta(days=5)},
            {"started_at": now - timedelta(days=4)},
            {"started_at": now},
        ]
        current, longest = analytics_module._calc_streak(sessions)
        # Longest run was 2 (days -5, -4); current is 1 (just today)
        assert longest == 2
        assert current == 1

    def test_streak_current_walks_back_and_breaks(self) -> None:
        """Backwards walk breaks on gap (line 213)."""
        now = datetime.now(UTC)
        sessions = [
            {"started_at": now - timedelta(days=5)},
            {"started_at": now - timedelta(days=1)},
            {"started_at": now},
        ]
        current, longest = analytics_module._calc_streak(sessions)
        # Current streak is 2 (yesterday + today); backwards walk hits day -5 and breaks
        assert current == 2


class TestDatetimeObjectPaths:
    """Exercise paths where started_at is a datetime object, not a string."""

    def _inject(self, user_id: str, started_at: datetime) -> None:
        analytics_module._sessions[user_id] = [
            {
                "session_id": "s1",
                "user_id": user_id,
                "protocol_type": "x",
                "scpn_layers": [1],
                "started_at": started_at,  # native datetime, not str
                "ended_at": started_at,
                "duration_seconds": 600,
                "completed": True,
                "pre_rating": 5,
                "post_rating": 7,
                "biometrics": {},
                "tags": [],
                "notes": None,
            }
        ]

    def test_metrics_with_datetime_object_tz_aware(self, client: TestClient) -> None:
        self._inject("u", datetime.now(UTC))
        r = client.get("/api/v3/analytics/metrics/u")
        assert r.json()["metrics"]["total_sessions"] == 1

    def test_metrics_with_datetime_object_tz_naive(self, client: TestClient) -> None:
        """tz-naive datetime gets tagged with UTC in the filter."""
        naive = datetime.now(UTC).replace(tzinfo=None)
        self._inject("u", naive)
        r = client.get("/api/v3/analytics/metrics/u")
        assert r.json()["metrics"]["total_sessions"] == 1

    def test_chart_with_datetime_object(self, client: TestClient) -> None:
        self._inject("u", datetime.now(UTC))
        r = client.post(
            "/api/v3/analytics/charts",
            json={"user_id": "u", "chart_type": "line", "metric": "session_count"},
        )
        assert r.status_code == 200
        assert len(r.json()["labels"]) == 1

    def test_trends_with_datetime_object(self, client: TestClient) -> None:
        """Trends loop with native datetime object (not ISO string)."""
        self._inject("u", datetime.now(UTC))
        r = client.get("/api/v3/analytics/trends/u")
        assert r.status_code == 200

    def test_filter_skips_session_outside_range(self, client: TestClient) -> None:
        """Session older than requested range is skipped."""
        now = datetime.now(UTC)
        analytics_module._sessions["u"] = [
            {
                "session_id": "old",
                "user_id": "u",
                "protocol_type": "x",
                "scpn_layers": [],
                "started_at": (now - timedelta(days=400)).isoformat(),
                "ended_at": (now - timedelta(days=400)).isoformat(),
                "duration_seconds": 600,
                "completed": True,
                "pre_rating": None,
                "post_rating": None,
                "biometrics": {},
                "tags": [],
                "notes": None,
            },
            {
                "session_id": "recent",
                "user_id": "u",
                "protocol_type": "x",
                "scpn_layers": [],
                "started_at": now.isoformat(),
                "ended_at": now.isoformat(),
                "duration_seconds": 600,
                "completed": True,
                "pre_rating": None,
                "post_rating": None,
                "biometrics": {},
                "tags": [],
                "notes": None,
            },
        ]
        r = client.get("/api/v3/analytics/metrics/u?time_range=week")
        # Only the recent one within the week window counts
        assert r.json()["metrics"]["total_sessions"] == 1


class TestInsightEffectivenessSkip:
    """Cover the 448->463 skip branch — improvement_rate <= 10."""

    def test_no_effectiveness_trend_insight(self, client: TestClient) -> None:
        # pre=5, post=5 → improvement_rate == 0 → effectiveness_trend skipped
        client.post(
            "/api/v3/analytics/sessions/record",
            json=_session_payload(pre=5, post=5),
        )
        r = client.post("/api/v3/analytics/insights/alice/generate")
        types = [i["type"] for i in r.json()["insights"]]
        assert "effectiveness_trend" not in types


class TestDismissAndGoalLoopContinuation:
    """Cover loop-continuation branches (504->503 and 550->549)."""

    def test_dismiss_skips_other_insights(self, client: TestClient) -> None:
        """Insight loop iterates past non-matching entries."""
        # Seed 3 insights directly
        analytics_module._insights["u"] = [
            {"insight_id": "a", "dismissed": False},
            {"insight_id": "b", "dismissed": False},
            {"insight_id": "c", "dismissed": False},
        ]
        r = client.post("/api/v3/analytics/insights/u/dismiss/c")
        assert r.status_code == 200

    def test_update_goal_skips_other_goals(self, client: TestClient) -> None:
        """Goal loop iterates past non-matching entries."""
        future = (datetime.now(UTC) + timedelta(days=30)).isoformat()
        for _ in range(3):
            client.post(
                "/api/v3/analytics/goals",
                json={
                    "user_id": "u",
                    "goal_type": "sessions_per_week",
                    "target_value": 5.0,
                    "unit": "s",
                    "target_date": future,
                },
            )
        # Update the last one (forces loop to continue past first two)
        last_id = analytics_module._goals["u"][-1]["goal_id"]
        r = client.patch(
            f"/api/v3/analytics/goals/u/{last_id}",
            json={"current_value": 2.0},
        )
        assert r.status_code == 200


class TestMiscHelpers:
    def test_filter_sessions_malformed_timestamp(self, client: TestClient) -> None:
        """Malformed started_at string is skipped, not crashed."""
        analytics_module._sessions["u"] = [
            {
                "session_id": "s1",
                "user_id": "u",
                "protocol_type": "x",
                "scpn_layers": [],
                "started_at": "totally-broken-timestamp",
                "ended_at": "also-broken",
                "duration_seconds": 600,
                "completed": True,
                "pre_rating": None,
                "post_rating": None,
                "biometrics": {},
                "tags": [],
                "notes": None,
            }
        ]
        r = client.get("/api/v3/analytics/metrics/u")
        assert r.status_code == 200
        # No sessions counted because timestamp unparseable
        assert r.json()["metrics"]["total_sessions"] == 0

    def test_trends_malformed_timestamp_skipped(self, client: TestClient) -> None:
        analytics_module._sessions["u"] = [
            {
                "session_id": "s1",
                "user_id": "u",
                "protocol_type": "x",
                "scpn_layers": [],
                "started_at": "garbage",
                "ended_at": "garbage",
                "duration_seconds": 600,
                "completed": True,
                "pre_rating": None,
                "post_rating": None,
                "biometrics": {},
                "tags": [],
                "notes": None,
            }
        ]
        r = client.get("/api/v3/analytics/trends/u")
        assert r.status_code == 200

    def test_chart_malformed_timestamp_skipped(self, client: TestClient) -> None:
        analytics_module._sessions["u"] = [
            {
                "session_id": "s1",
                "user_id": "u",
                "protocol_type": "x",
                "scpn_layers": [],
                "started_at": "garbage",
                "ended_at": "garbage",
                "duration_seconds": 600,
                "completed": True,
                "pre_rating": None,
                "post_rating": None,
                "biometrics": {},
                "tags": [],
                "notes": None,
            }
        ]
        r = client.post(
            "/api/v3/analytics/charts",
            json={"user_id": "u", "chart_type": "line", "metric": "session_count"},
        )
        assert r.status_code == 200
