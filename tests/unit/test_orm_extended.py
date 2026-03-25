# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Tests for extended ORM engine methods added during API wiring."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.analytics.engine import SessionRecord
from fluctara.analytics.orm_engine import ORMAnalyticsEngine
from fluctara.content.orm_engine import ORMContentLibrary
from fluctara.db.models import Base
from fluctara.predictive.orm_engine import ORMPredictiveEngine
from fluctara.sleep.orm_engine import ORMSleepEngine


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


# --- Analytics extended ---


def test_analytics_get_metrics_with_data():
    eng = ORMAnalyticsEngine(db=_db())
    rec = SessionRecord(
        session_id="s1",
        user_id="u1",
        protocol_type="focus",
        started_at="2026-03-25T10:00:00Z",
        duration_seconds=1800,
        completed=True,
    )
    eng.record_session(rec)
    metrics = eng.get_metrics("u1")
    assert metrics["total_sessions"] == 1
    assert metrics["completion_rate"] == 1.0
    assert metrics["total_duration_min"] == 30.0


def test_analytics_get_metrics_empty():
    eng = ORMAnalyticsEngine(db=_db())
    metrics = eng.get_metrics("nobody")
    assert metrics["total_sessions"] == 0


def test_analytics_get_history():
    eng = ORMAnalyticsEngine(db=_db())
    rec = SessionRecord(
        session_id="s1",
        user_id="u1",
        protocol_type="focus",
        started_at="2026-03-25T10:00:00Z",
        duration_seconds=600,
        completed=True,
    )
    eng.record_session(rec)
    history = eng.get_history("u1")
    assert len(history) == 1


def test_analytics_trends():
    eng = ORMAnalyticsEngine(db=_db())
    for i in range(5):
        rec = SessionRecord(
            session_id=f"s{i}",
            user_id="u1",
            protocol_type="focus",
            started_at=f"2026-03-{20 + i}T10:00:00Z",
            duration_seconds=600 + i * 100,
            completed=True,
        )
        eng.record_session(rec)
    trends = eng.get_trends("u1")
    assert trends["data_points"] == 5
    assert trends["direction"] in ("improving", "declining", "stable")


def test_analytics_trends_insufficient():
    eng = ORMAnalyticsEngine(db=_db())
    trends = eng.get_trends("u1")
    assert trends["direction"] == "stable"
    assert trends["data_points"] == 0


def test_analytics_update_goal():
    eng = ORMAnalyticsEngine(db=_db())
    goal = eng.create_goal("u1", "focus", 10.0)
    updated = eng.update_goal("u1", goal["goal_id"], 7.0)
    assert updated is not None
    assert updated["current_value"] == 7.0
    assert updated["achieved"] is False


def test_analytics_update_goal_achieved():
    eng = ORMAnalyticsEngine(db=_db())
    goal = eng.create_goal("u1", "focus", 5.0)
    updated = eng.update_goal("u1", goal["goal_id"], 5.0)
    assert updated["achieved"] is True


def test_analytics_update_goal_not_found():
    eng = ORMAnalyticsEngine(db=_db())
    assert eng.update_goal("u1", "fake", 1.0) is None


def test_analytics_dismiss_insight():
    eng = ORMAnalyticsEngine(db=_db())
    assert eng.dismiss_insight("u1", "fake") is False


# --- Content extended ---


def test_content_list_content():
    lib = ORMContentLibrary(db=_db())
    items = lib.list_content()
    assert len(items) > 0


def test_content_list_by_category():
    lib = ORMContentLibrary(db=_db())
    items = lib.list_content(category="sleep")
    assert all(i["category"] == "sleep" for i in items)


def test_content_get_categories():
    lib = ORMContentLibrary(db=_db())
    cats = lib.get_categories()
    assert len(cats) > 0
    assert all("category" in c and "count" in c for c in cats)


def test_content_get_featured():
    lib = ORMContentLibrary(db=_db())
    featured = lib.get_featured()
    assert all(f["featured"] is True for f in featured)


def test_content_rate():
    lib = ORMContentLibrary(db=_db())
    items = lib.list_content(limit=1)
    if items:
        result = lib.rate_content(items[0]["content_id"], 5)
        assert result is not None


def test_content_recommendations():
    lib = ORMContentLibrary(db=_db())
    recs = lib.get_recommendations("u1")
    assert isinstance(recs, list)


# --- Sleep extended ---


def test_sleep_dream_session():
    eng = ORMSleepEngine(db=_db())
    s = eng.start_dream_session("lucid_induction")
    assert s["protocol"] == "lucid_induction"
    assert s["target_frequency"] == 6.3


def test_sleep_lucidity_cue():
    eng = ORMSleepEngine(db=_db())
    s = eng.start_dream_session()
    result = eng.send_lucidity_cue(s["session_id"])
    assert result is not None
    assert result["cues_sent"] == 1


def test_sleep_stop_dream():
    eng = ORMSleepEngine(db=_db())
    s = eng.start_dream_session()
    result = eng.stop_dream_session(s["session_id"], "Flying dream")
    assert result["dream_report"] == "Flying dream"


def test_sleep_list_dreams():
    eng = ORMSleepEngine(db=_db())
    eng.start_dream_session()
    eng.start_dream_session("dream_recall")
    dreams = eng.list_dream_sessions()
    assert len(dreams) == 2


def test_sleep_circadian_recommendation():
    eng = ORMSleepEngine(db=_db())
    eng.set_circadian_profile("u1", "intermediate")
    rec = eng.get_circadian_recommendation("u1", 10)
    assert "phase" in rec
    assert "protocol" in rec


def test_sleep_list_sessions():
    eng = ORMSleepEngine(db=_db())
    eng.start_sleep_session()
    eng.start_sleep_session("rem")
    sessions = eng.list_sleep_sessions()
    assert len(sessions) == 2


# --- Predictive extended ---


def test_predictive_compute_trend():
    eng = ORMPredictiveEngine(db=_db())
    for i in range(5):
        eng.record_metric("u1", "heart_rate", 70 + i)
    trend = eng.compute_trend("u1", "heart_rate")
    assert trend["sample_size"] == 5
    assert trend["trend"] in ("improving", "declining", "stable")


def test_predictive_assess_risk():
    eng = ORMPredictiveEngine(db=_db())
    risk = eng.assess_risk("u1")
    assert risk["overall_risk"] in ("low", "moderate", "high", "critical")


def test_predictive_cohort_lifecycle():
    eng = ORMPredictiveEngine(db=_db())
    c = eng.create_cohort("Test Cohort")
    eng.add_to_cohort(c["cohort_id"], "u1")
    eng.add_to_cohort(c["cohort_id"], "u2")
    loaded = eng.get_cohort(c["cohort_id"])
    assert len(loaded["member_ids"]) == 2
    eng.remove_from_cohort(c["cohort_id"], "u1")
    loaded = eng.get_cohort(c["cohort_id"])
    assert len(loaded["member_ids"]) == 1


def test_predictive_intervention_lifecycle():
    eng = ORMPredictiveEngine(db=_db())
    iv = eng.create_intervention("u1", "Sleep program")
    assert iv["status"] == "proposed"
    eng.start_intervention(iv["intervention_id"])
    started = eng.get_intervention(iv["intervention_id"])
    assert started["status"] == "active"
    eng.complete_intervention(iv["intervention_id"], 0.8)
    done = eng.get_intervention(iv["intervention_id"])
    assert done["status"] == "completed"
    assert done["effectiveness"] == 0.8


def test_predictive_forecast():
    eng = ORMPredictiveEngine(db=_db())
    for i in range(10):
        eng.record_metric("u1", "hrv", 40 + i)
    fc = eng.forecast("u1", "hrv", horizon_days=3)
    assert len(fc["predicted_values"]) == 3
    assert fc["confidence"] > 0


def test_predictive_forecast_insufficient():
    eng = ORMPredictiveEngine(db=_db())
    fc = eng.forecast("u1", "hrv")
    assert len(fc["predicted_values"]) == 0
    assert fc["confidence"] == 0.0


def test_predictive_population_summary():
    eng = ORMPredictiveEngine(db=_db())
    eng.record_metric("u1", "heart_rate", 72)
    eng.record_metric("u2", "heart_rate", 80)
    summary = eng.population_summary()
    assert summary["total_users"] == 2
