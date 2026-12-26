# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Analytics Compat Routes Tests
"""Integration tests for the /api/v3/analytics/* standalone-compat routes.

Every per-user route acts on the signed-in account; a path or body naming another account is
refused with 403 (see ``TestAccountBinding``).
"""

from __future__ import annotations

import os
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.analyticscompat as analytics_module
from fluctara.api.v1.analyticscompat.models import RecordSessionRequest
from fluctara.api.v1.analyticscompat.routes import MAX_ITEMS_PER_ACCOUNT, record_session
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")

USER = "test_user"


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    """Return a client for the full application without credentials."""
    return TestClient(create_app())


@pytest.fixture
def client(app_client: TestClient) -> TestClient:
    """Return the client signed in as ``USER``."""
    app_client.headers["Authorization"] = f"Bearer {create_token(USER, _AUTH_SECRET)}"
    return app_client


@pytest.fixture(autouse=True)
def reset_state() -> None:
    """Clear the in-memory stores between tests."""
    analytics_module._sessions.clear()
    analytics_module._goals.clear()
    analytics_module._insights.clear()


def _session_payload(
    user_id: str = USER,
    protocol: str = "alpha_relax",
    minutes_ago: int = 0,
    duration_seconds: int = 1200,
    pre: int | None = 4,
    post: int | None = 7,
    completed: bool = True,
    biometrics: dict[str, float] | None = None,
) -> dict[str, object]:
    """Build a complete record with an optional set of measurements."""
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
        "biometrics": biometrics or {},
    }


def _create_goal(client: TestClient, user: str = USER) -> str:
    """Create a weekly session goal over HTTP and return its server-assigned ID."""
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


@pytest.fixture
def operator(app_client: TestClient) -> Iterator[TestClient]:
    """Use the real operator allowlist and restore it after the request."""
    before = os.environ.get(OPERATOR_ENV)
    os.environ[OPERATOR_ENV] = "analytics-operator"
    try:
        account = TestClient(app_client.app)
        account.headers["Authorization"] = (
            f"Bearer {create_token('analytics-operator', _AUTH_SECRET)}"
        )
        yield account
    finally:
        if before is None:
            os.environ.pop(OPERATOR_ENV, None)
        else:
            os.environ[OPERATOR_ENV] = before


class TestAnalyticsStatus:
    """Only operators can read analytics totals for the whole process."""

    def test_status_empty(self, client: TestClient, operator: TestClient) -> None:
        """The access rule also applies before any account records a session."""
        path = "/api/v3/analytics/status"
        assert TestClient(client.app).get(path).status_code == 401
        assert client.get(path).status_code == 403
        r = operator.get(path)
        assert r.status_code == 200
        body = r.json()
        assert body["service"] == "analytics-insights"
        assert body["total_sessions"] == 0
        assert body["users_with_sessions"] == body["total_goals"] == 0

    def test_status_totals_are_operator_only(
        self, client: TestClient, operator: TestClient
    ) -> None:
        """Two accounts retain their own histories while only the operator sees totals."""
        base = "/api/v3/analytics"
        other = TestClient(client.app)
        other.headers["Authorization"] = f"Bearer {create_token('other', _AUTH_SECRET)}"
        for account, user in ((client, USER), (other, "other"), (client, USER)):
            assert account.post(f"{base}/sessions/record", json=_session_payload(user)).is_success
        _create_goal(other, "other")
        for account, user, count in ((client, USER, 2), (other, "other", 1)):
            assert account.get(f"{base}/sessions/history/{user}").json()["count"] == count
            refused = account.get(f"{base}/status")
            assert refused.status_code == 403
            assert refused.json() == {"detail": "Operator role required"}
        assert operator.get(f"{base}/status").json() == {
            "service": "analytics-insights",
            "phase": 46,
            "available": True,
            "users_with_sessions": 2,
            "total_sessions": 3,
            "total_goals": 1,
        }


class TestSessionRecording:
    """Recording sessions and reading history."""

    def test_record(self, client: TestClient) -> None:
        """A session is recorded."""
        r = client.post("/api/v3/analytics/sessions/record", json=_session_payload())
        assert r.status_code == 200
        assert r.json()["recorded"] is True

    def test_history_empty(self, client: TestClient) -> None:
        """Without sessions the history is empty."""
        r = client.get(f"/api/v3/analytics/sessions/history/{USER}")
        assert r.status_code == 200
        assert r.json()["count"] == 0

    def test_history_with_data(self, client: TestClient) -> None:
        """Recorded sessions appear in the history, limited."""
        for i in range(3):
            client.post(
                "/api/v3/analytics/sessions/record",
                json=_session_payload(minutes_ago=i * 60),
            )
        r = client.get(f"/api/v3/analytics/sessions/history/{USER}?limit=10")
        assert r.json()["count"] == 3

    def test_history_invalid_range_defaults(self, client: TestClient) -> None:
        """An unknown time range falls back."""
        r = client.get(f"/api/v3/analytics/sessions/history/{USER}?time_range=BOGUS")
        assert r.status_code == 200


class TestMetrics:
    """Metrics per time range and the summary."""

    def test_metrics_empty(self, client: TestClient) -> None:
        """Without sessions the totals are zero."""
        r = client.get(f"/api/v3/analytics/metrics/{USER}")
        body = r.json()
        assert body["metrics"]["total_sessions"] == 0

    def test_metrics_with_sessions(self, client: TestClient) -> None:
        """Recorded sessions are counted."""
        for i in range(3):
            client.post(
                "/api/v3/analytics/sessions/record",
                json=_session_payload(minutes_ago=i * 60),
            )
        r = client.get(f"/api/v3/analytics/metrics/{USER}")
        m = r.json()["metrics"]
        assert m["total_sessions"] == 3
        assert m["avg_pre_rating"] == 4.0
        assert m["avg_post_rating"] == 7.0
        assert m["improvement_rate"] == 75.0  # (7-4)/4 * 100
        assert m["favorite_protocols"] == ["alpha_relax"]
        assert 1 in m["favorite_layers"]

    def test_metrics_invalid_time_range_defaults(self, client: TestClient) -> None:
        """An unknown time range falls back."""
        r = client.get(f"/api/v3/analytics/metrics/{USER}?time_range=BOGUS")
        assert r.status_code == 200

    def test_metrics_summary(self, client: TestClient) -> None:
        """The summary covers today, week, month and all time."""
        client.post("/api/v3/analytics/sessions/record", json=_session_payload())
        r = client.get(f"/api/v3/analytics/metrics/{USER}/summary")
        body = r.json()
        assert "today" in body["summary"]
        assert "month" in body["summary"]
        assert "all_time" in body["summary"]


class TestTrends:
    """Session-count trends across days."""

    def test_trends_empty(self, client: TestClient) -> None:
        """Without sessions the trend is stable."""
        r = client.get(f"/api/v3/analytics/trends/{USER}")
        body = r.json()
        assert body["trend"]["direction"] == "stable"
        assert body["trend"]["percent_change"] == 0.0

    def test_trends_increasing(self, client: TestClient) -> None:
        # Two sessions on different days
        """More sessions on the later day is increasing."""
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
        r = client.get(f"/api/v3/analytics/trends/{USER}")
        body = r.json()
        assert body["trend"]["direction"] == "increasing"

    def test_trends_decreasing(self, client: TestClient) -> None:
        """Fewer sessions on the later day is decreasing."""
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
        r = client.get(f"/api/v3/analytics/trends/{USER}")
        assert r.json()["trend"]["direction"] == "decreasing"

    def test_trends_stable_single_day(self, client: TestClient) -> None:
        """A single day is stable."""
        client.post("/api/v3/analytics/sessions/record", json=_session_payload())
        r = client.get(f"/api/v3/analytics/trends/{USER}")
        assert r.json()["trend"]["direction"] == "stable"

    def test_trends_invalid_metric_defaults(self, client: TestClient) -> None:
        """An unknown metric falls back."""
        r = client.get(f"/api/v3/analytics/trends/{USER}?metric=BOGUS")
        assert r.status_code == 200


class TestInsights:
    """Insight generation, listing and dismissal."""

    def test_insights_empty(self, client: TestClient) -> None:
        """Without generation there are no insights."""
        r = client.get(f"/api/v3/analytics/insights/{USER}")
        assert r.json()["count"] == 0

    def test_generate_consistency_alert(self, client: TestClient) -> None:
        """Few sessions generate a consistency insight."""
        client.post("/api/v3/analytics/sessions/record", json=_session_payload())
        r = client.post(f"/api/v3/analytics/insights/{USER}/generate")
        body = r.json()
        assert body["generated"] >= 1
        types = [i["type"] for i in body["insights"]]
        assert "consistency_alert" in types

    def test_generate_improvement_insight(self, client: TestClient) -> None:
        # Two sessions with big improvement → effectiveness_trend
        """Rising ratings generate an improvement insight."""
        client.post("/api/v3/analytics/sessions/record", json=_session_payload(pre=2, post=9))
        client.post("/api/v3/analytics/sessions/record", json=_session_payload(pre=3, post=9))
        r = client.post(f"/api/v3/analytics/insights/{USER}/generate")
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
        r = client.post(f"/api/v3/analytics/insights/{USER}/generate")
        types = [i["type"] for i in r.json()["insights"]]
        assert "streak_milestone" in types

    def test_dismiss_insight(self, client: TestClient) -> None:
        """A generated insight can be dismissed."""
        client.post("/api/v3/analytics/sessions/record", json=_session_payload())
        gen = client.post(f"/api/v3/analytics/insights/{USER}/generate")
        insight_id = gen.json()["insights"][0]["insight_id"]
        r = client.post(f"/api/v3/analytics/insights/{USER}/dismiss/{insight_id}")
        assert r.status_code == 200

    def test_dismiss_unknown(self, client: TestClient) -> None:
        """Dismissing an unknown insight is a 404."""
        r = client.post(f"/api/v3/analytics/insights/{USER}/dismiss/nonexistent")
        assert r.status_code == 404

    def test_insights_include_dismissed(self, client: TestClient) -> None:
        """Dismissed insights are listed only on request."""
        client.post("/api/v3/analytics/sessions/record", json=_session_payload())
        gen = client.post(f"/api/v3/analytics/insights/{USER}/generate")
        insight_id = gen.json()["insights"][0]["insight_id"]
        client.post(f"/api/v3/analytics/insights/{USER}/dismiss/{insight_id}")
        r = client.get(f"/api/v3/analytics/insights/{USER}?include_dismissed=true")
        assert r.json()["count"] >= 1


class TestGoals:
    """Goal creation, listing and progress."""

    def test_create_goal(self, client: TestClient) -> None:
        """A goal is created with an id."""
        gid = _create_goal(client)
        assert gid.startswith("goal_")

    def test_create_invalid_goal_type(self, client: TestClient) -> None:
        """An unknown goal type is a 400."""
        future = (datetime.now(UTC) + timedelta(days=30)).isoformat()
        r = client.post(
            "/api/v3/analytics/goals",
            json={
                "user_id": USER,
                "goal_type": "BOGUS",
                "target_value": 5.0,
                "unit": "x",
                "target_date": future,
            },
        )
        assert r.status_code == 400

    def test_get_goals_empty(self, client: TestClient) -> None:
        """Without goals the list is empty."""
        r = client.get(f"/api/v3/analytics/goals/{USER}")
        assert r.json()["count"] == 0

    def test_get_goals_active_only(self, client: TestClient) -> None:
        """A goal past its target is inactive and hidden by default."""
        gid = _create_goal(client)
        # Make it inactive by exceeding target
        client.patch(
            f"/api/v3/analytics/goals/{USER}/{gid}",
            json={"current_value": 10.0},
        )
        r = client.get(f"/api/v3/analytics/goals/{USER}?active_only=true")
        assert r.json()["count"] == 0
        r2 = client.get(f"/api/v3/analytics/goals/{USER}?active_only=false")
        assert r2.json()["count"] == 1

    def test_update_goal_progress(self, client: TestClient) -> None:
        """Progress is stored on the goal."""
        gid = _create_goal(client)
        r = client.patch(
            f"/api/v3/analytics/goals/{USER}/{gid}",
            json={"current_value": 2.5},
        )
        assert r.status_code == 200
        assert r.json()["goal"]["current_value"] == 2.5

    def test_update_goal_unknown(self, client: TestClient) -> None:
        """Updating an unknown goal is a 404."""
        r = client.patch(
            f"/api/v3/analytics/goals/{USER}/nonexistent",
            json={"current_value": 1.0},
        )
        assert r.status_code == 404


class TestCharts:
    """Chart data from sessions."""

    def test_chart_data(self, client: TestClient) -> None:
        """Chart data has labels and a dataset."""
        client.post("/api/v3/analytics/sessions/record", json=_session_payload())
        r = client.post(
            "/api/v3/analytics/charts",
            json={"user_id": USER, "chart_type": "line", "metric": "session_count"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["chart_type"] == "line"
        assert len(body["labels"]) >= 1

    def test_chart_duration_metric(self, client: TestClient) -> None:
        """The duration metric sums minutes."""
        client.post("/api/v3/analytics/sessions/record", json=_session_payload())
        r = client.post(
            "/api/v3/analytics/charts",
            json={
                "user_id": USER,
                "chart_type": "bar",
                "metric": "total_duration",
            },
        )
        body = r.json()
        assert body["chart_type"] == "bar"
        assert body["datasets"][0]["data"][0] == 20.0  # 1200s / 60

    def test_chart_invalid_defaults(self, client: TestClient) -> None:
        """Unknown chart settings fall back."""
        r = client.post(
            "/api/v3/analytics/charts",
            json={
                "user_id": USER,
                "chart_type": "BOGUS",
                "metric": "BOGUS",
                "time_range": "BOGUS",
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["chart_type"] == "line"

    def test_charts_available(self, client: TestClient) -> None:
        """Chart types and metrics are listed."""
        r = client.get("/api/v3/analytics/charts/available")
        body = r.json()
        assert "line" in body["chart_types"]
        assert "session_count" in body["metrics"]


class TestBiometrics:
    """Biometric change between first and last session."""

    def test_biometrics_empty(self, client: TestClient) -> None:
        """Without sessions every change is zero."""
        r = client.get(f"/api/v3/analytics/biometrics/{USER}")
        body = r.json()
        assert body["biometrics"]["hrv_improvement_percent"] == 0.0

    def test_biometrics_improvement(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        # Two sessions: second has better biometrics
        """HRV change is computed between the first and last session."""
        grant_biometrics(USER)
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
        r = client.get(f"/api/v3/analytics/biometrics/{USER}")
        bio = r.json()["biometrics"]
        assert bio["hrv_improvement_percent"] > 0
        assert bio["stress_reduction_percent"] > 0

    def test_biometrics_zero_baseline_delta(
        self, client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        """Baseline biometric == 0 → delta returns 0.0 (safe divide)."""
        grant_biometrics(USER)
        client.post(
            "/api/v3/analytics/sessions/record",
            json={**_session_payload(minutes_ago=120, biometrics={"hrv": 0})},
        )
        client.post(
            "/api/v3/analytics/sessions/record",
            json={**_session_payload(minutes_ago=0, biometrics={"hrv": 50})},
        )
        r = client.get(f"/api/v3/analytics/biometrics/{USER}")
        assert r.json()["biometrics"]["hrv_improvement_percent"] == 0.0


class TestLeaderboard:
    """Leaderboard ranking with masked ids."""

    def test_leaderboard_empty(self, client: TestClient) -> None:
        """Without sessions the leaderboard is empty."""
        r = client.get("/api/v3/analytics/leaderboard")
        assert r.json()["leaderboard"] == []

    def test_leaderboard_with_users(self, client: TestClient, app_client: TestClient) -> None:
        """Each account with sessions appears once."""
        for user in ("alice", "bob", "carol"):
            headers = {"Authorization": f"Bearer {create_token(user, _AUTH_SECRET)}"}
            for _ in range(3):
                app_client.post(
                    "/api/v3/analytics/sessions/record",
                    headers=headers,
                    json=_session_payload(user_id=user),
                )
        r = client.get("/api/v3/analytics/leaderboard?metric=session_count")
        assert len(r.json()["leaderboard"]) == 3

    def test_leaderboard_every_metric(self, client: TestClient) -> None:
        """Every metric can rank the leaderboard."""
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
    """Export of the caller's analytics."""

    def test_export(self, client: TestClient) -> None:
        """The export contains the caller's sessions."""
        client.post("/api/v3/analytics/sessions/record", json=_session_payload())
        r = client.get(f"/api/v3/analytics/export/{USER}?format=json")
        body = r.json()
        assert body["user_id"] == USER
        assert "sessions" in body


class TestUserAliases:
    """The /users/{user_id}/* aliases."""

    def test_user_metrics_alias(self, client: TestClient) -> None:
        """The metrics alias answers."""
        r = client.get(f"/api/v3/analytics/users/{USER}/metrics")
        assert r.status_code == 200

    def test_user_goals_alias(self, client: TestClient) -> None:
        """The goals alias answers."""
        r = client.get(f"/api/v3/analytics/users/{USER}/goals")
        assert r.status_code == 200

    def test_user_insights_alias(self, client: TestClient) -> None:
        """The insights alias answers."""
        r = client.get(f"/api/v3/analytics/users/{USER}/insights")
        assert r.status_code == 200

    def test_user_sessions_alias(self, client: TestClient) -> None:
        """The sessions alias answers."""
        r = client.get(f"/api/v3/analytics/users/{USER}/sessions")
        assert r.status_code == 200

    def test_user_export_alias(self, client: TestClient) -> None:
        """The export alias answers."""
        r = client.get(f"/api/v3/analytics/users/{USER}/export")
        assert r.status_code == 200

    def test_user_statistics_alias(self, client: TestClient) -> None:
        """The statistics alias returns the summary."""
        r = client.get(f"/api/v3/analytics/users/{USER}/statistics")
        assert r.status_code == 200
        assert "summary" in r.json()

    def test_frequency_distribution_empty(self, client: TestClient) -> None:
        """Without sessions the distribution is zero."""
        r = client.get(f"/api/v3/analytics/users/{USER}/frequency-distribution")
        body = r.json()
        assert body["distribution"]["total_sessions"] == 0

    def test_frequency_distribution_with_data(self, client: TestClient) -> None:
        """Recorded sessions are counted in the distribution."""
        for _ in range(3):
            client.post("/api/v3/analytics/sessions/record", json=_session_payload())
        r = client.get(f"/api/v3/analytics/users/{USER}/frequency-distribution")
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
        r = client.get(f"/api/v3/analytics/metrics/{USER}")
        assert r.json()["metrics"]["current_streak"] == 0

    def test_streak_direct_unit(self, client: TestClient) -> None:
        """An empty history and a refused timestamp leave both streak values at zero."""
        assert analytics_module._calc_streak([]) == (0, 0)
        assert analytics_module._calc_streak([{"started_at": "garbage"}]) == (0, 0)
        body = _session_payload() | {"started_at": "garbage"}
        assert client.post("/api/v3/analytics/sessions/record", json=body).status_code == 422
        metrics = client.get(f"/api/v3/analytics/metrics/{USER}").json()["metrics"]
        assert (metrics["current_streak"], metrics["longest_streak"]) == (0, 0)

    def _streak(self, client: TestClient, days: list[int]) -> tuple[int, int]:
        """Record actual sessions on specific UTC days before requesting metrics."""
        now = datetime.now(UTC)
        for offset in days:
            start = (now - timedelta(days=offset)).isoformat()
            body = _session_payload() | {"started_at": start, "ended_at": start}
            assert client.post("/api/v3/analytics/sessions/record", json=body).status_code == 200
        metrics = client.get(f"/api/v3/analytics/metrics/{USER}").json()["metrics"]
        return metrics["current_streak"], metrics["longest_streak"]

    def test_streak_with_datetime_objects(self, client: TestClient) -> None:
        """Successive UTC dates contribute once each regardless of arrival order."""
        now = datetime.now(UTC)
        assert analytics_module._calc_streak(
            [{"started_at": now - timedelta(days=d)} for d in (2, 1, 0)]
        ) == (3, 3)
        assert self._streak(client, [2, 0, 1, 1]) == (3, 3)

    def test_streak_broken_then_current(self, client: TestClient) -> None:
        """An older run can be longer than the current one."""
        assert self._streak(client, [10, 5, 4, 0]) == (1, 2)

    def test_streak_current_walks_back_and_breaks(self, client: TestClient) -> None:
        """A gap separates the current pair from a past session."""
        assert self._streak(client, [5, 1, 0]) == (2, 2)


class TestDatetimeObjectPaths:
    """Exercise paths where started_at is a datetime object, not a string."""

    def _inject(self, user_id: str, started_at: datetime) -> None:
        """Read a legacy native datetime record through the registered HTTP handlers."""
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
        """Stored datetime objects are counted."""
        self._inject(USER, datetime.now(UTC))
        r = client.get(f"/api/v3/analytics/metrics/{USER}")
        assert r.json()["metrics"]["total_sessions"] == 1

    def test_metrics_with_datetime_object_tz_naive(self, client: TestClient) -> None:
        """tz-naive datetime gets tagged with UTC in the filter."""
        naive = datetime.now(UTC).replace(tzinfo=None)
        self._inject(USER, naive)
        r = client.get(f"/api/v3/analytics/metrics/{USER}")
        assert r.json()["metrics"]["total_sessions"] == 1

    def test_chart_with_datetime_object(self, client: TestClient) -> None:
        """Charts accept stored datetime objects."""
        self._inject(USER, datetime.now(UTC))
        r = client.post(
            "/api/v3/analytics/charts",
            json={"user_id": USER, "chart_type": "line", "metric": "session_count"},
        )
        assert r.status_code == 200
        assert len(r.json()["labels"]) == 1

    def test_trends_with_datetime_object(self, client: TestClient) -> None:
        """Trends loop with native datetime object (not ISO string)."""
        self._inject(USER, datetime.now(UTC))
        r = client.get(f"/api/v3/analytics/trends/{USER}")
        assert r.status_code == 200

    def test_filter_skips_session_outside_range(self, client: TestClient) -> None:
        """Session older than requested range is skipped."""
        now = datetime.now(UTC)
        analytics_module._sessions[USER] = [
            {
                "session_id": "old",
                "user_id": USER,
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
                "user_id": USER,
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
        r = client.get(f"/api/v3/analytics/metrics/{USER}?time_range=week")
        # Only the recent one within the week window counts
        assert r.json()["metrics"]["total_sessions"] == 1


class TestInsightEffectivenessSkip:
    """Avoid suggesting an improvement when paired ratings remain flat."""

    def test_no_effectiveness_trend_insight(self, client: TestClient) -> None:
        # pre=5, post=5 → improvement_rate == 0 → effectiveness_trend skipped
        """Equal ratings generate no improvement insight."""
        client.post(
            "/api/v3/analytics/sessions/record",
            json=_session_payload(pre=5, post=5),
        )
        r = client.post(f"/api/v3/analytics/insights/{USER}/generate")
        types = [i["type"] for i in r.json()["insights"]]
        assert "effectiveness_trend" not in types


class TestDismissAndGoalLoopContinuation:
    """Resolve a requested item after earlier items in the same account."""

    def test_dismiss_skips_other_insights(self, client: TestClient) -> None:
        """Insight loop iterates past non-matching entries."""
        assert (
            client.post("/api/v3/analytics/sessions/record", json=_session_payload()).status_code
            == 200
        )
        response = client.post(f"/api/v3/analytics/insights/{USER}/generate").json()
        assert response["generated"] == 2
        target = response["insights"][-1]["insight_id"]
        r = client.post(f"/api/v3/analytics/insights/{USER}/dismiss/{target}")
        assert r.status_code == 200

    def test_update_goal_skips_other_goals(self, client: TestClient) -> None:
        """Goal loop iterates past non-matching entries."""
        future = (datetime.now(UTC) + timedelta(days=30)).isoformat()
        for _ in range(3):
            client.post(
                "/api/v3/analytics/goals",
                json={
                    "user_id": USER,
                    "goal_type": "sessions_per_week",
                    "target_value": 5.0,
                    "unit": "s",
                    "target_date": future,
                },
            )
        # Update the last one (forces loop to continue past first two)
        last_id = client.get(f"/api/v3/analytics/goals/{USER}").json()["goals"][-1]["goal_id"]
        r = client.patch(
            f"/api/v3/analytics/goals/{USER}/{last_id}",
            json={"current_value": 2.0},
        )
        assert r.status_code == 200


class TestMiscHelpers:
    """Timestamp handling and insight edge cases."""

    def test_filter_sessions_malformed_timestamp(self, client: TestClient) -> None:
        """Malformed started_at string is skipped, not crashed."""
        analytics_module._sessions[USER] = [
            {
                "session_id": "s1",
                "user_id": USER,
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
        r = client.get(f"/api/v3/analytics/metrics/{USER}")
        assert r.status_code == 200
        # No sessions counted because timestamp unparseable
        assert r.json()["metrics"]["total_sessions"] == 0

    def test_trends_malformed_timestamp_skipped(self, client: TestClient) -> None:
        """A malformed stored timestamp is skipped by trends."""
        analytics_module._sessions[USER] = [
            {
                "session_id": "s1",
                "user_id": USER,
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
        r = client.get(f"/api/v3/analytics/trends/{USER}")
        assert r.status_code == 200

    def test_chart_malformed_timestamp_skipped(self, client: TestClient) -> None:
        """A malformed stored timestamp is skipped by charts."""
        analytics_module._sessions[USER] = [
            {
                "session_id": "s1",
                "user_id": USER,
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
            json={"user_id": USER, "chart_type": "line", "metric": "session_count"},
        )
        assert r.status_code == 200


class TestAccountBinding:
    """No route reads or writes another account's analytics."""

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("get", "/api/v3/analytics/sessions/history/alice"),
            ("get", "/api/v3/analytics/metrics/alice"),
            ("get", "/api/v3/analytics/metrics/alice/summary"),
            ("get", "/api/v3/analytics/trends/alice"),
            ("get", "/api/v3/analytics/insights/alice"),
            ("post", "/api/v3/analytics/insights/alice/generate"),
            ("post", "/api/v3/analytics/insights/alice/dismiss/any"),
            ("get", "/api/v3/analytics/goals/alice"),
            ("get", "/api/v3/analytics/biometrics/alice"),
            ("get", "/api/v3/analytics/export/alice"),
            ("get", "/api/v3/analytics/users/alice/metrics"),
            ("get", "/api/v3/analytics/users/alice/goals"),
            ("get", "/api/v3/analytics/users/alice/insights"),
            ("get", "/api/v3/analytics/users/alice/sessions"),
            ("get", "/api/v3/analytics/users/alice/export"),
            ("get", "/api/v3/analytics/users/alice/statistics"),
            ("get", "/api/v3/analytics/users/alice/frequency-distribution"),
        ],
    )
    def test_paths_naming_another_account_are_forbidden(
        self, client: TestClient, method: str, path: str
    ) -> None:
        """Every per-account path is refused for another account."""
        assert client.request(method, path).status_code == 403

    def test_goal_progress_of_another_account_is_forbidden(self, client: TestClient) -> None:
        """Updating another account's goal is refused."""
        r = client.patch("/api/v3/analytics/goals/alice/g1", json={"current_value": 1.0})
        assert r.status_code == 403

    @pytest.mark.parametrize(
        ("path", "body"),
        [
            ("/api/v3/analytics/sessions/record", _session_payload(user_id="alice")),
            (
                "/api/v3/analytics/goals",
                {
                    "user_id": "alice",
                    "goal_type": "session_count",
                    "target_value": 5,
                    "unit": "sessions",
                    "target_date": "2030-01-01T00:00:00Z",
                },
            ),
            ("/api/v3/analytics/charts", {"user_id": "alice"}),
        ],
    )
    def test_bodies_naming_another_account_are_forbidden(
        self, client: TestClient, path: str, body: dict[str, object]
    ) -> None:
        """A body naming another account is refused and stores nothing."""
        assert client.post(path, json=body).status_code == 403
        assert not analytics_module._sessions
        assert not analytics_module._goals

    def test_sessions_stay_with_their_account(self, app_client: TestClient) -> None:
        """One account's sessions are invisible to another account."""
        alice = {"Authorization": f"Bearer {create_token('alice', _AUTH_SECRET)}"}
        mallory = {"Authorization": f"Bearer {create_token('mallory', _AUTH_SECRET)}"}
        app_client.post(
            "/api/v3/analytics/sessions/record",
            headers=alice,
            json=_session_payload(user_id="alice"),
        )
        assert (
            app_client.get("/api/v3/analytics/sessions/history/alice", headers=mallory).status_code
            == 403
        )
        own = app_client.get("/api/v3/analytics/sessions/history/mallory", headers=mallory).json()
        assert own["count"] == 0

    def test_oldest_sessions_are_dropped_beyond_the_cap(self, client: TestClient) -> None:
        """Exercise the production retention limit and verify both boundaries over HTTP."""
        request = RecordSessionRequest.model_validate(_session_payload())
        for index in range(MAX_ITEMS_PER_ACCOUNT + 1):
            request.notes = str(index)
            record_session(request, caller=USER)
        data = client.get(f"/api/v3/analytics/export/{USER}").json()
        sessions = data["sessions"]
        assert len(sessions) == data["metrics"]["total_sessions"] == 10_000
        assert (sessions[0]["notes"], sessions[-1]["notes"]) == ("1", "10000")
