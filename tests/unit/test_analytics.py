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
from tests.unit._module_copy import fresh_copy
from tests.unit._perf_budget import perf_budget

#: The implementations this process can run: the Python floor always, and the
#: compiled engine when it is installed with every kernel the module imports.
IMPLEMENTATIONS = ["python", *(["native"] if analytics_module._HAS_RUST else [])]


@pytest.fixture(autouse=True, params=IMPLEMENTATIONS)
def implementation(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    """Run every test against each implementation of the streak and series kernels."""
    if request.param == "python":
        monkeypatch.setattr(analytics_module, "_HAS_RUST", False)
    return str(request.param)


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
    assert eng.update_goal("intruder", g.goal_id, 9.0) is None
    assert eng.get_goals("intruder") == []
    assert eng.get_history("intruder") == []
    assert g.current_value == 5.0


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
    assert eng.dismiss_insight("intruder", iid) is False
    assert eng.get_insights("intruder") == []
    assert eng.dismiss_insight("u1", iid) is True
    assert eng.dismiss_insight("u1", "nonexistent") is False
    remaining = eng.get_insights("u1")
    assert all(i["insight_id"] != iid for i in remaining)

    # Dismissing the newest insight must not starve older active insights under limit=1.
    for _ in range(3):
        eng.record_session(_rec(user_id="u2", completed=False))
    for _ in range(2):
        eng.record_session(_rec(user_id="u2", completed=True))
    top = eng.get_insights("u2", limit=1)
    assert len(top) == 1
    assert top[0]["insight_type"] == "milestone"
    assert eng.dismiss_insight("u2", top[0]["insight_id"]) is True
    next_active = eng.get_insights("u2", limit=1)
    assert len(next_active) == 1
    assert next_active[0]["insight_type"] == "warning"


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
        assert eng.get_metrics("u1", time_range="all_time")["streak_days"] == 42


class TestStreakAndGoals:
    """Streak counting across calendar days and goal-progress units."""

    def test_streak_no_sessions(self) -> None:
        eng = SessionAnalytics()
        assert eng.get_metrics("ghost", time_range="all_time")["streak_days"] == 0
        assert eng._calc_streak("ghost") == 0

    def test_streak_consecutive_days(self) -> None:
        eng = SessionAnalytics()
        for day in ("20", "19", "18"):
            eng.record_session(_rec_on(f"2026-06-{day}T10:00:00+00:00"))
        assert eng.get_metrics("u1", time_range="all_time")["streak_days"] == 3

    def test_streak_breaks_on_gap(self) -> None:
        eng = SessionAnalytics()
        eng.record_session(_rec_on("2026-06-20T10:00:00+00:00"))
        eng.record_session(_rec_on("2026-06-18T10:00:00+00:00"))
        assert eng.get_metrics("u1", time_range="all_time")["streak_days"] == 1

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


def test_without_the_engine_the_module_selects_the_python_floor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An absent engine is detected at import and every kernel falls back to Python."""
    without = fresh_copy(analytics_module, monkeypatch, modules={"fluctara_engine": None})
    assert without._HAS_RUST is False
    assert fresh_copy(analytics_module, monkeypatch)._HAS_RUST is ("native" in IMPLEMENTATIONS)


if "native" in IMPLEMENTATIONS:

    def test_the_python_floor_and_the_engine_agree(monkeypatch: pytest.MonkeyPatch) -> None:
        """Both implementations give the same series statistics and streaks."""
        series = [[], [4.0], [10.0, 0.0, 0.0, 0.0], [2.0, 4.0, 4.0, 4.0, 5.0, 5.0, 7.0, 9.0]]
        series.append([float((i * 7) % 11) for i in range(30)])
        day_sets = [
            ["2026-11-01"],
            ["2026-11-01", "2026-11-02", "2026-11-03"],
            ["2026-11-01", "2026-11-03", "2026-11-04"],
            ["2026-10-30", "2026-10-31", "2026-11-01", "2026-11-01"],
        ]

        def run() -> tuple[list[object], list[int]]:
            values: list[object] = []
            for data in series:
                values.append(SessionAnalytics.ewma(data, alpha=0.3))
                values.append(SessionAnalytics.sma(data, window=3))
                values.append(SessionAnalytics.std_dev(data))
                values.append(SessionAnalytics.linear_predict(data, n_ahead=4))
            streaks = []
            for days in day_sets:
                engine = SessionAnalytics()
                for number, day in enumerate(days):
                    engine.record_session(
                        SessionRecord(
                            session_id=f"s{number}",
                            user_id="u1",
                            protocol_type="focus",
                            started_at=f"{day}T12:00:00+00:00",
                            duration_seconds=600,
                            completed=True,
                        )
                    )
                streaks.append(engine.get_metrics("u1", time_range="all_time")["streak_days"])
            return values, streaks

        monkeypatch.setattr(analytics_module, "_HAS_RUST", True)
        native = run()
        monkeypatch.setattr(analytics_module, "_HAS_RUST", False)
        floor = run()

        def flat(values: list[object]) -> list[float]:
            out: list[float] = []
            for value in values:
                out.extend(value if isinstance(value, list) else [float(str(value))])
            return out

        shape = [len(value) if isinstance(value, list) else -1 for value in native[0]]
        assert [len(value) if isinstance(value, list) else -1 for value in floor[0]] == shape
        assert flat(floor[0]) == pytest.approx(flat(native[0]), rel=1e-12, abs=1e-12)
        assert floor[1] == native[1]
