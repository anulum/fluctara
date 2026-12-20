# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Analytics ORM
"""Unit tests for the persistent ORMSessionAnalytics.

Relocated from the dissolved test_orm_batch1.py bucket, which was the only cover
of this ORM engine (test_analytics.py covers the in-memory analytics/engine.py,
not the ORM variant), and extended to exercise the reporting methods the bucket
left untested (history, metrics, trends, goal update, insights).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from fluctara.analytics.orm_session_analytics import (
    ORMSessionAnalytics,
    forget_session_biometrics,
)
from fluctara.analytics.session_analytics import SessionAnalytics, SessionRecord
from fluctara.db.models import Base
from tests.orm_session_support import owned_session


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return owned_session(engine)


def _record(
    eng: ORMSessionAnalytics,
    session_id: str,
    duration_seconds: int,
    *,
    completed: bool = True,
    started_at: str = "2026-03-25T10:00:00Z",
    post_rating: int | None = None,
) -> None:
    eng.record_session(
        SessionRecord(
            session_id=session_id,
            user_id="u1",
            protocol_type="focus",
            started_at=started_at,
            duration_seconds=duration_seconds,
            completed=completed,
            post_rating=post_rating,
        )
    )


def test_analytics_record_session() -> None:
    db = _db()
    eng = ORMSessionAnalytics(db=db)
    rec = SessionRecord(
        session_id="s1",
        user_id="u1",
        protocol_type="focus",
        started_at="2026-03-25T10:00:00Z",
        duration_seconds=1800,
        completed=True,
    )
    result = eng.record_session(rec)
    assert result["recorded"] is True
    assert result["session_id"] == "s1"

    eng.record_session(
        SessionRecord(
            session_id="s2",
            user_id="u1",
            protocol_type="focus",
            started_at="2026-03-25T11:00:00Z",
            duration_seconds=900,
            completed=True,
            pre_rating=3,
            post_rating=8,
            biometrics={"hr": 72, "hrv": 48},
        )
    )
    eng.record_session(
        SessionRecord(
            session_id="s3",
            user_id="u2",
            protocol_type="sleep",
            started_at="2026-03-25T12:00:00Z",
            duration_seconds=1200,
            completed=True,
            biometrics={"hr": 64},
        )
    )
    assert forget_session_biometrics("u1", db) == 1
    assert forget_session_biometrics("u1", db) == 0
    u1_sessions = {s["session_id"]: s for s in eng.get_sessions("u1")}
    assert u1_sessions["s1"]["biometrics"] == {}
    assert u1_sessions["s2"]["biometrics"] == {}
    assert u1_sessions["s2"]["post_rating"] == 8
    u2_sessions = eng.get_sessions("u2")
    assert len(u2_sessions) == 1
    assert u2_sessions[0]["biometrics"] == {"hr": 64}
    db.close()


def test_analytics_get_sessions() -> None:
    db = _db()
    eng = ORMSessionAnalytics(db=db)
    for i in range(3):
        _record(eng, f"s{i}", 1800)
    sessions = eng.get_sessions("u1")
    assert len(sessions) == 3
    db.close()


def test_analytics_create_goal() -> None:
    db = _db()
    eng = ORMSessionAnalytics(db=db)
    goal = eng.create_goal("u1", "focus", 10.0, unit="sessions")
    assert goal["user_id"] == "u1"
    assert goal["goal_type"] == "focus"
    goals = eng.get_goals("u1")
    assert len(goals) == 1
    db.close()


def test_analytics_delete_goal() -> None:
    db = _db()
    eng = ORMSessionAnalytics(db=db)
    goal = eng.create_goal("u1", "sleep", 7.0)
    # Foreign user cannot delete another account's goal when owner-scoped.
    assert eng.delete_goal(goal["goal_id"], user_id="intruder") is False
    assert eng.delete_goal(goal["goal_id"], user_id="u1") is True
    assert eng.delete_goal(goal["goal_id"], user_id="u1") is False
    goal2 = eng.create_goal("u1", "focus", 5.0)
    assert eng.delete_goal(goal2["goal_id"]) is True
    assert eng.delete_goal(goal2["goal_id"]) is False
    db.close()


def test_analytics_session_count() -> None:
    db = _db()
    eng = ORMSessionAnalytics(db=db)
    assert eng.session_count("u1") == 0
    _record(eng, "s1", 600)
    assert eng.session_count("u1") == 1
    db.close()


def test_analytics_get_history() -> None:
    db = _db()
    eng = ORMSessionAnalytics(db=db)
    for i in range(2):
        _record(eng, f"s{i}", 900)
    history = eng.get_history("u1")
    assert len(history) == 2
    db.close()


def test_analytics_get_metrics_empty() -> None:
    db = _db()
    eng = ORMSessionAnalytics(db=db)
    metrics = eng.get_metrics("u1")
    assert metrics["total_sessions"] == 0
    assert metrics["completion_rate"] == 0
    assert metrics["avg_duration_min"] == 0
    db.close()


def test_analytics_get_metrics_with_sessions() -> None:
    db = _db()
    eng = ORMSessionAnalytics(db=db)
    now = datetime.now(UTC).isoformat()
    _record(eng, "s1", 1800, completed=True, started_at=now)
    _record(eng, "s2", 600, completed=False, started_at=now)
    metrics = eng.get_metrics("u1")
    assert metrics["total_sessions"] == 2
    assert metrics["completed_sessions"] == 1
    assert metrics["total_duration_min"] == 40.0
    assert metrics["avg_duration_min"] == 20.0
    assert metrics["completion_rate"] == 0.5
    db.close()


def test_analytics_get_trends_insufficient() -> None:
    db = _db()
    eng = ORMSessionAnalytics(db=db)
    _record(eng, "s1", 600)
    trends = eng.get_trends("u1")
    assert trends["direction"] == "stable"
    assert trends["data_points"] == 1
    db.close()


def test_analytics_get_trends_improving() -> None:
    db = _db()
    eng = ORMSessionAnalytics(db=db)
    mem = ORMSessionAnalytics(db=None)
    samples = (
        (60, False, 3),
        (120, False, 4),
        (900, True, 8),
        (1800, True, 9),
    )
    for i, (dur, completed, rating) in enumerate(samples):
        ts = f"2026-03-25T10:0{i}:00Z"
        _record(eng, f"s{i}", dur, completed=completed, started_at=ts, post_rating=rating)
        _record(mem, f"s{i}", dur, completed=completed, started_at=ts, post_rating=rating)
    for store in (eng, mem):
        dur_trend = store.get_trends("u1")
        assert dur_trend == {"metric": "duration", "direction": "improving", "data_points": 4}
        comp_trend = store.get_trends("u1", metric="completion_rate")
        assert comp_trend == {
            "metric": "completion_rate",
            "direction": "improving",
            "data_points": 4,
        }
        rate_trend = store.get_trends("u1", metric="rating")
        assert rate_trend == {"metric": "rating", "direction": "improving", "data_points": 4}
    db.close()


def test_analytics_get_trends_declining() -> None:
    db = _db()
    eng = ORMSessionAnalytics(db=db)
    mem = ORMSessionAnalytics(db=None)
    samples = (
        (1800, True, 9),
        (900, True, 8),
        (120, False, 4),
        (60, False, 2),
    )
    for i, (dur, completed, rating) in enumerate(samples):
        ts = f"2026-03-25T10:0{i}:00Z"
        _record(eng, f"s{i}", dur, completed=completed, started_at=ts, post_rating=rating)
        _record(mem, f"s{i}", dur, completed=completed, started_at=ts, post_rating=rating)
    for store in (eng, mem):
        dur_trend = store.get_trends("u1")
        assert dur_trend == {"metric": "duration", "direction": "declining", "data_points": 4}
        comp_trend = store.get_trends("u1", metric="completion")
        assert comp_trend == {"metric": "completion", "direction": "declining", "data_points": 4}
        rate_trend = store.get_trends("u1", metric="post_rating")
        assert rate_trend == {"metric": "post_rating", "direction": "declining", "data_points": 4}
    db.close()


def test_analytics_get_trends_stable() -> None:
    db = _db()
    eng = ORMSessionAnalytics(db=db)
    _record(eng, "s1", 600)
    _record(eng, "s2", 600)
    trends = eng.get_trends("u1")
    assert trends["direction"] == "stable"
    assert trends["data_points"] == 2
    db.close()


def test_analytics_update_goal_found() -> None:
    db = _db()
    eng = ORMSessionAnalytics(db=db)
    goal = eng.create_goal("u1", "focus", 10.0)
    updated = eng.update_goal("u1", goal["goal_id"], 12.0)
    assert updated is not None
    assert updated["current_value"] == 12.0
    assert updated["achieved"] is True
    db.close()


def test_analytics_update_goal_nonexistent() -> None:
    db = _db()
    eng = ORMSessionAnalytics(db=db)
    assert eng.update_goal("u1", "no-such-goal", 5.0) is None
    db.close()


def test_analytics_get_insights_empty() -> None:
    db = _db()
    eng = ORMSessionAnalytics(db=db)
    insights = eng.get_insights("u1")
    assert insights == []
    db.close()


def test_analytics_dismiss_insight_nonexistent() -> None:
    db = _db()
    eng = ORMSessionAnalytics(db=db)
    assert eng.dismiss_insight("u1", "no-such-insight") is False
    db.close()


def _record_at(
    eng: ORMSessionAnalytics,
    session_id: str,
    started_at: str,
    *,
    completed: bool = True,
    user_id: str = "u1",
) -> None:
    eng.record_session(
        SessionRecord(
            session_id=session_id,
            user_id=user_id,
            protocol_type="focus",
            started_at=started_at,
            duration_seconds=600,
            completed=completed,
        )
    )


def test_analytics_milestone_insight_persisted_at_five_sessions() -> None:
    # The ORM twin must GENERATE insights like the in-memory engine — before
    # this, production (ORM-wired) never had an insight to serve and the
    # route's dismiss success branch was dead (api/v1/analytics.py:212).
    db = _db()
    eng = ORMSessionAnalytics(db=db)
    for i in range(5):
        _record_at(eng, f"s{i}", f"2026-03-25T10:0{i}:00Z")
    insights = eng.get_insights("u1")
    assert len(insights) == 1
    milestone = insights[0]
    assert milestone["insight_type"] == "milestone"
    assert milestone["title"] == "5 Sessions Milestone"
    assert milestone["priority"] == "high"
    assert milestone["dismissed"] is False
    # a sixth session is not a milestone count — nothing new
    _record_at(eng, "s5", "2026-03-25T10:05:00Z")
    assert len(eng.get_insights("u1")) == 1
    db.close()


def test_analytics_completion_warning_when_three_most_recent_incomplete() -> None:
    db = _db()
    eng = ORMSessionAnalytics(db=db)
    for i in range(3):
        _record_at(eng, f"s{i}", f"2026-03-25T10:0{i}:00Z", completed=False)
    warnings = [i for i in eng.get_insights("u1") if i["insight_type"] == "warning"]
    assert len(warnings) == 1
    assert warnings[0]["title"] == "Completion dropping"
    # a completed session becomes the most recent — no second warning
    _record_at(eng, "s3", "2026-03-25T10:03:00Z", completed=True)
    warnings = [i for i in eng.get_insights("u1") if i["insight_type"] == "warning"]
    assert len(warnings) == 1
    db.close()


def test_analytics_dismiss_insight_owner_scoped() -> None:
    db = _db()
    eng = ORMSessionAnalytics(db=db)
    for i in range(5):
        _record_at(eng, f"s{i}", f"2026-03-25T10:0{i}:00Z")
    insight_id = eng.get_insights("u1")[0]["insight_id"]
    # a foreign caller cannot dismiss (indistinguishable from nonexistent)
    assert eng.dismiss_insight("intruder", insight_id) is False
    assert len(eng.get_insights("u1")) == 1
    # the owner can
    assert eng.dismiss_insight("u1", insight_id) is True
    assert eng.get_insights("u1") == []
    db.close()


def test_analytics_update_goal_foreign_user_is_none() -> None:
    db = _db()
    eng = ORMSessionAnalytics(db=db)
    goal = eng.create_goal("u1", "focus", 10.0)
    # a foreign caller's update is None (404 at the route), not a write
    assert eng.update_goal("intruder", goal["goal_id"], 9.0) is None
    assert eng.get_goals("u1")[0]["current_value"] == 0.0
    db.close()


def test_reporting_engine_parity() -> None:
    """Respect rolling cutoffs, future timestamps and unbounded history in both engines."""
    now = datetime.now(UTC)
    for engine in (SessionAnalytics(), ORMSessionAnalytics()):
        for index, age in enumerate((-1, 2, 45, 400)):
            stamp = (now - timedelta(days=age)).isoformat()
            engine.record_session(SessionRecord(str(index), "u1", "focus", stamp, 60, True))
        for name, count in (("today", 0), ("week", 1), ("quarter", 2), ("all", 4), ("all_time", 4)):
            assert engine.get_metrics("u1", name)["total_sessions"] == count
        with pytest.raises(ValueError, match="Unknown reporting range"):
            engine.get_metrics("u1", "unrecognised")
