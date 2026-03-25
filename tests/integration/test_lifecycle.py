# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Integration tests: multi-engine lifecycle flows against a shared DB."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.analytics.engine import SessionRecord
from fluctara.analytics.orm_engine import ORMAnalyticsEngine
from fluctara.community.orm_engine import ORMCommunityEngine
from fluctara.content.orm_engine import ORMContentLibrary
from fluctara.db.models import Base
from fluctara.gamification.orm_engine import ORMGamificationEngine
from fluctara.notifications.orm_engine import ORMNotificationEngine
from fluctara.predictive.orm_engine import ORMPredictiveEngine
from fluctara.reporting.orm_engine import ORMReportingEngine
from fluctara.sleep.orm_engine import ORMSleepEngine
from fluctara.therapy.orm_engine import ORMTherapyEngine
from fluctara.wellnessai.orm_engine import ORMWellnessAIEngine


def _shared_db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_full_session_lifecycle():
    """User creates content playlist → runs session → analytics record → gamification XP."""
    db = _shared_db()

    # Create playlist
    lib = ORMContentLibrary(db=db)
    pl = lib.create_playlist("u1", "My Focus Mix", content_ids=["c1", "c2"])
    assert pl["title"] == "My Focus Mix"

    # Record a play
    lib.record_play("u1", "c1", completed=True, rating=5)

    # Record session in analytics
    analytics = ORMAnalyticsEngine(db=db)
    rec = SessionRecord(
        session_id="sess1",
        user_id="u1",
        protocol_type="focus",
        started_at="2026-03-25T10:00:00Z",
        duration_seconds=1800,
        completed=True,
        post_rating=8,
    )
    analytics.record_session(rec)
    assert analytics.session_count("u1") == 1

    # Award XP for completing session
    gam = ORMGamificationEngine(db=db)
    gam.add_xp("u1", 100, source="session_complete")
    progress = gam.get_progress("u1")
    assert progress["xp"] == 100

    # Send notification
    notif = ORMNotificationEngine(db=db)
    notif.send("u1", "Session complete!", "Great 30-minute focus session.")
    assert notif.unread_count("u1") == 1

    db.close()


def test_sleep_to_wellness_flow():
    """Sleep session → record wellness metric → generate recommendation."""
    db = _shared_db()

    # Run sleep session
    sleep = ORMSleepEngine(db=db)
    s = sleep.start_sleep_session("n3")
    sleep.update_stage(s["session_id"], "n2", 10.0)
    sleep.update_stage(s["session_id"], "n3", 45.0)
    sleep.update_stage(s["session_id"], "rem", 20.0)
    result = sleep.end_sleep_session(s["session_id"])
    assert result["total_deep_min"] == 45.0

    # Record wellness data
    wellness = ORMWellnessAIEngine(db=db)
    wellness.create_record("u1", "sleep_quality", 8.5, notes="Deep sleep achieved")
    records = wellness.list_records("u1")
    assert len(records) == 1

    # Generate recommendation
    wellness.create_recommendation("u1", "Maintain sleep schedule")
    recs = wellness.list_recommendations("u1")
    assert len(recs) == 1

    db.close()


def test_therapy_and_reporting_flow():
    """Therapy session → mood log → generate report."""
    db = _shared_db()

    therapy = ORMTherapyEngine(db=db)
    s = therapy.create_session("u1", protocol_id="cbt")
    sid = s.get("session_id") or s.get("id")
    therapy.complete_session(sid)

    therapy.log_mood("u1", 7.5, notes="Feeling calmer after CBT")
    therapy.log_mood("u1", 8.0, notes="Good day")
    moods = therapy.list_mood_logs("u1")
    assert len(moods) == 2

    reporting = ORMReportingEngine(db=db)
    report = reporting.create_report("u1", "Therapy Progress", report_type="clinical")
    assert report["title"] == "Therapy Progress"

    db.close()


def test_group_session_flow():
    """Create group → participants join → gamification rewards."""
    db = _shared_db()

    community = ORMCommunityEngine(db=db)
    group = community.create_group_session("host1", "focus_protocol")
    community.join_group_session(group["session_id"], "u2")
    community.join_group_session(group["session_id"], "u3")

    updated = community.join_group_session(group["session_id"], "u2")  # duplicate join
    assert len(updated["participants"]) == 3  # host1, u2, u3

    # Award XP to all participants
    gam = ORMGamificationEngine(db=db)
    for uid in ["host1", "u2", "u3"]:
        gam.add_xp(uid, 50, source="group_session")

    assert gam.get_progress("host1")["xp"] == 50
    assert gam.get_progress("u2")["xp"] == 50

    db.close()


def test_predictive_health_flow():
    """Record metrics → set risk → create intervention."""
    db = _shared_db()

    pred = ORMPredictiveEngine(db=db)
    pred.record_metric("u1", "heart_rate", 72.0)
    pred.record_metric("u1", "hrv", 45.0)
    pred.record_metric("u1", "stress_index", 0.7)

    metrics = pred.get_metrics("u1")
    assert len(metrics) == 3

    pred.set_risk_profile(
        "u1",
        "moderate",
        [
            {"factor": "stress", "score": 0.7},
            {"factor": "sleep_deficit", "score": 0.4},
        ],
    )

    risk = pred.get_risk_profile("u1")
    assert risk["overall_risk"] == "moderate"

    pred.create_intervention("u1", "Stress reduction protocol")
    interventions = pred.get_interventions("u1")
    assert len(interventions) == 1

    db.close()


def test_cross_engine_user_isolation():
    """Verify that user A's data doesn't leak into user B's queries."""
    db = _shared_db()

    analytics = ORMAnalyticsEngine(db=db)
    wellness = ORMWellnessAIEngine(db=db)

    for uid in ["alice", "bob"]:
        rec = SessionRecord(
            session_id=f"s_{uid}",
            user_id=uid,
            protocol_type="focus",
            started_at="2026-03-25T10:00:00Z",
            duration_seconds=600,
            completed=True,
        )
        analytics.record_session(rec)
        wellness.create_record(uid, "stress", 0.5)

    assert analytics.session_count("alice") == 1
    assert analytics.session_count("bob") == 1
    assert len(wellness.list_records("alice")) == 1
    assert len(wellness.list_records("bob")) == 1

    db.close()
