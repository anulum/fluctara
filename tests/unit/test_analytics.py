# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from datetime import UTC, datetime

from fluctara.analytics.engine import AnalyticsEngine, SessionRecord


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


def test_record_session():
    eng = AnalyticsEngine()
    result = eng.record_session(_rec())
    assert result["recorded"] is True
    assert "session_id" in result


def test_get_metrics_empty():
    eng = AnalyticsEngine()
    m = eng.get_metrics("u1")
    assert m["total_sessions"] == 0
    assert m["completion_rate"] == 0


def test_get_metrics_with_sessions():
    eng = AnalyticsEngine()
    eng.record_session(_rec(duration=600, completed=True, pre=3, post=7))
    eng.record_session(_rec(duration=900, completed=False))
    m = eng.get_metrics("u1", "all_time")
    assert m["total_sessions"] == 2
    assert m["completed_sessions"] == 1
    assert m["completion_rate"] == 0.5
    assert m["avg_pre_rating"] == 3.0
    assert m["avg_post_rating"] == 7.0


def test_get_history():
    eng = AnalyticsEngine()
    eng.record_session(_rec())
    eng.record_session(_rec())
    history = eng.get_history("u1")
    assert len(history) == 2


def test_get_trends_insufficient():
    eng = AnalyticsEngine()
    eng.record_session(_rec())
    t = eng.get_trends("u1")
    assert t["direction"] == "stable"


def test_get_trends_increasing():
    eng = AnalyticsEngine()
    eng.record_session(_rec(duration=300))
    eng.record_session(_rec(duration=300))
    eng.record_session(_rec(duration=900))
    eng.record_session(_rec(duration=900))
    t = eng.get_trends("u1", "duration")
    assert t["direction"] == "up"


def test_create_goal():
    eng = AnalyticsEngine()
    g = eng.create_goal("u1", "focus", 10.0, unit="sessions")
    assert g.goal_id
    assert g.target_value == 10.0
    assert g.user_id == "u1"


def test_get_goals_progress():
    eng = AnalyticsEngine()
    eng.create_goal("u1", "focus", 2.0, unit="sessions")
    eng.record_session(_rec())
    eng.record_session(_rec())
    goals = eng.get_goals("u1")
    assert len(goals) == 1
    assert goals[0]["current_value"] >= 2.0
    assert goals[0]["achieved"] is True


def test_update_goal():
    eng = AnalyticsEngine()
    g = eng.create_goal("u1", "sleep", 5.0)
    updated = eng.update_goal("u1", g.goal_id, 5.0)
    assert updated is not None
    assert updated.achieved is True
    assert eng.update_goal("u1", "nonexistent", 1.0) is None


def test_milestone_insight():
    eng = AnalyticsEngine()
    for _ in range(5):
        eng.record_session(_rec())
    insights = eng.get_insights("u1")
    assert any(i["insight_type"] == "milestone" for i in insights)


def test_warning_insight():
    eng = AnalyticsEngine()
    for _ in range(3):
        eng.record_session(_rec(completed=False))
    insights = eng.get_insights("u1")
    assert any(i["insight_type"] == "warning" for i in insights)


def test_dismiss_insight():
    eng = AnalyticsEngine()
    for _ in range(5):
        eng.record_session(_rec())
    insights = eng.get_insights("u1")
    assert len(insights) >= 1
    iid = insights[0]["insight_id"]
    assert eng.dismiss_insight("u1", iid) is True
    assert eng.dismiss_insight("u1", "nonexistent") is False
    remaining = eng.get_insights("u1")
    assert all(i["insight_id"] != iid for i in remaining)


def test_top_protocols():
    eng = AnalyticsEngine()
    eng.record_session(_rec(protocol="focus"))
    eng.record_session(_rec(protocol="focus"))
    eng.record_session(_rec(protocol="sleep"))
    m = eng.get_metrics("u1", "all_time")
    assert m["favorite_protocols"][0] == "focus"
