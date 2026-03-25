# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Tests for Batch 1 ORM engines: analytics, content, sleep, predictive, protocols."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.analytics.engine import SessionRecord
from fluctara.analytics.orm_engine import ORMAnalyticsEngine
from fluctara.content.orm_engine import ORMContentLibrary
from fluctara.db.models import Base
from fluctara.predictive.orm_engine import ORMPredictiveEngine
from fluctara.protocols.orm_engine import ORMClinicalProtocolEngine
from fluctara.sleep.orm_engine import ORMSleepEngine


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


# --- ORMAnalyticsEngine ---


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
        rec = SessionRecord(
            session_id=f"s{i}",
            user_id="u1",
            protocol_type="focus",
            started_at="2026-03-25T10:00:00Z",
            duration_seconds=1800,
            completed=True,
        )
        eng.record_session(rec)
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
    rec = SessionRecord(
        session_id="s1",
        user_id="u1",
        protocol_type="focus",
        started_at="2026-03-25T10:00:00Z",
        duration_seconds=600,
        completed=True,
    )
    eng.record_session(rec)
    assert eng.session_count("u1") == 1
    db.close()


# --- ORMContentLibrary ---


def test_content_create_playlist():
    db = _db()
    lib = ORMContentLibrary(db=db)
    pl = lib.create_playlist("u1", "My Focus Mix", content_ids=["c1", "c2"])
    assert pl["title"] == "My Focus Mix"
    assert len(pl["content_ids"]) == 2
    db.close()


def test_content_get_playlists():
    db = _db()
    lib = ORMContentLibrary(db=db)
    lib.create_playlist("u1", "A")
    lib.create_playlist("u1", "B")
    lib.create_playlist("u2", "C")
    assert len(lib.get_playlists("u1")) == 2
    assert len(lib.get_playlists("u2")) == 1
    db.close()


def test_content_delete_playlist():
    db = _db()
    lib = ORMContentLibrary(db=db)
    pl = lib.create_playlist("u1", "Temp")
    assert lib.delete_playlist(pl["playlist_id"]) is True
    assert lib.delete_playlist(pl["playlist_id"]) is False
    db.close()


def test_content_record_and_get_history():
    db = _db()
    lib = ORMContentLibrary(db=db)
    lib.record_play("u1", "c1", completed=True, rating=5)
    lib.record_play("u1", "c2", completed=False)
    history = lib.get_history("u1")
    assert len(history) == 2
    db.close()


def test_content_toggle_favorite():
    db = _db()
    lib = ORMContentLibrary(db=db)
    r1 = lib.toggle_favorite("u1", "c1")
    assert r1["favorited"] is True
    r2 = lib.toggle_favorite("u1", "c1")
    assert r2["favorited"] is False
    db.close()


# --- ORMSleepEngine ---


def test_sleep_start_session():
    db = _db()
    eng = ORMSleepEngine(db=db)
    s = eng.start_sleep_session("n3")
    assert s["target_stage"] == "n3"
    assert s["current_stage"] == "awake"
    db.close()


def test_sleep_update_stage():
    db = _db()
    eng = ORMSleepEngine(db=db)
    s = eng.start_sleep_session()
    result = eng.update_stage(s["session_id"], "n2", 15.0)
    assert result is not None
    assert result["current_stage"] == "n2"
    db.close()


def test_sleep_deep_tracking():
    db = _db()
    eng = ORMSleepEngine(db=db)
    s = eng.start_sleep_session()
    eng.update_stage(s["session_id"], "n3", 30.0)
    eng.update_stage(s["session_id"], "rem", 20.0)
    result = eng.end_sleep_session(s["session_id"])
    assert result is not None
    assert result["total_deep_min"] == 30.0
    assert result["total_rem_min"] == 20.0
    assert result["sleep_score"] > 0
    db.close()


def test_sleep_nonexistent_session():
    db = _db()
    eng = ORMSleepEngine(db=db)
    assert eng.update_stage("nonexistent", "n2") is None
    assert eng.end_sleep_session("nonexistent") is None
    db.close()


def test_sleep_circadian_profile():
    db = _db()
    eng = ORMSleepEngine(db=db)
    eng.set_circadian_profile("u1", "early", wake_time="06:00")
    profile = eng.get_circadian_profile("u1")
    assert profile is not None
    assert profile["chronotype"] == "early"
    assert profile["wake_time"] == "06:00"
    db.close()


# --- ORMPredictiveEngine ---


def test_predictive_record_metric():
    db = _db()
    eng = ORMPredictiveEngine(db=db)
    m = eng.record_metric("u1", "heart_rate", 72.0, source="watch")
    assert m["metric_type"] == "heart_rate"
    assert m["value"] == 72.0
    db.close()


def test_predictive_get_metrics():
    db = _db()
    eng = ORMPredictiveEngine(db=db)
    eng.record_metric("u1", "hrv", 45.0)
    eng.record_metric("u1", "hrv", 50.0)
    eng.record_metric("u2", "hrv", 60.0)
    assert len(eng.get_metrics("u1")) == 2
    assert len(eng.get_metrics("u2")) == 1
    db.close()


def test_predictive_risk_profile():
    db = _db()
    eng = ORMPredictiveEngine(db=db)
    r = eng.set_risk_profile("u1", "moderate", [{"factor": "sleep_deficit", "score": 0.7}])
    assert r["overall_risk"] == "moderate"
    loaded = eng.get_risk_profile("u1")
    assert loaded is not None
    assert loaded["overall_risk"] == "moderate"
    db.close()


def test_predictive_intervention():
    db = _db()
    eng = ORMPredictiveEngine(db=db)
    i = eng.create_intervention("u1", "Sleep hygiene program")
    assert i["status"] == "proposed"
    interventions = eng.get_interventions("u1")
    assert len(interventions) == 1
    db.close()


# --- ORMClinicalProtocolEngine ---


def test_protocols_gamma_session():
    db = _db()
    eng = ORMClinicalProtocolEngine(db=db)
    s = eng.start_gamma_session(duration_min=60)
    assert s["protocol"] == "gamma_40hz"
    assert s["status"] == "active"
    db.close()


def test_protocols_vagus_session():
    db = _db()
    eng = ORMClinicalProtocolEngine(db=db)
    s = eng.start_vagus_session(mode="low_frequency")
    assert s["mode"] == "low_frequency"
    db.close()


def test_protocols_hrv_session():
    db = _db()
    eng = ORMClinicalProtocolEngine(db=db)
    s = eng.start_hrv_session(target_hz=0.1, duration_min=20)
    assert s["target_hz"] == 0.1
    db.close()


def test_protocols_end_session():
    db = _db()
    eng = ORMClinicalProtocolEngine(db=db)
    s = eng.start_gamma_session()
    result = eng.end_session("gamma", s["session_id"])
    assert result is not None
    assert result["status"] == "completed"
    db.close()


def test_protocols_get_session():
    db = _db()
    eng = ORMClinicalProtocolEngine(db=db)
    s = eng.start_vagus_session()
    loaded = eng.get_session("vagus", s["session_id"])
    assert loaded is not None
    assert loaded["protocol"] == "vagus_nerve"
    db.close()


def test_protocols_list_sessions():
    db = _db()
    eng = ORMClinicalProtocolEngine(db=db)
    eng.start_gamma_session()
    eng.start_gamma_session()
    sessions = eng.list_sessions_by_type("gamma")
    assert len(sessions) == 2
    db.close()


def test_protocols_end_nonexistent():
    db = _db()
    eng = ORMClinicalProtocolEngine(db=db)
    assert eng.end_session("gamma", "fake") is None
    db.close()
