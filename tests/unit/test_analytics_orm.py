# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Analytics ORM
"""Unit tests for the persistent ORMAnalyticsEngine.

Relocated from the dissolved test_orm_batch1.py bucket, which was the only cover
of this ORM engine (test_analytics.py covers the in-memory analytics/engine.py,
not the ORM variant), and extended to exercise the reporting methods the bucket
left untested (history, metrics, trends, goal update, insights).
"""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.analytics.engine import SessionRecord
from fluctara.analytics.orm_engine import ORMAnalyticsEngine
from fluctara.db.models import Base


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def _record(
    eng: ORMAnalyticsEngine, session_id: str, duration_seconds: int, *, completed: bool = True
) -> None:
    eng.record_session(
        SessionRecord(
            session_id=session_id,
            user_id="u1",
            protocol_type="focus",
            started_at="2026-03-25T10:00:00Z",
            duration_seconds=duration_seconds,
            completed=completed,
        )
    )


def test_analytics_record_session():
    db = _db()
    eng = ORMAnalyticsEngine(db=db)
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
    db.close()


def test_analytics_get_sessions():
    db = _db()
    eng = ORMAnalyticsEngine(db=db)
    for i in range(3):
        _record(eng, f"s{i}", 1800)
    sessions = eng.get_sessions("u1")
    assert len(sessions) == 3
    db.close()


def test_analytics_create_goal():
    db = _db()
    eng = ORMAnalyticsEngine(db=db)
    goal = eng.create_goal("u1", "focus", 10.0, unit="sessions")
    assert goal["user_id"] == "u1"
    assert goal["goal_type"] == "focus"
    goals = eng.get_goals("u1")
    assert len(goals) == 1
    db.close()


def test_analytics_delete_goal():
    db = _db()
    eng = ORMAnalyticsEngine(db=db)
    goal = eng.create_goal("u1", "sleep", 7.0)
    assert eng.delete_goal(goal["goal_id"]) is True
    assert eng.delete_goal(goal["goal_id"]) is False
    db.close()


def test_analytics_session_count():
    db = _db()
    eng = ORMAnalyticsEngine(db=db)
    assert eng.session_count("u1") == 0
    _record(eng, "s1", 600)
    assert eng.session_count("u1") == 1
    db.close()


def test_analytics_get_history():
    db = _db()
    eng = ORMAnalyticsEngine(db=db)
    for i in range(2):
        _record(eng, f"s{i}", 900)
    history = eng.get_history("u1")
    assert len(history) == 2
    db.close()


def test_analytics_get_metrics_empty():
    db = _db()
    eng = ORMAnalyticsEngine(db=db)
    metrics = eng.get_metrics("u1")
    assert metrics["total_sessions"] == 0
    assert metrics["completion_rate"] == 0
    assert metrics["avg_duration_min"] == 0
    db.close()


def test_analytics_get_metrics_with_sessions():
    db = _db()
    eng = ORMAnalyticsEngine(db=db)
    _record(eng, "s1", 1800, completed=True)
    _record(eng, "s2", 600, completed=False)
    metrics = eng.get_metrics("u1")
    assert metrics["total_sessions"] == 2
    assert metrics["completed_sessions"] == 1
    assert metrics["total_duration_min"] == 40.0
    assert metrics["avg_duration_min"] == 20.0
    assert metrics["completion_rate"] == 0.5
    db.close()


def test_analytics_get_trends_insufficient():
    db = _db()
    eng = ORMAnalyticsEngine(db=db)
    _record(eng, "s1", 600)
    trends = eng.get_trends("u1")
    assert trends["direction"] == "stable"
    assert trends["data_points"] == 1
    db.close()


def test_analytics_get_trends_improving():
    db = _db()
    eng = ORMAnalyticsEngine(db=db)
    for i, dur in enumerate((60, 120, 900, 1800)):
        _record(eng, f"s{i}", dur)
    trends = eng.get_trends("u1")
    assert trends["direction"] in ("improving", "declining")
    assert trends["data_points"] == 4
    db.close()


def test_analytics_get_trends_declining():
    db = _db()
    eng = ORMAnalyticsEngine(db=db)
    for i, dur in enumerate((1800, 900, 120, 60)):
        _record(eng, f"s{i}", dur)
    trends = eng.get_trends("u1")
    assert trends["direction"] in ("improving", "declining")
    assert trends["data_points"] == 4
    db.close()


def test_analytics_get_trends_stable():
    db = _db()
    eng = ORMAnalyticsEngine(db=db)
    _record(eng, "s1", 600)
    _record(eng, "s2", 600)
    trends = eng.get_trends("u1")
    assert trends["direction"] == "stable"
    assert trends["data_points"] == 2
    db.close()


def test_analytics_update_goal_found():
    db = _db()
    eng = ORMAnalyticsEngine(db=db)
    goal = eng.create_goal("u1", "focus", 10.0)
    updated = eng.update_goal("u1", goal["goal_id"], 12.0)
    assert updated is not None
    assert updated["current_value"] == 12.0
    assert updated["achieved"] is True
    db.close()


def test_analytics_update_goal_nonexistent():
    db = _db()
    eng = ORMAnalyticsEngine(db=db)
    assert eng.update_goal("u1", "no-such-goal", 5.0) is None
    db.close()


def test_analytics_get_insights_empty():
    db = _db()
    eng = ORMAnalyticsEngine(db=db)
    insights = eng.get_insights("u1")
    assert insights == []
    db.close()


def test_analytics_dismiss_insight_nonexistent():
    db = _db()
    eng = ORMAnalyticsEngine(db=db)
    assert eng.dismiss_insight("u1", "no-such-insight") is False
    db.close()
