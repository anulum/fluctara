# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Analytics

from __future__ import annotations

import time
from datetime import UTC, datetime

import pytest

from fluctara.analytics import session_analytics as analytics_module
from fluctara.analytics.session_analytics import SessionAnalytics, SessionRecord
from tests.unit._perf_budget import perf_budget


def _rec(
    user_id: str = "u1",
    protocol: str = "focus",
    duration: int = 1800,
    completed: bool = True,
    pre: int | None = None,
    post: int | None = None,
) -> SessionRecord:
    return SessionRecord(
        session_id=f"s-{id(object()):x}",
        user_id=user_id,
        protocol_type=protocol,
        started_at=datetime.now(UTC).isoformat(),
        duration_seconds=duration,
        completed=completed,
        pre_rating=pre,
        post_rating=post,
    )


def test_record_session() -> None:
    eng = SessionAnalytics()
    result = eng.record_session(_rec())
    assert result["recorded"] is True
    assert "session_id" in result


def test_get_metrics_empty() -> None:
    eng = SessionAnalytics()
    m = eng.get_metrics("u1")
    assert m["total_sessions"] == 0
    assert m["completion_rate"] == 0


def test_get_metrics_with_sessions() -> None:
    eng = SessionAnalytics()
    eng.record_session(_rec(duration=600, completed=True, pre=3, post=7))
    eng.record_session(_rec(duration=900, completed=False))
    m = eng.get_metrics("u1", "all_time")
    assert m["total_sessions"] == 2
    assert m["completed_sessions"] == 1
    assert m["completion_rate"] == 0.5
    assert m["avg_pre_rating"] == 3.0
    assert m["avg_post_rating"] == 7.0


def test_get_history() -> None:
    eng = SessionAnalytics()
    eng.record_session(_rec())
    eng.record_session(_rec())
    history = eng.get_history("u1")
    assert len(history) == 2


def test_get_trends_insufficient() -> None:
    eng = SessionAnalytics()
    eng.record_session(_rec())
    t = eng.get_trends("u1")
    assert t["direction"] == "stable"


def test_get_trends_increasing() -> None:
    eng = SessionAnalytics()
    eng.record_session(_rec(duration=300))
    eng.record_session(_rec(duration=300))
    eng.record_session(_rec(duration=900))
    eng.record_session(_rec(duration=900))
    t = eng.get_trends("u1", "duration")
    assert t["direction"] == "up"


def test_create_goal() -> None:
    eng = SessionAnalytics()
    g = eng.create_goal("u1", "focus", 10.0, unit="sessions")
    assert g.goal_id
    assert g.target_value == 10.0
    assert g.user_id == "u1"


def test_get_goals_progress() -> None:
    eng = SessionAnalytics()
    eng.create_goal("u1", "focus", 2.0, unit="sessions")
    eng.record_session(_rec())
    eng.record_session(_rec())
    goals = eng.get_goals("u1")
    assert len(goals) == 1
    assert goals[0]["current_value"] >= 2.0
    assert goals[0]["achieved"] is True


def test_update_goal() -> None:
    eng = SessionAnalytics()
    g = eng.create_goal("u1", "sleep", 5.0)
    updated = eng.update_goal("u1", g.goal_id, 5.0)
    assert updated is not None
    assert updated.achieved is True
    assert eng.update_goal("u1", "nonexistent", 1.0) is None


def test_milestone_insight() -> None:
    eng = SessionAnalytics()
    for _ in range(5):
        eng.record_session(_rec())
    insights = eng.get_insights("u1")
    assert any(i["insight_type"] == "milestone" for i in insights)


def test_warning_insight() -> None:
    eng = SessionAnalytics()
    for _ in range(3):
        eng.record_session(_rec(completed=False))
    insights = eng.get_insights("u1")
    assert any(i["insight_type"] == "warning" for i in insights)


def test_dismiss_insight() -> None:
    eng = SessionAnalytics()
    for _ in range(5):
        eng.record_session(_rec())
    insights = eng.get_insights("u1")
    assert len(insights) >= 1
    iid = insights[0]["insight_id"]
    assert eng.dismiss_insight("u1", iid) is True
    assert eng.dismiss_insight("u1", "nonexistent") is False
    remaining = eng.get_insights("u1")
    assert all(i["insight_id"] != iid for i in remaining)


def test_top_protocols() -> None:
    eng = SessionAnalytics()
    eng.record_session(_rec(protocol="focus"))
    eng.record_session(_rec(protocol="focus"))
    eng.record_session(_rec(protocol="sleep"))
    m = eng.get_metrics("u1", "all_time")
    assert m["favorite_protocols"][0] == "focus"


def _rec_on(date_iso: str, user: str = "u1", completed: bool = True) -> SessionRecord:
    return SessionRecord(
        session_id=f"s-{id(object()):x}",
        user_id=user,
        protocol_type="focus",
        started_at=date_iso,
        duration_seconds=600,
        completed=completed,
    )


class TestStatisticalFunctions:
    """The NumPy fallback statistics (the live path while the Rust symbols are absent)."""

    def test_ewma_empty(self) -> None:
        assert SessionAnalytics.ewma([]) == []

    def test_ewma_smooths(self) -> None:
        out = SessionAnalytics.ewma([10.0, 0.0, 0.0, 0.0], alpha=0.5)
        assert out[0] == 10.0
        assert out[1] == 5.0
        assert out[-1] < out[1]

    def test_sma_too_short(self) -> None:
        assert SessionAnalytics.sma([1.0, 2.0], window=7) == []

    def test_sma_zero_window(self) -> None:
        assert SessionAnalytics.sma([1.0, 2.0, 3.0], window=0) == []

    def test_sma_rolling(self) -> None:
        out = SessionAnalytics.sma([1.0, 2.0, 3.0, 4.0, 5.0], window=3)
        assert out == [2.0, 3.0, 4.0]

    def test_std_dev_too_short(self) -> None:
        assert SessionAnalytics.std_dev([5.0]) == 0.0

    def test_std_dev_value(self) -> None:
        assert SessionAnalytics.std_dev([2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0]) == 2.0

    def test_linear_predict_empty(self) -> None:
        assert SessionAnalytics.linear_predict([], n_ahead=3) == [0.0, 0.0, 0.0]

    def test_linear_predict_single(self) -> None:
        assert SessionAnalytics.linear_predict([4.0], n_ahead=2) == [4.0, 4.0]

    def test_linear_predict_trend(self) -> None:
        out = SessionAnalytics.linear_predict([1.0, 2.0, 3.0, 4.0, 5.0], n_ahead=2)
        assert out[0] == pytest.approx(6.0)
        assert out[1] == pytest.approx(7.0)


class TestRustDelegation:
    """When the engine exports the kernels, the statistics delegate to them.

    The shipped fluctara_engine omits py_compute_streak, so the whole Rust
    import block fails and _HAS_RUST is False even though py_ewma, py_sma,
    py_std_dev and py_linear_predict do exist. These tests inject stand-in
    symbols to pin the delegation contract for when the streak kernel lands.
    """

    def test_ewma_delegates(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(analytics_module, "_HAS_RUST", True, raising=False)
        monkeypatch.setattr(analytics_module, "_rust_ewma", lambda d, a: [9.0], raising=False)
        assert SessionAnalytics.ewma([1.0, 2.0], 0.3) == [9.0]

    def test_sma_delegates(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(analytics_module, "_HAS_RUST", True, raising=False)
        monkeypatch.setattr(analytics_module, "_rust_sma", lambda d, w: [8.0], raising=False)
        assert SessionAnalytics.sma([1.0, 2.0, 3.0], 2) == [8.0]

    def test_std_dev_delegates(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(analytics_module, "_HAS_RUST", True, raising=False)
        monkeypatch.setattr(analytics_module, "_rust_std_dev", lambda d: 7.0, raising=False)
        assert SessionAnalytics.std_dev([1.0, 2.0]) == 7.0

    def test_linear_predict_delegates(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(analytics_module, "_HAS_RUST", True, raising=False)
        monkeypatch.setattr(
            analytics_module, "_rust_linear_predict", lambda d, n: [6.0], raising=False
        )
        assert SessionAnalytics.linear_predict([1.0, 2.0], 1) == [6.0]

    def test_streak_delegates(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(analytics_module, "_HAS_RUST", True, raising=False)
        monkeypatch.setattr(analytics_module, "_rust_streak", lambda ts: 42, raising=False)
        eng = SessionAnalytics()
        eng.record_session(_rec_on("2026-06-20T10:00:00+00:00"))
        assert eng._calc_streak("u1") == 42


class TestStreakAndGoals:
    """Streak counting across calendar days and goal-progress units."""

    def test_streak_no_sessions(self) -> None:
        assert SessionAnalytics()._calc_streak("ghost") == 0

    def test_streak_consecutive_days(self) -> None:
        eng = SessionAnalytics()
        for day in ("20", "19", "18"):
            eng.record_session(_rec_on(f"2026-06-{day}T10:00:00+00:00"))
        assert eng._calc_streak("u1") == 3

    def test_streak_breaks_on_gap(self) -> None:
        eng = SessionAnalytics()
        eng.record_session(_rec_on("2026-06-20T10:00:00+00:00"))
        eng.record_session(_rec_on("2026-06-18T10:00:00+00:00"))
        assert eng._calc_streak("u1") == 1

    def test_goal_progress_minutes(self) -> None:
        eng = SessionAnalytics()
        goal = eng.create_goal("u1", "focus", 30.0, unit="minutes")
        eng.record_session(_rec(duration=1800))  # 30 minutes
        goals = eng.get_goals("u1")
        assert goals[0]["current_value"] == pytest.approx(30.0)
        assert goal.unit == "minutes"

    def test_goal_progress_other_unit_keeps_current(self) -> None:
        eng = SessionAnalytics()
        eng.create_goal("u1", "focus", 5.0, unit="streak_days")
        goals = eng.get_goals("u1")
        assert goals[0]["current_value"] == 0.0


class TestTrendsCompletion:
    """The completion-rate trend branch."""

    def test_completion_trend_direction(self) -> None:
        eng = SessionAnalytics()
        eng.record_session(_rec(completed=False))
        eng.record_session(_rec(completed=False))
        eng.record_session(_rec(completed=True))
        eng.record_session(_rec(completed=True))
        t = eng.get_trends("u1", metric="completion")
        assert t["metric"] == "completion"
        assert t["direction"] == "up"


class TestAnalyticsPerformance:
    """Session recording and metric aggregation run on the dashboard path."""

    def test_record_and_metrics_budget(self) -> None:
        eng = SessionAnalytics()
        start = time.perf_counter()
        for i in range(5_000):
            eng.record_session(_rec(duration=600 + i % 100))
        eng.get_metrics("u1", "all_time")
        eng.get_trends("u1", "duration")
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"record+metrics too slow: {elapsed:.3f}s"
