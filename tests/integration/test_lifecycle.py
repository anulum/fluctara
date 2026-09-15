# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Lifecycle
"""Integration tests: multi-engine lifecycle flows against a shared DB."""

from __future__ import annotations

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.analytics.orm_session_analytics import ORMSessionAnalytics
from fluctara.analytics.session_analytics import SessionRecord
from fluctara.community.orm_store import ORMCommunityStore
from fluctara.content.orm_library import ORMContentLibrary
from fluctara.db.models import Base
from fluctara.gamification.orm_store import ORMGamificationStore
from fluctara.notifications.orm_store import ORMNotificationStore
from fluctara.predictive.orm_store import ORMPredictiveHealthStore
from fluctara.reporting.orm_reports import ORMReportStore
from fluctara.sleep.orm_store import ORMSleepStore
from fluctara.therapy.suite import TherapySuite
from fluctara.wellnessai.suite import WellnessAI


def _shared_db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


def test_full_session_lifecycle() -> None:
    """User creates content playlist → runs session → analytics record → gamification XP."""
    db = _shared_db()

    # Create playlist
    lib = ORMContentLibrary(db=db)
    pl = lib.create_playlist("u1", "My Focus Mix", content_ids=["c1", "c2"])
    assert pl["title"] == "My Focus Mix"

    # Record a play
    lib.record_play("u1", "c1", completed=True, rating=5)

    # Record session in analytics
    analytics = ORMSessionAnalytics(db=db)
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
    gamification = ORMGamificationStore(db=db)
    gamification.add_xp("u1", 100)
    progress = gamification.get_progress("u1")
    assert progress["xp"] == 100

    # Send notification
    notif = ORMNotificationStore(db=db)
    notif.send("u1", "Session complete!", "Great 30-minute focus session.")
    assert notif.unread_count("u1") == 1

    db.close()


def test_sleep_to_wellness_flow() -> None:
    """Sleep session → record wellness metric → generate recommendation."""
    db = _shared_db()

    # Run sleep session
    sleep = ORMSleepStore(db=db)
    s = sleep.start_sleep_session("n3")
    sleep.update_stage(s["session_id"], "n2", 10.0)
    sleep.update_stage(s["session_id"], "n3", 45.0)
    sleep.update_stage(s["session_id"], "rem", 20.0)
    result = sleep.end_sleep_session(s["session_id"])
    assert result is not None
    assert result["total_deep_min"] == 45.0

    # Record wellness data through the persistent suite (survives a restart).
    wellness = WellnessAI(db=db)
    wellness.record_data("u1", "sleep_quality", 8.5)
    history = wellness.get_history("u1")
    assert len(history) == 1
    assert history[0]["metric"] == "sleep_quality"

    # A fresh suite on the same DB serves the recorded metric back.
    revived = WellnessAI(db=db).get_history("u1")
    assert len(revived) == 1

    db.close()


def test_therapy_and_reporting_flow() -> None:
    """Therapy session → mood log → generate report."""
    db = _shared_db()

    therapy = TherapySuite(db=db)
    sid = therapy.start_session("u1", "cbt")["id"]
    ended = therapy.end_session(sid, "u1")
    assert ended["ended_at"] is not None

    therapy.log_mood("u1", score=8, energy=7, anxiety=3, sleep_hours=7.5)
    therapy.log_mood("u1", score=8, energy=8, anxiety=2, sleep_hours=8.0)
    moods = therapy.get_mood_entries("u1")
    assert len(moods) == 2

    reporting = ORMReportStore(db=db)
    report = reporting.create_report("u1", "Therapy Progress", report_type="clinical")
    assert report["title"] == "Therapy Progress"

    db.close()


def test_group_session_flow() -> None:
    """Create group → participants join → gamification rewards."""
    db = _shared_db()

    community = ORMCommunityStore(db=db)
    group = community.create_group_session("host1", "host1", {"title": "focus_protocol"})
    community.join_group_session(group["session_id"], "u2")
    community.join_group_session(group["session_id"], "u3")

    updated = community.join_group_session(group["session_id"], "u2")  # duplicate join
    assert updated is not None
    assert len(updated["participants"]) == 3  # host1, u2, u3

    # Award XP to all participants
    gamification = ORMGamificationStore(db=db)
    for uid in ["host1", "u2", "u3"]:
        gamification.add_xp(uid, 50)

    assert gamification.get_progress("host1")["xp"] == 50
    assert gamification.get_progress("u2")["xp"] == 50

    db.close()


def test_predictive_health_flow() -> None:
    """Record metrics → set risk → create intervention."""
    db = _shared_db()

    pred = ORMPredictiveHealthStore(db=db)
    pred.record_metric("u1", "heart_rate", 72.0)
    pred.record_metric("u1", "hrv_rmssd", 45.0)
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
    assert risk is not None
    assert risk["overall_risk"] == "moderate"

    pred.create_intervention("u1", "Stress reduction protocol")
    interventions = pred.get_interventions("u1")
    assert len(interventions) == 1

    db.close()


def test_cross_engine_user_isolation() -> None:
    """Verify that user A's data doesn't leak into user B's queries."""
    db = _shared_db()

    analytics = ORMSessionAnalytics(db=db)
    wellness = WellnessAI(db=db)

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
        wellness.record_data(uid, "stress", 0.5)

    assert analytics.session_count("alice") == 1
    assert analytics.session_count("bob") == 1
    assert len(wellness.get_history("alice")) == 1
    assert len(wellness.get_history("bob")) == 1

    db.close()
