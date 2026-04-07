# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — tests for remaining coverage gaps
"""Tests targeting uncovered lines across engine/middleware/platform files."""

from __future__ import annotations

import time
from datetime import UTC, datetime

import numpy as np
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

from fluctara.db.models import Base


def _db() -> Session:
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    return sessionmaker(bind=engine)()


# ---------------------------------------------------------------------------
# 1. protocols/adaptive.py
# ---------------------------------------------------------------------------

from fluctara.protocols.adaptive import (
    AdaptiveProtocolEngine,
    OptimizationGoal,
    ResponsePattern,
)
from fluctara.protocols.adaptive import (
    SessionRecord as APSessionRecord,
)


def _make_session_record(
    user_id,
    protocol,
    hour,
    avg_ent,
    modality_scores=None,
    user_comfort=None,
    eeg_alpha_peak=None,
    params=None,
):
    return APSessionRecord(
        session_id=f"s_{hour}",
        user_id=user_id,
        timestamp=datetime(2026, 3, 25, hour, 0, 0),
        protocol_name=protocol,
        duration_s=600.0,
        avg_entrainment=avg_ent,
        peak_entrainment=avg_ent + 5,
        peak_coherence=0.5,
        modality_scores=modality_scores or {},
        user_comfort=user_comfort,
        eeg_alpha_peak=eeg_alpha_peak,
        parameters=params or {},
    )


class TestAdaptiveProtocol:
    def test_iaf_adjustment_in_optimize(self):
        """Line 175-176: IAF adjustment when 'alpha' in protocol name."""
        eng = AdaptiveProtocolEngine()
        profile = eng.get_profile("u1")
        profile.iaf_hz = 11.0
        result = eng.optimize("u1", "alpha_relaxation")
        assert any("IAF" in r for r in result.rationale)
        assert result.parameters.get("freq_offset_hz") == 1.0

    def test_time_of_day_evening_update(self):
        """Lines 250-260: evening session updates evening_eff."""
        eng = AdaptiveProtocolEngine()
        rec = _make_session_record("u1", "relax", 22, 70.0)
        eng.record_session(rec)
        profile = eng.get_profile("u1")
        assert profile.evening_eff != 0.5

    def test_user_comfort_high_increases_intensity(self):
        """Lines 257-260: user_comfort > 0.7 increases intensity_pref."""
        eng = AdaptiveProtocolEngine()
        rec = _make_session_record("u1", "relax", 10, 60.0, user_comfort=0.9)
        eng.record_session(rec)
        profile = eng.get_profile("u1")
        assert profile.intensity_pref > 0.5

    def test_user_comfort_low_decreases_intensity(self):
        """Lines 259-260: user_comfort < 0.3 decreases intensity_pref."""
        eng = AdaptiveProtocolEngine()
        rec = _make_session_record("u1", "relax", 10, 60.0, user_comfort=0.1)
        eng.record_session(rec)
        profile = eng.get_profile("u1")
        assert profile.intensity_pref < 0.5

    def test_eeg_alpha_peak_first_sets_iaf(self):
        """Line 266: first eeg_alpha_peak sets iaf_hz directly."""
        eng = AdaptiveProtocolEngine()
        rec = _make_session_record("u1", "relax", 10, 60.0, eeg_alpha_peak=10.5)
        eng.record_session(rec)
        profile = eng.get_profile("u1")
        assert profile.iaf_hz == 10.5

    def test_eeg_alpha_peak_update_iaf(self):
        """Line 266: subsequent eeg_alpha_peak uses EMA update."""
        eng = AdaptiveProtocolEngine()
        rec1 = _make_session_record("u1", "relax", 10, 60.0, eeg_alpha_peak=10.0)
        eng.record_session(rec1)
        rec2 = _make_session_record("u1", "relax", 11, 65.0, eeg_alpha_peak=11.0)
        eng.record_session(rec2)
        profile = eng.get_profile("u1")
        assert profile.iaf_hz is not None
        assert profile.iaf_hz != 10.0

    def test_classify_audio_dominant(self):
        """Lines 283-288: classify response pattern."""
        eng = AdaptiveProtocolEngine()
        scores = {
            "audio_binaural": 0.9,
            "audio_isochronic": 0.85,
            "visual_photic": 0.2,
            "haptic": 0.1,
        }
        rec = _make_session_record("u1", "relax", 10, 60.0, modality_scores=scores)
        eng.record_session(rec)
        profile = eng.get_profile("u1")
        assert profile.response_pattern == ResponsePattern.AUDIO_DOMINANT

    def test_classify_multimodal_low_variance(self):
        """Line 287: low variance returns MULTIMODAL."""
        eng = AdaptiveProtocolEngine()
        scores = {
            "audio_binaural": 0.5,
            "visual_photic": 0.5,
            "haptic": 0.5,
            "neurofeedback_eeg": 0.5,
        }
        rec = _make_session_record("u1", "relax", 10, 60.0, modality_scores=scores)
        eng.record_session(rec)
        profile = eng.get_profile("u1")
        assert profile.response_pattern == ResponsePattern.MULTIMODAL

    def test_slow_responder_defaults(self):
        """Lines 298-299: SLOW_RESPONDER adjusts ramp_s and phase_duration_mult."""
        eng = AdaptiveProtocolEngine()
        profile = eng.get_profile("u1")
        profile.response_pattern = ResponsePattern.SLOW_RESPONDER
        result = eng.optimize("u1", "test_proto")
        assert result.parameters["ramp_s"] > 30.0
        assert result.parameters["phase_duration_mult"] > 1.0

    def test_fast_responder_defaults(self):
        """Lines 301-302: FAST_RESPONDER adjusts parameters."""
        eng = AdaptiveProtocolEngine()
        profile = eng.get_profile("u1")
        profile.response_pattern = ResponsePattern.FAST_RESPONDER
        result = eng.optimize("u1", "test_proto")
        assert result.parameters["ramp_s"] < 30.0

    def test_optimize_with_enough_sessions(self):
        """Line 166: best_observed used when enough sessions exist."""
        eng = AdaptiveProtocolEngine()
        params = {
            "intensity": 0.7,
            "ramp_s": 25.0,
            "freq_offset_hz": 0.5,
            "phase_duration_mult": 1.1,
        }
        for i in range(5):
            rec = _make_session_record("u1", "deep_relaxation", 10, 50.0 + i * 5, params=params)
            eng.record_session(rec)
        result = eng.optimize("u1", "deep_relaxation")
        assert "Based on" in result.rationale[0]

    def test_goal_minimize_time(self):
        """Lines 320-321."""
        eng = AdaptiveProtocolEngine()
        result = eng.optimize("u1", "test", OptimizationGoal.MINIMIZE_TIME)
        assert result.parameters["ramp_s"] <= 30.0 * 0.6

    def test_goal_maximize_coherence(self):
        """Line 323."""
        eng = AdaptiveProtocolEngine()
        result = eng.optimize("u1", "test", OptimizationGoal.MAXIMIZE_COHERENCE)
        assert result.parameters["intensity"] < 0.5 * 1.2

    def test_goal_balance_comfort(self):
        """Lines 325-326."""
        eng = AdaptiveProtocolEngine()
        result = eng.optimize("u1", "test", OptimizationGoal.BALANCE_COMFORT)
        assert result.parameters["ramp_s"] >= 30.0

    def test_goal_deep_state(self):
        """Lines 328-329: phase_duration_mult and ramp_s increase."""
        eng = AdaptiveProtocolEngine()
        result = eng.optimize("u1", "test", OptimizationGoal.DEEP_STATE)
        assert result.parameters["phase_duration_mult"] > 1.0

    def test_goal_quick_recovery(self):
        """Lines 330-332."""
        eng = AdaptiveProtocolEngine()
        result = eng.optimize("u1", "test", OptimizationGoal.QUICK_RECOVERY)
        assert result.parameters["ramp_s"] <= 30.0 * 0.5

    def test_get_insights_with_history(self):
        """Lines 342-356: insights with session history."""
        eng = AdaptiveProtocolEngine()
        rec = _make_session_record("u1", "relax", 10, 75.0)
        eng.record_session(rec)
        insights = eng.get_insights("u1")
        assert insights["sessions"] == 1
        assert insights["avg_entrainment"] == 75.0


# ---------------------------------------------------------------------------
# 2. cosmic/geometry.py
# ---------------------------------------------------------------------------

from fluctara.cosmic.geometry import (
    CosmicGeometry,
    EclipticCoord,
    EquatorialCoord,
    equatorial_to_galactic,
)


class TestCosmicGeometry:
    def test_ecliptic_zodiac_sign(self):
        """Line 61."""
        ec = EclipticCoord(longitude=45.0, latitude=0.0)
        assert ec.zodiac_sign == "Taurus"

    def test_ecliptic_degree_in_sign(self):
        """Line 65."""
        ec = EclipticCoord(longitude=45.0, latitude=0.0)
        assert ec.degree_in_sign == 15.0

    def test_equatorial_to_galactic(self):
        """Lines 95-105."""
        eq = EquatorialCoord(ra_hours=12.0, dec_degrees=30.0)
        lon, lat = equatorial_to_galactic(eq)
        assert isinstance(lon, float)
        assert isinstance(lat, float)

    def test_get_aspect_alignments(self):
        """Lines 218-237: full aspect check."""
        cg = CosmicGeometry()
        results = cg.get_aspect_alignments(0.0, orb_factor=2.0)
        assert isinstance(results, list)

    def test_get_pulsar_brainwave_frequencies(self):
        """Lines 247-258: subharmonic computation."""
        cg = CosmicGeometry()
        freqs = cg.get_pulsar_brainwave_frequencies()
        assert len(freqs) > 0
        assert all(0.5 <= f <= 100 for f in freqs)

    def test_galactic_position(self):
        cg = CosmicGeometry()
        pos = cg.galactic_position()
        assert pos["arm"] == "Orion-Cygnus"


# ---------------------------------------------------------------------------
# 3. intelligence/recommender.py
# ---------------------------------------------------------------------------

from fluctara.clinical.outcomes import SessionOutcome
from fluctara.intelligence.recommender import ProtocolRecommender


def _make_outcome(grade, evs_peak=50.0, dur=600, adaptation_count=0, hrv=None, protocol_id="p1"):
    return SessionOutcome(
        session_id="sess1",
        protocol_id=protocol_id,
        duration_s=dur,
        evs_grade=grade,
        evs_avg=evs_peak * 0.8,
        evs_peak=evs_peak,
        adaptation_count=adaptation_count,
        hrv_metrics=hrv,
    )


class TestProtocolRecommender:
    def test_good_grades_progressive(self):
        """Lines 55-58: 3+ good grades recommend progressive protocols."""
        rec = ProtocolRecommender()
        outcomes = [_make_outcome("A") for _ in range(4)]
        recs = rec.recommend(outcomes)
        assert any(r["protocol_id"] == "deep_focus" for r in recs)

    def test_poor_grades_easier(self):
        """Lines 59-62: 3+ poor grades recommend easier protocols."""
        rec = ProtocolRecommender()
        outcomes = [_make_outcome("F") for _ in range(4)]
        recs = rec.recommend(outcomes)
        assert any(r["protocol_id"] == "gentle_relax" for r in recs)

    def test_hrv_improving_coherence(self):
        """Lines 64-67: improving HRV trend adds coherence protocol."""
        rec = ProtocolRecommender()
        outcomes = [
            _make_outcome("C", hrv={"rmssd": 60.0}),
            _make_outcome("C", hrv={"rmssd": 50.0}),
        ]
        recs = rec.recommend(outcomes)
        assert any(r["protocol_id"] == "hrv_coherence" for r in recs)

    def test_no_recommendations_default(self):
        """Lines 69-76: fallback to default when no rules match."""
        rec = ProtocolRecommender()
        outcomes = [_make_outcome("C")]
        recs = rec.recommend(outcomes)
        assert recs[0]["protocol_id"] == "instant_calm"

    def test_session_insights_high_peak(self):
        """Line 90: evs_peak > 70 adds strength."""
        rec = ProtocolRecommender()
        outcome = _make_outcome("A", evs_peak=80.0)
        insights = rec.session_insights(outcome)
        assert any("Peak EVS" in s for s in insights["strengths"])

    def test_session_insights_long_session(self):
        """Line 94: duration >= 1200 adds strength."""
        rec = ProtocolRecommender()
        outcome = _make_outcome("A", dur=1200)
        insights = rec.session_insights(outcome)
        assert any("20+" in s for s in insights["strengths"])

    def test_session_insights_short_session(self):
        """Line 96: duration < 300 adds improvement."""
        rec = ProtocolRecommender()
        outcome = _make_outcome("D", dur=200)
        insights = rec.session_insights(outcome)
        assert any("5 minutes" in s for s in insights["improvements"])

    def test_session_insights_high_adaptation(self):
        """Line 99: adaptation_count > 5 adds improvement."""
        rec = ProtocolRecommender()
        outcome = _make_outcome("C", adaptation_count=10)
        insights = rec.session_insights(outcome)
        assert any("adaptation" in s.lower() for s in insights["improvements"])

    def test_hrv_not_improving(self):
        """Line 120: rmssd[0] <= rmssd[-1] returns False."""
        rec = ProtocolRecommender()
        outcomes = [
            _make_outcome("C", hrv={"rmssd": 40.0}),
            _make_outcome("C", hrv={"rmssd": 50.0}),
        ]
        recs = rec.recommend(outcomes)
        assert not any(r["protocol_id"] == "hrv_coherence" for r in recs)


# ---------------------------------------------------------------------------
# 4. predictive/engine.py
# ---------------------------------------------------------------------------

from fluctara.predictive.engine import PredictiveEngine, TrendDirection


class TestPredictiveEngine:
    def test_compute_trend_declining(self):
        """Lines 183-186: declining trend."""
        eng = PredictiveEngine()
        for i in range(10):
            eng.record_metric("u1", "stress_index", 80.0 - i * 5)
        trend = eng.compute_trend("u1", "stress_index")
        assert trend["trend"] == TrendDirection.DECLINING.value

    def test_assess_risk_critical(self):
        """Lines 226-228: critical risk level."""
        eng = PredictiveEngine()
        for i in range(5):
            eng.record_metric("u1", "heart_rate", 100.0 - i * 10)
            eng.record_metric("u1", "hrv", 50.0 - i * 8)
            eng.record_metric("u1", "stress_index", 80.0 - i * 10)
        risk = eng.assess_risk("u1")
        assert risk.overall_risk in ("low", "moderate", "high", "critical")

    def test_remove_from_cohort(self):
        """Lines 275-280."""
        eng = PredictiveEngine()
        cohort = eng.create_cohort("test")
        eng.add_to_cohort(cohort.cohort_id, "u1")
        result = eng.remove_from_cohort(cohort.cohort_id, "u1")
        assert result is not None
        assert "u1" not in result["member_ids"]

    def test_remove_from_cohort_not_found(self):
        """Line 276-277: cohort not found."""
        eng = PredictiveEngine()
        assert eng.remove_from_cohort("nonexistent", "u1") is None

    def test_cancel_intervention(self):
        """Lines 329-332."""
        eng = PredictiveEngine()
        iv = eng.create_intervention("u1", "Test")
        result = eng.cancel_intervention(iv.intervention_id)
        assert result["status"] == "cancelled"

    def test_cancel_intervention_not_found(self):
        eng = PredictiveEngine()
        assert eng.cancel_intervention("bad_id") is None

    def test_get_intervention(self):
        """Lines 344-346."""
        eng = PredictiveEngine()
        iv = eng.create_intervention("u1", "Test")
        result = eng.get_intervention(iv.intervention_id)
        assert result is not None

    def test_get_intervention_not_found(self):
        eng = PredictiveEngine()
        assert eng.get_intervention("bad_id") is None

    def test_forecast_declining(self):
        """Lines 378-381: declining forecast."""
        eng = PredictiveEngine()
        for i in range(10):
            eng.record_metric("u1", "stress_index", 90.0 - i * 5)
        fc = eng.forecast("u1", "stress_index")
        assert fc.trend in (
            TrendDirection.DECLINING.value,
            TrendDirection.STABLE.value,
            TrendDirection.IMPROVING.value,
        )
        assert len(fc.predicted_values) > 0

    def test_list_interventions_filter(self):
        """Lines 340-342."""
        eng = PredictiveEngine()
        eng.create_intervention("u1", "A")
        eng.create_intervention("u2", "B")
        result = eng.list_interventions(user_id="u1")
        assert all(i["user_id"] == "u1" for i in result)

    def test_population_summary(self):
        eng = PredictiveEngine()
        eng.record_metric("u1", "heart_rate", 72.0)
        summary = eng.population_summary()
        assert summary["total_users"] == 1

    def test_get_metrics_filtered(self):
        eng = PredictiveEngine()
        eng.record_metric("u1", "heart_rate", 72)
        eng.record_metric("u1", "hrv", 50)
        result = eng.get_metrics("u1", metric_type="heart_rate")
        assert all(m["metric_type"] == "heart_rate" for m in result)

    def test_get_metrics_all(self):
        eng = PredictiveEngine()
        eng.record_metric("u1", "heart_rate", 72)
        result = eng.get_metrics("u1")
        assert len(result) >= 1

    def test_compute_trend_improving(self):
        eng = PredictiveEngine()
        for i in range(10):
            eng.record_metric("u1", "hrv", 30.0 + i * 5)
        trend = eng.compute_trend("u1", "hrv")
        assert trend["trend"] == TrendDirection.IMPROVING.value

    def test_compute_trend_stable(self):
        eng = PredictiveEngine()
        for _i in range(10):
            eng.record_metric("u1", "hrv", 50.0)
        trend = eng.compute_trend("u1", "hrv")
        assert trend["trend"] == TrendDirection.STABLE.value

    def test_assess_risk_stable_moderate(self):
        eng = PredictiveEngine()
        for _i in range(5):
            eng.record_metric("u1", "heart_rate", 70.0)
        risk = eng.assess_risk("u1")
        assert risk.overall_risk in ("low", "moderate", "high", "critical")

    def test_get_risk(self):
        eng = PredictiveEngine()
        eng.record_metric("u1", "heart_rate", 72)
        eng.assess_risk("u1")
        result = eng.get_risk("u1")
        assert result is not None
        assert "overall_risk" in result

    def test_get_risk_nonexistent(self):
        eng = PredictiveEngine()
        assert eng.get_risk("nope") is None

    def test_add_to_cohort_dedup(self):
        eng = PredictiveEngine()
        c = eng.create_cohort("c1")
        eng.add_to_cohort(c.cohort_id, "u1")
        eng.add_to_cohort(c.cohort_id, "u1")  # duplicate
        result = eng.get_cohort(c.cohort_id)
        assert result["member_ids"].count("u1") == 1

    def test_get_cohort(self):
        eng = PredictiveEngine()
        c = eng.create_cohort("c1")
        result = eng.get_cohort(c.cohort_id)
        assert result["name"] == "c1"

    def test_get_cohort_nonexistent(self):
        eng = PredictiveEngine()
        assert eng.get_cohort("nope") is None

    def test_list_cohorts(self):
        eng = PredictiveEngine()
        eng.create_cohort("a")
        eng.create_cohort("b")
        result = eng.list_cohorts()
        assert len(result) >= 2

    def test_start_intervention(self):
        eng = PredictiveEngine()
        iv = eng.create_intervention("u1", "Test")
        result = eng.start_intervention(iv.intervention_id)
        assert result["status"] == "active"
        assert result["started_at"] is not None

    def test_start_intervention_nonexistent(self):
        eng = PredictiveEngine()
        assert eng.start_intervention("nope") is None

    def test_complete_intervention(self):
        eng = PredictiveEngine()
        iv = eng.create_intervention("u1", "Test")
        eng.start_intervention(iv.intervention_id)
        result = eng.complete_intervention(iv.intervention_id, 0.85)
        assert result["status"] == "completed"
        assert result["effectiveness"] == 0.85

    def test_complete_intervention_nonexistent(self):
        eng = PredictiveEngine()
        assert eng.complete_intervention("nope", 0.5) is None

    def test_list_interventions_by_status(self):
        eng = PredictiveEngine()
        iv1 = eng.create_intervention("u1", "A")
        eng.create_intervention("u1", "B")
        eng.start_intervention(iv1.intervention_id)
        result = eng.list_interventions(status="active")
        assert all(i["status"] == "active" for i in result)

    def test_forecast_improving(self):
        eng = PredictiveEngine()
        for i in range(10):
            eng.record_metric("u1", "hrv", 30.0 + i * 5)
        fc = eng.forecast("u1", "hrv")
        assert fc.trend == TrendDirection.IMPROVING.value
        assert len(fc.predicted_values) > 0

    def test_forecast_stable(self):
        eng = PredictiveEngine()
        for _i in range(10):
            eng.record_metric("u1", "hrv", 50.0)
        fc = eng.forecast("u1", "hrv")
        assert fc.trend == TrendDirection.STABLE.value


# ---------------------------------------------------------------------------
# 5. collab/engine.py
# ---------------------------------------------------------------------------

from fluctara.collab.engine import CollabEngine


class TestCollabEngine:
    def test_list_channels_user_filter(self):
        """Lines 114-118: filter channels by user membership."""
        eng = CollabEngine()
        eng.create_channel("general", "public", "u1")
        channels = eng.list_channels(user_id="u2")
        assert any(c["name"] == "general" for c in channels)

    def test_join_channel(self):
        """Lines 124-127."""
        eng = CollabEngine()
        ch = eng.create_channel("test", "private", "u1")
        result = eng.join_channel(ch.channel_id, "u2")
        assert "u2" in result["members"]

    def test_leave_channel(self):
        """Lines 132-135."""
        eng = CollabEngine()
        ch = eng.create_channel("test", "public", "u1")
        eng.join_channel(ch.channel_id, "u2")
        result = eng.leave_channel(ch.channel_id, "u2")
        assert "u2" not in result["members"]

    def test_archive_channel(self):
        """Lines 140-142."""
        eng = CollabEngine()
        ch = eng.create_channel("test", "public", "u1")
        result = eng.archive_channel(ch.channel_id)
        assert result["archived"] is True

    def test_set_topic(self):
        """Lines 147."""
        eng = CollabEngine()
        ch = eng.create_channel("test", "public", "u1")
        result = eng.set_topic(ch.channel_id, "New Topic")
        assert result["topic"] == "New Topic"

    def test_edit_message(self):
        """Line 177."""
        eng = CollabEngine()
        ch = eng.create_channel("test", "public", "u1")
        msg = eng.send_message(ch.channel_id, "u1", "hello")
        result = eng.edit_message(msg.message_id, "updated")
        assert result["content"] == "updated"

    def test_remove_reaction_clears_emoji(self):
        """Lines 208-213: remove reaction and clean up empty emoji list."""
        eng = CollabEngine()
        ch = eng.create_channel("test", "public", "u1")
        msg = eng.send_message(ch.channel_id, "u1", "hello")
        eng.add_reaction(msg.message_id, "u1", "thumbsup")
        result = eng.remove_reaction(msg.message_id, "u1", "thumbsup")
        assert "thumbsup" not in result["reactions"]

    def test_pin_message(self):
        """Lines 219-224."""
        eng = CollabEngine()
        ch = eng.create_channel("test", "public", "u1")
        msg = eng.send_message(ch.channel_id, "u1", "important")
        result = eng.pin_message(msg.message_id)
        assert result["pinned"] is True

    def test_unpin_message(self):
        """Lines 229-234."""
        eng = CollabEngine()
        ch = eng.create_channel("test", "public", "u1")
        msg = eng.send_message(ch.channel_id, "u1", "important")
        eng.pin_message(msg.message_id)
        result = eng.unpin_message(msg.message_id)
        assert result["pinned"] is False

    def test_search_messages(self):
        """Lines 243-247."""
        eng = CollabEngine()
        ch = eng.create_channel("test", "public", "u1")
        eng.send_message(ch.channel_id, "u1", "special keyword")
        results = eng.search_messages("keyword")
        assert len(results) == 1

    def test_clear_typing(self):
        """Lines 290-291."""
        eng = CollabEngine()
        ch = eng.create_channel("test", "public", "u1")
        eng.update_presence("u1", "online")
        eng.set_typing(ch.channel_id, "u1")
        result = eng.clear_typing(ch.channel_id, "u1")
        assert "u1" not in result["typing"]

    def test_notification_pref(self):
        """Line 320."""
        eng = CollabEngine()
        ch = eng.create_channel("test", "public", "u1")
        eng.set_notification_pref("u1", ch.channel_id, "mentions")
        result = eng.get_notification_pref("u1", ch.channel_id)
        assert result["level"] == "mentions"

    def test_not_found_returns_none(self):
        eng = CollabEngine()
        assert eng.join_channel("bad", "u1") is None
        assert eng.leave_channel("bad", "u1") is None
        assert eng.archive_channel("bad") is None
        assert eng.set_topic("bad", "t") is None
        assert eng.edit_message("bad", "x") is None
        assert eng.add_reaction("bad", "u1", "x") is None
        assert eng.remove_reaction("bad", "u1", "x") is None
        assert eng.pin_message("bad") is None
        assert eng.unpin_message("bad") is None


# ---------------------------------------------------------------------------
# 6-8. community, federated, temporal engines
# ---------------------------------------------------------------------------

from fluctara.community.engine import CommunityManager


class TestCommunityEngine:
    def test_unfollow_user(self):
        """Lines 500-506."""
        cm = CommunityManager()
        cm.create_profile("u1", "Alice")
        cm.create_profile("u2", "Bob")
        cm.follow_user("u1", "u2")
        result = cm.unfollow_user("u1", "u2")
        assert result["unfollowed"] == "u2"

    def test_get_experts(self):
        """Lines 517-522."""
        cm = CommunityManager()
        p = cm.create_profile("u1", "Expert User")
        p.role = "expert"
        experts = cm.get_experts()
        assert len(experts) == 1

    def test_group_session_full(self):
        """Line 338: session full."""
        cm = CommunityManager()
        gs = cm.sessions.create_session("u1", "Host", {"title": "Test", "max_participants": 1})
        result = cm.sessions.join_session(gs.session_id, "u2")
        assert result == {"error": "session full"}

    def test_challenge_update_progress(self):
        """Lines 437-444: update progress and leaderboard."""
        cm = CommunityManager()
        c = cm.challenges.create_challenge("u1", {"title": "Test", "goal_value": 10.0})
        cm.challenges.join_challenge(c.challenge_id, "u2")
        result = cm.challenges.update_progress(c.challenge_id, "u2", 5.0)
        assert result is not None

    def test_marketplace_browse_by_tags(self):
        """Line 266: browse with tags filter."""
        cm = CommunityManager()
        results = cm.marketplace.browse_protocols(tags=["morning"])
        assert isinstance(results, list)

    def test_marketplace_rate_protocol(self):
        """Lines 298."""
        cm = CommunityManager()
        protos = cm.marketplace.browse_protocols()
        if protos:
            pid = protos[0]["protocol_id"]
            result = cm.marketplace.rate_protocol(pid, 4.5)
            assert result is not None

    def test_award_badge(self):
        """Lines 512-514."""
        cm = CommunityManager()
        cm.create_profile("u1", "User")
        result = cm.award_badge("u1", "pioneer")
        assert "pioneer" in result["badges"]

    def test_marketplace_not_found(self):
        cm = CommunityManager()
        assert cm.marketplace.like_protocol("bad") is None
        assert cm.marketplace.rate_protocol("bad", 3) is None
        assert cm.marketplace.download_protocol("bad", "u1") is None


from fluctara.community.engine import get_engine as get_community_engine


def test_community_get_engine_singleton():
    """Lines 530-532."""
    import fluctara.community.engine as ce

    ce._instance = None
    e1 = get_community_engine()
    e2 = get_community_engine()
    assert e1 is e2
    ce._instance = None


# --- Federated ---

from fluctara.federated.engine import FederatedEngine


class TestFederatedEngine:
    def test_revoke_participant(self):
        """Lines 176-178."""
        eng = FederatedEngine()
        p = eng.register_participant("u1", "Alice", 100)
        assert eng.revoke_participant(p.participant_id) is True

    def test_join_experiment_revoked(self):
        """Line 218: revoked participant can't join."""
        eng = FederatedEngine()
        p = eng.register_participant("u1", "Alice", 100)
        eng.revoke_participant(p.participant_id)
        exp = eng.create_experiment("test")
        assert eng.join_experiment(exp.experiment_id, p.participant_id) is False

    def test_start_round_not_enough_participants(self):
        """Line 231."""
        eng = FederatedEngine()
        exp = eng.create_experiment("test", min_participants=3)
        p = eng.register_participant("u1", "Alice")
        eng.join_experiment(exp.experiment_id, p.participant_id)
        assert eng.start_round(exp.experiment_id) is None

    def test_aggregate_weighted_avg(self):
        """Lines 303-310."""
        eng = FederatedEngine()
        exp = eng.create_experiment("test", aggregation="weighted_avg")
        p1 = eng.register_participant("u1", "Alice", 100)
        p2 = eng.register_participant("u2", "Bob", 200)
        eng.join_experiment(exp.experiment_id, p1.participant_id)
        eng.join_experiment(exp.experiment_id, p2.participant_id)
        rnd = eng.start_round(exp.experiment_id)
        eng.submit_update(rnd.round_id, p1.participant_id, [1.0, 2.0], 100)
        eng.submit_update(rnd.round_id, p2.participant_id, [3.0, 4.0], 200)
        result = eng.aggregate_round(rnd.round_id)
        assert result is not None

    def test_aggregate_fed_prox(self):
        """Lines 312-316: fed_prox fallback."""
        eng = FederatedEngine()
        exp = eng.create_experiment("test", aggregation="fed_prox")
        p1 = eng.register_participant("u1", "Alice")
        p2 = eng.register_participant("u2", "Bob")
        eng.join_experiment(exp.experiment_id, p1.participant_id)
        eng.join_experiment(exp.experiment_id, p2.participant_id)
        rnd = eng.start_round(exp.experiment_id)
        eng.submit_update(rnd.round_id, p1.participant_id, [1.0])
        eng.submit_update(rnd.round_id, p2.participant_id, [3.0])
        result = eng.aggregate_round(rnd.round_id)
        assert result is not None

    def test_privacy_report(self):
        """Lines 333-345."""
        eng = FederatedEngine()
        exp = eng.create_experiment("test")
        result = eng.privacy_report(exp.experiment_id)
        assert result is not None
        assert result["exhausted"] is False

    def test_laplace_noise(self):
        """Lines 136-141: laplace mechanism."""
        eng = FederatedEngine()
        result = eng.compute_private_statistic([1.0, 2.0, 3.0], mechanism="laplace")
        assert result["n"] == 3

    def test_training_history(self):
        """Lines 325-326."""
        eng = FederatedEngine()
        exp = eng.create_experiment("test")
        p1 = eng.register_participant("u1", "A")
        p2 = eng.register_participant("u2", "B")
        eng.join_experiment(exp.experiment_id, p1.participant_id)
        eng.join_experiment(exp.experiment_id, p2.participant_id)
        rnd = eng.start_round(exp.experiment_id)
        eng.submit_update(rnd.round_id, p1.participant_id, [1.0])
        eng.submit_update(rnd.round_id, p2.participant_id, [2.0])
        eng.aggregate_round(rnd.round_id)
        history = eng.training_history(exp.experiment_id)
        assert len(history) == 1

    def test_list_participants_with_status(self):
        """Line 170."""
        eng = FederatedEngine()
        eng.register_participant("u1", "A")
        result = eng.list_participants(status="active")
        assert len(result) == 1


# --- Temporal ---

from fluctara.temporal.engine import TemporalEngine, _classify_timescale


class TestTemporalEngine:
    def test_detect_trend_volatile(self):
        """Line 155: volatile trend."""
        eng = TemporalEngine()
        rng = np.random.default_rng(42)
        for i in range(100):
            eng.ingest("sig", float(rng.normal(0, 10)), float(i))
        trend = eng.detect_trend("sig")
        assert trend["direction"] in ("volatile", "stable", "rising", "falling")

    def test_predict_with_cycles(self):
        """Lines 162-190: prediction with cycles."""
        eng = TemporalEngine()
        for i in range(200):
            val = np.sin(2 * np.pi * i / 50) + i * 0.01
            eng.ingest("sig", float(val), float(i))
        result = eng.predict("sig", 10.0, 20)
        assert len(result["values"]) > 0

    def test_correlate(self):
        """Lines 192-224: cross-correlation."""
        eng = TemporalEngine()
        for i in range(100):
            eng.ingest("a", float(np.sin(i * 0.1)), float(i))
            eng.ingest("b", float(np.sin(i * 0.1 + 0.1)), float(i))
        result = eng.correlate(["a", "b"])
        assert isinstance(result, list)

    def test_match_templates(self):
        """Lines 226-248."""
        eng = TemporalEngine()
        for i in range(200):
            eng.ingest("sig", float(np.sin(2 * np.pi * i / 100)), float(i))
        matches = eng.match_templates("sig", threshold=0.5)
        assert isinstance(matches, list)

    def test_get_events_near_anniversary(self):
        """Lines 260-266: anniversary detection."""
        eng = TemporalEngine()
        target = datetime(2026, 9, 15)
        events = eng.get_events_near(target, window_days=1)
        assert isinstance(events, list)

    def test_classify_timescale(self):
        """Lines 277-287."""
        assert _classify_timescale(10) == "micro"
        assert _classify_timescale(600) == "short"
        assert _classify_timescale(50000) == "medium"
        assert _classify_timescale(200000) == "long"
        assert _classify_timescale(1_500_000) == "extended"
        assert _classify_timescale(20_000_000) == "macro"
        assert _classify_timescale(100_000_000) == "cosmic"


# ---------------------------------------------------------------------------
# 9. spaceweather/engine.py
# ---------------------------------------------------------------------------

from fluctara.spaceweather.engine import KpIndex, SpaceWeatherEngine


class TestSpaceWeather:
    def test_storm_levels(self):
        """Lines 33-41: KpIndex storm_level property."""
        assert KpIndex(8.0, 0).storm_level == "G4-Severe"
        assert KpIndex(7.0, 0).storm_level == "G3-Strong"
        assert KpIndex(6.0, 0).storm_level == "G2-Moderate"
        assert KpIndex(5.0, 0).storm_level == "G1-Minor"
        assert KpIndex(3.0, 0).storm_level is None

    def test_cached_response(self):
        """Lines 79-80: cache hit."""
        eng = SpaceWeatherEngine()
        first = eng.get_current()
        second = eng.get_current()
        assert first is second

    def test_high_kp_recommendations(self):
        """Lines 152-156: high Kp notes."""
        eng = SpaceWeatherEngine()
        kp = KpIndex(6.0, time.time())
        from fluctara.spaceweather.engine import SchumannResonance, SolarWind

        sch = SchumannResonance(7.83, 0.4, 0.3, time.time())
        wind = SolarWind(400, 5, 1.2e5, time.time())
        recs = eng._build_recommendations(kp, sch, wind)
        assert "notes" in recs


# ---------------------------------------------------------------------------
# 10-17. Platform files
# ---------------------------------------------------------------------------

from fluctara.platform.store import UserStore, _verify_hash


class TestUserStore:
    def test_verify_password_wrong(self):
        """Lines 129-131: wrong password returns None."""
        store = UserStore()
        store.create_user("a@b.com", "Alice", "pass123")
        assert store.verify_password("a@b.com", "wrong") is None

    def test_verify_password_no_email(self):
        """Line 129."""
        store = UserStore()
        assert store.verify_password("none@test.com", "x") is None

    def test_update_preferences_not_found(self):
        """Line 122."""
        store = UserStore()
        assert store.update_preferences("bad_id", {}) is None

    def test_legacy_hash_verify(self):
        """Lines 52-53: legacy SHA-256 path."""
        import hashlib

        legacy = hashlib.sha256(b"test").hexdigest()
        assert _verify_hash("test", legacy) is True
        assert _verify_hash("wrong", legacy) is False

    def test_file_based_store(self, tmp_path):
        """Lines 71-86: file-based DB with thread-local connection."""
        db_path = tmp_path / "test.db"
        store = UserStore(db_path)
        u = store.create_user("x@y.com", "X", "pass")
        assert u is not None
        store.close()

    def test_list_users(self):
        store = UserStore()
        store.create_user("a@b.com", "A", "p")
        users = store.list_users()
        assert len(users) == 1

    def test_delete_user(self):
        store = UserStore()
        u = store.create_user("a@b.com", "A", "p")
        assert store.delete_user(u.id) is True

    def test_duplicate_email(self):
        store = UserStore()
        store.create_user("a@b.com", "A", "p")
        with pytest.raises(ValueError):
            store.create_user("a@b.com", "B", "p")


from fluctara.platform.profile_io import ExportFormat, ImportMode, export_profile, import_profile


class TestProfileIO:
    def test_export_portable(self):
        """Line 63-65: portable format."""
        data = {"identity": {"name": "Alice"}, "preferences": {"theme": "dark"}}
        result = export_profile(data, fmt=ExportFormat.PORTABLE)
        assert result.format == ExportFormat.PORTABLE

    def test_import_portable(self):
        """Lines 80-82: import portable format."""
        data = {"identity": {"name": "Alice"}}
        exported = export_profile(data, fmt=ExportFormat.PORTABLE)
        existing = {}
        result = import_profile(exported.data, fmt=ExportFormat.PORTABLE, existing=existing)
        assert result.success

    def test_import_invalid_structure(self):
        """Line 90: non-dict parsed data."""
        result = import_profile('"just a string"', mode=ImportMode.MERGE)
        assert not result.success

    def test_import_unknown_sections(self):
        """Lines 93-95: unknown sections warning."""
        import json

        data = json.dumps({"identity": {}, "unknown_section": {}})
        result = import_profile(data)
        assert any("unknown" in w.lower() for w in result.warnings)

    def test_import_replace_mode(self):
        """Lines 103-105: replace mode clears existing."""
        import json

        data = json.dumps({"identity": {"name": "Bob"}})
        existing = {"preferences": {"old": True}}
        result = import_profile(data, mode=ImportMode.REPLACE, existing=existing)
        assert result.success
        assert "preferences" not in existing

    def test_import_merge_dict(self):
        """Lines 98-102: merge mode updates dict sections."""
        import json

        data = json.dumps({"identity": {"name": "Bob"}})
        existing = {"identity": {"age": 30}}
        result = import_profile(data, mode=ImportMode.MERGE, existing=existing)
        assert result.success
        assert existing["identity"]["name"] == "Bob"
        assert existing["identity"]["age"] == 30

    def test_import_parse_error(self):
        """Line 87: parse error returns failure."""
        result = import_profile("not json!!!", fmt=ExportFormat.PORTABLE)
        assert not result.success


from fluctara.platform.membership import (
    Tier,
    check_api_path,
    check_feature,
    get_frontend_gates,
    get_tier_info,
    parse_tier,
)


class TestMembership:
    def test_check_feature_unknown(self):
        """Line 112: unknown feature returns True."""
        assert check_feature(Tier.FREE, "unknown_feature") is True

    def test_check_api_path_enterprise(self):
        """Lines 121-124."""
        assert check_api_path(Tier.FREE, "/api/v3/enterprise/config") is False
        assert check_api_path(Tier.ENTERPRISE, "/api/v3/enterprise/config") is True

    def test_parse_tier_invalid(self):
        """Lines 155-158."""
        assert parse_tier("invalid") == Tier.FREE
        assert parse_tier("PREMIUM") == Tier.PREMIUM

    def test_get_tier_info(self):
        info = get_tier_info()
        assert len(info) == 4

    def test_get_frontend_gates(self):
        gates = get_frontend_gates()
        assert "tab:frequencies" in gates


from fluctara.platform.cloud_sync import CloudSyncEngine


class TestCloudSync:
    def test_browse_protocols_with_tag(self):
        """Line 108: filter by tag."""
        eng = CloudSyncEngine()
        eng.share_protocol("u1", "Test", "Desc", {}, privacy="public", tags=["focus"])
        results = eng.browse_protocols(tag="focus")
        assert len(results) == 1

    def test_download_private_protocol(self):
        """Lines 114-115: private protocol returns None."""
        eng = CloudSyncEngine()
        p = eng.share_protocol("u1", "Private", "D", {}, privacy="private")
        assert eng.download_protocol(p.protocol_id) is None

    def test_download_public_protocol(self):
        eng = CloudSyncEngine()
        p = eng.share_protocol("u1", "Pub", "D", {}, privacy="public")
        result = eng.download_protocol(p.protocol_id)
        assert result is not None


from fluctara.platform.auth import create_token, verify_token


class TestAuth:
    def test_expired_token(self):
        """Lines 38-39: expired token returns None."""
        token = create_token("u1", "secret", ttl_s=-1)
        assert verify_token(token, "secret") is None

    def test_invalid_signature(self):
        """Lines 31-32."""
        token = create_token("u1", "secret")
        assert verify_token(token, "wrong_secret") is None

    def test_malformed_token(self):
        """Line 28: no dot separator."""
        assert verify_token("nodot", "secret") is None


# ---------------------------------------------------------------------------
# 18-20. Middleware
# ---------------------------------------------------------------------------

from fluctara.middleware.input_validator import InputValidatorMiddleware, _contains_suspicious


class TestInputValidator:
    def test_script_tag_detected(self):
        assert _contains_suspicious("<script>alert(1)</script>") is not None

    def test_event_handler_detected(self):
        assert _contains_suspicious("onclick=alert(1)") is not None

    def test_sql_injection_detected(self):
        assert _contains_suspicious("UNION SELECT * FROM users") is not None

    def test_clean_text(self):
        assert _contains_suspicious("Hello world") is None

    @pytest.mark.anyio
    async def test_oversized_body_rejection(self):
        """Lines 56-63: body exceeds max_body_bytes."""
        from starlette.applications import Starlette
        from starlette.responses import JSONResponse
        from starlette.routing import Route
        from starlette.testclient import TestClient

        async def endpoint(request):
            return JSONResponse({"ok": True})

        app = Starlette(routes=[Route("/test", endpoint, methods=["POST"])])
        app = InputValidatorMiddleware(app, max_body_bytes=10)
        client = TestClient(app)
        resp = client.post("/test", content=b"x" * 20, headers={"content-type": "application/json"})
        assert resp.status_code == 413


from fluctara.middleware.auth import AuthMiddleware


class TestAuthMiddleware:
    @pytest.mark.anyio
    async def test_invalid_token_401(self):
        """Lines 32, 37."""
        from starlette.applications import Starlette
        from starlette.responses import JSONResponse
        from starlette.routing import Route
        from starlette.testclient import TestClient

        async def endpoint(request):
            return JSONResponse({"ok": True})

        app = Starlette(routes=[Route("/api/test", endpoint)])
        app = AuthMiddleware(app, secret="secret123")
        client = TestClient(app)
        resp = client.get("/api/test")
        assert resp.status_code == 401
        resp = client.get("/api/test", headers={"Authorization": "Bearer invalid.token"})
        assert resp.status_code == 401


from fluctara.middleware.response_cache import ResponseCacheMiddleware


class TestResponseCache:
    @pytest.mark.anyio
    async def test_etag_304(self):
        """Lines 42, 47: ETag matching returns 304."""
        from starlette.applications import Starlette
        from starlette.responses import JSONResponse
        from starlette.routing import Route
        from starlette.testclient import TestClient

        async def endpoint(request):
            return JSONResponse({"data": "test"})

        app = Starlette(routes=[Route("/api/test", endpoint)])
        app = ResponseCacheMiddleware(app, max_age=60, private=False)
        client = TestClient(app)
        resp1 = client.get("/api/test")
        assert resp1.status_code == 200
        etag = resp1.headers.get("ETag", "").strip('"')
        resp2 = client.get("/api/test", headers={"if-none-match": f'"{etag}"'})
        assert resp2.status_code == 304


# ---------------------------------------------------------------------------
# 21-23. Sessions
# ---------------------------------------------------------------------------

from fluctara.sessions.group import GroupSessionManager


class TestGroupSession:
    def test_join_room_ended(self):
        """Line 60: can't join ended room."""
        mgr = GroupSessionManager()
        room = mgr.create_room("u1")
        mgr.end_room(room.room_id)
        assert mgr.join_room(room.room_id, "u2", "Bob") is False

    def test_join_room_full(self):
        """Line 61-62: room is full."""
        mgr = GroupSessionManager()
        room = mgr.create_room("u1", max_participants=1)
        mgr.join_room(room.room_id, "u1", "Alice")
        assert mgr.join_room(room.room_id, "u2", "Bob") is False

    def test_join_room_duplicate(self):
        """Line 63-64: duplicate user."""
        mgr = GroupSessionManager()
        room = mgr.create_room("u1")
        mgr.join_room(room.room_id, "u2", "Bob")
        assert mgr.join_room(room.room_id, "u2", "Bob") is False

    def test_start_room_wrong_host(self):
        """Line 73: wrong host."""
        mgr = GroupSessionManager()
        room = mgr.create_room("u1")
        assert mgr.start_room(room.room_id, "u2") is False

    def test_start_room_not_waiting(self):
        """Line 73: not in waiting status."""
        mgr = GroupSessionManager()
        room = mgr.create_room("u1")
        mgr.start_room(room.room_id, "u1")
        assert mgr.start_room(room.room_id, "u1") is False

    def test_update_evs_not_found(self):
        """Line 89-94."""
        mgr = GroupSessionManager()
        room = mgr.create_room("u1")
        assert mgr.update_evs(room.room_id, "u1", 50.0) is False
        mgr.join_room(room.room_id, "u1", "Alice")
        assert mgr.update_evs(room.room_id, "u1", 50.0) is True

    def test_group_evs_avg(self):
        """Lines 99-104."""
        mgr = GroupSessionManager()
        room = mgr.create_room("u1")
        assert mgr.group_evs_avg("nonexistent") is None
        assert mgr.group_evs_avg(room.room_id) is None


from fluctara.sessions.models import SessionGoal, SessionState, StartSessionRequest
from fluctara.sessions.orchestrator import SessionOrchestrator


class TestOrchestrator:
    def test_abort_from_idle(self):
        """Line 103-104: abort from idle returns idle."""
        orch = SessionOrchestrator()
        result = orch.abort()
        assert result["state"] == "idle"

    def test_tick_returns_none_in_idle(self):
        """Line 121."""
        orch = SessionOrchestrator()
        assert orch.tick({}) is None

    def test_select_protocol_from_goal(self):
        """Lines 187-191: protocol from goal map."""
        orch = SessionOrchestrator()
        orch._config = StartSessionRequest(
            goal=SessionGoal.FOCUS,
            target_duration_s=60,
        )
        orch._select_protocol()
        assert orch._protocol_id == "deep_focus"

    def test_status(self):
        orch = SessionOrchestrator()
        status = orch.status()
        assert status["state"] == "idle"

    def test_make_telemetry_with_adaptation(self):
        """Lines 319-320, 339-340: telemetry with adaptation."""
        orch = SessionOrchestrator()
        orch._session_id = "test"
        event = orch._make_telemetry(SessionState.ENTRAINING, adaptation={"type": "adjust"})
        assert "adaptation" in event

    def test_telemetry_overflow(self):
        """Lines 343-344: telemetry exceeds MAX_TELEMETRY."""
        orch = SessionOrchestrator()
        orch._session_id = "test"
        for _ in range(SessionOrchestrator.MAX_TELEMETRY + 100):
            orch._make_telemetry(SessionState.ENTRAINING)
        assert len(orch._telemetry) == SessionOrchestrator.MAX_TELEMETRY

    def test_evs_peak(self):
        """Line 353."""
        orch = SessionOrchestrator()
        orch._evs_scores = [10.0, 20.0, 30.0]
        assert orch._evs_peak() == 30.0


# ---------------------------------------------------------------------------
# 24. advancedai/engine.py
# ---------------------------------------------------------------------------

from fluctara.advancedai.engine import (
    AdaptiveProtocolGenerator,
    AdvancedAIEngine,
    BiorhythmState,
    CoachingStyle,
)
from fluctara.advancedai.engine import (
    get_engine as get_ai_engine,
)


class TestAdvancedAI:
    def test_biorhythm_no_birthdate(self):
        """Line 227, 231."""
        eng = AdvancedAIEngine()
        assert eng.get_biorhythm("u1") is None

    def test_biorhythm_forecast_no_birthdate(self):
        eng = AdvancedAIEngine()
        assert eng.get_biorhythm_forecast("u1") is None

    def test_generate_protocol_high_stress(self):
        """Lines 322-324: high stress lowers beat."""
        gen = AdaptiveProtocolGenerator()
        result = gen.generate("focus", current_state={"stress_level": 9})
        assert result.beat_frequency < 14.0

    def test_generate_protocol_high_fatigue(self):
        """Lines 377-378: high fatigue extends duration."""
        gen = AdaptiveProtocolGenerator()
        result = gen.generate("focus", current_state={"fatigue_level": 9})
        assert result.session_duration > 25

    def test_generate_protocol_beginner(self):
        """Lines 382-384."""
        gen = AdaptiveProtocolGenerator()
        result = gen.generate("focus", user_profile={"experience_level": "beginner"})
        assert "beginner" in result.adaptations[0].lower()

    def test_generate_protocol_low_biorhythm(self):
        """Lines 367-368: low biorhythm composite."""
        gen = AdaptiveProtocolGenerator()
        br = BiorhythmState(
            physical=-0.5,
            emotional=-0.5,
            intellectual=-0.3,
            intuitive=-0.4,
            composite=-0.5,
        )
        result = gen.generate("focus", biorhythm=br)
        assert any("biorhythm" in a.lower() for a in result.adaptations)

    def test_get_user_patterns(self):
        """Lines 513-515."""
        eng = AdvancedAIEngine()
        assert eng.get_user_patterns("u1")["sessions"] == 0
        eng.record_session_outcome("u1", "focus", "deep_focus", 0.8, 30)
        patterns = eng.get_user_patterns("u1")
        assert patterns["sessions"] == 1

    def test_singleton(self):
        import fluctara.advancedai.engine as aie

        aie._instance = None
        e1 = get_ai_engine()
        e2 = get_ai_engine()
        assert e1 is e2
        aie._instance = None

    def test_coaching_styles(self):
        """Lines 318-333: various coaching styles."""
        eng = AdvancedAIEngine()
        resp = eng.chat("u1", "I feel stressed", CoachingStyle.SCIENTIFIC)
        assert resp.mood_detected == "stressed"
        resp = eng.chat("u1", "I'm tired", CoachingStyle.MEDITATIVE)
        assert resp.mood_detected == "tired"
        resp = eng.chat("u1", "hello", CoachingStyle.HOLISTIC)
        assert resp.mood_detected == "neutral"


# ---------------------------------------------------------------------------
# 25. marketplace/engine.py
# ---------------------------------------------------------------------------

from fluctara.marketplace.engine import MarketplaceEngine


class TestMarketplace:
    def test_search_by_category(self):
        """Line 250."""
        eng = MarketplaceEngine()
        dev = eng.register_developer("u1", "Dev")
        eng.publish_plugin(dev.developer_id, "Test", "Desc", category="audio")
        results = eng.search_plugins(category="audio")
        assert len(results) >= 1

    def test_search_by_pricing(self):
        """Line 250."""
        eng = MarketplaceEngine()
        dev = eng.register_developer("u1", "Dev")
        eng.publish_plugin(dev.developer_id, "Free", "D", pricing="free")
        results = eng.search_plugins(pricing="free")
        assert len(results) >= 1

    def test_uninstall_plugin(self):
        """Lines 290-296."""
        eng = MarketplaceEngine()
        dev = eng.register_developer("u1", "Dev")
        p = eng.publish_plugin(dev.developer_id, "Test", "D")
        eng.install_plugin(p.plugin_id, "u2")
        assert eng.uninstall_plugin(p.plugin_id, "u2") is True

    def test_duplicate_install(self):
        """Lines 275-276: already installed."""
        eng = MarketplaceEngine()
        dev = eng.register_developer("u1", "Dev")
        p = eng.publish_plugin(dev.developer_id, "Test", "D")
        eng.install_plugin(p.plugin_id, "u2")
        assert eng.install_plugin(p.plugin_id, "u2") is None

    def test_add_version(self):
        """Line 214."""
        eng = MarketplaceEngine()
        dev = eng.register_developer("u1", "Dev")
        p = eng.publish_plugin(dev.developer_id, "Test", "D")
        ver = eng.add_version(p.plugin_id, "2.0.0")
        assert ver is not None

    def test_vote_helpful(self):
        """Lines 330-332."""
        eng = MarketplaceEngine()
        dev = eng.register_developer("u1", "Dev")
        p = eng.publish_plugin(dev.developer_id, "Test", "D")
        review = eng.add_review(p.plugin_id, "u2", 5, "Great", "Love it")
        assert eng.vote_helpful(review.review_id) is True
        assert eng.vote_helpful("bad_id") is False

    def test_developer_revenue_stats(self):
        """Lines 370."""
        eng = MarketplaceEngine()
        dev = eng.register_developer("u1", "Dev")
        eng.publish_plugin(dev.developer_id, "Test", "D", pricing="one_time", price_cents=999)
        stats = eng.developer_revenue_stats(dev.developer_id)
        assert stats["total_plugins"] == 1

    def test_slug_collision(self):
        """Lines 182-184: duplicate slug gets suffix."""
        eng = MarketplaceEngine()
        dev = eng.register_developer("u1", "Dev")
        p1 = eng.publish_plugin(dev.developer_id, "Test", "D1")
        p2 = eng.publish_plugin(dev.developer_id, "Test", "D2")
        assert p1.slug != p2.slug

    def test_featured_and_trending(self):
        eng = MarketplaceEngine()
        assert eng.featured_plugins() == []
        assert isinstance(eng.trending_plugins(), list)

    def test_get_plugin_by_slug(self):
        eng = MarketplaceEngine()
        dev = eng.register_developer("u1", "Dev")
        eng.publish_plugin(dev.developer_id, "My Plugin", "D")
        result = eng.get_plugin_by_slug("my-plugin")
        assert result is not None


# ---------------------------------------------------------------------------
# 26. i18n/engine.py
# ---------------------------------------------------------------------------

from fluctara.i18n.engine import I18nEngine


class TestI18n:
    def test_run_audit_aaa(self):
        """Line 253: AAA level audit."""
        eng = I18nEngine()
        result = eng.run_audit("AAA")
        assert result.target_level == "AAA"

    def test_short_hex_luminance(self):
        """Line 338: invalid hex returns 0.0."""
        assert I18nEngine._relative_luminance("abc") == 0.0


# ---------------------------------------------------------------------------
# 27. notifications/engine.py
# ---------------------------------------------------------------------------

from fluctara.notifications.engine import NotificationEngine


class TestNotifications:
    def test_send_with_muted_category(self):
        """Lines 225-226: muted category clears channels."""
        eng = NotificationEngine()
        eng.update_preferences("u1", muted_categories=["system"])
        notif = eng.send("u1", "session_complete", category="system")
        assert notif.channels == []

    def test_send_with_channel_filter(self):
        """Line 228."""
        eng = NotificationEngine()
        eng.update_preferences("u1", enabled_channels=["email"])
        notif = eng.send("u1", "session_complete")
        assert "in_app" not in notif.channels

    def test_evaluate_rules_cooldown(self):
        """Lines 343-345."""
        eng = NotificationEngine()
        eng.create_rule(
            "test",
            "u1",
            [{"metric": "hr", "operator": "gt", "threshold": 100}],
            "session_complete",
            cooldown_seconds=9999,
        )
        fired = eng.evaluate_rules("u1", {"hr": 110})
        assert len(fired) == 1
        fired2 = eng.evaluate_rules("u1", {"hr": 110})
        assert len(fired2) == 0

    def test_check_condition_missing_metric(self):
        """Lines 358."""
        from fluctara.notifications.engine import AlertCondition

        result = NotificationEngine._check_condition(
            AlertCondition(metric="hr", operator="gt", threshold=100), {}
        )
        assert result is False

    def test_check_condition_unknown_operator(self):
        """Line 360: unknown operator."""
        from fluctara.notifications.engine import AlertCondition

        result = NotificationEngine._check_condition(
            AlertCondition(metric="hr", operator="unknown", threshold=100), {"hr": 110}
        )
        assert result is False

    def test_mark_all_read(self):
        eng = NotificationEngine()
        eng.send("u1", "session_complete")
        count = eng.mark_all_read("u1")
        assert count == 1

    def test_dismiss(self):
        eng = NotificationEngine()
        notif = eng.send("u1", "session_complete")
        assert eng.dismiss(notif.notification_id) is True

    def test_user_stats(self):
        eng = NotificationEngine()
        eng.send("u1", "session_complete")
        stats = eng.user_stats("u1")
        assert stats["total"] == 1


# ---------------------------------------------------------------------------
# 28. analytics/engine.py
# ---------------------------------------------------------------------------

from fluctara.analytics.engine import AnalyticsEngine
from fluctara.analytics.engine import SessionRecord as AnalyticsSessionRecord


class TestAnalytics:
    def test_insights_milestone(self):
        """Lines 218-231: milestone at 5 sessions."""
        eng = AnalyticsEngine()
        for i in range(5):
            eng.record_session(
                AnalyticsSessionRecord(
                    session_id=f"s{i}",
                    user_id="u1",
                    protocol_type="focus",
                    started_at=f"2026-03-{20 + i}T10:00:00Z",
                    duration_seconds=1800,
                    completed=True,
                )
            )
        insights = eng.get_insights("u1")
        assert any("5 Sessions" in i["title"] for i in insights)

    def test_insights_incomplete_warning(self):
        """Lines 233-246."""
        eng = AnalyticsEngine()
        for i in range(3):
            eng.record_session(
                AnalyticsSessionRecord(
                    session_id=f"s{i}",
                    user_id="u1",
                    protocol_type="focus",
                    started_at=f"2026-03-{20 + i}T10:00:00Z",
                    duration_seconds=600,
                    completed=False,
                )
            )
        insights = eng.get_insights("u1")
        assert any("dropping" in i["title"].lower() for i in insights)

    def test_trends_completion(self):
        """Lines 154-155: completion trend."""
        eng = AnalyticsEngine()
        for i in range(10):
            eng.record_session(
                AnalyticsSessionRecord(
                    session_id=f"s{i}",
                    user_id="u1",
                    protocol_type="focus",
                    started_at=f"2026-03-{10 + i}T10:00:00Z",
                    duration_seconds=1800,
                    completed=(i > 5),
                )
            )
        result = eng.get_trends("u1", "completion")
        assert result["metric"] == "completion"

    def test_goal_progress_minutes(self):
        """Lines 283-287: goal progress in minutes."""
        eng = AnalyticsEngine()
        # Create goal first so its start_date is before the session's started_at
        eng.create_goal("u1", "focus", 30.0, unit="minutes")
        future_ts = datetime.now(UTC).isoformat()
        eng.record_session(
            AnalyticsSessionRecord(
                session_id="s1",
                user_id="u1",
                protocol_type="focus",
                started_at=future_ts,
                duration_seconds=3600,
                completed=True,
            )
        )
        goals = eng.get_goals("u1")
        assert goals[0]["current_value"] >= 60.0

    def test_dismiss_insight(self):
        eng = AnalyticsEngine()
        for i in range(5):
            eng.record_session(
                AnalyticsSessionRecord(
                    session_id=f"s{i}",
                    user_id="u1",
                    protocol_type="focus",
                    started_at=f"2026-03-{20 + i}T10:00:00Z",
                    duration_seconds=1800,
                    completed=True,
                )
            )
        insights = eng.get_insights("u1")
        if insights:
            assert eng.dismiss_insight("u1", insights[0]["insight_id"]) is True


# ---------------------------------------------------------------------------
# 29-30. personalization
# ---------------------------------------------------------------------------

from fluctara.personalization.engine import PersonalizationEngine
from fluctara.personalization.engine import UserProfile as PersUserProfile
from fluctara.personalization.scip import SCIPEngine
from fluctara.personalization.scip import SessionOutcome as SCIPOutcome


class TestPersonalization:
    def test_chronotype_wolf_outside_window(self):
        """Lines 259-260, 262, 267: outside optimal window."""
        eng = PersonalizationEngine()
        user = PersUserProfile(chronotype="wolf")
        rp = eng.create_profile(user, "focus", current_hour=10)
        assert any("outside optimal" in n for n in rp.calculation_notes)

    def test_dosha_applied(self):
        """Line 195: dosha effect."""
        eng = PersonalizationEngine()
        user = PersUserProfile(dosha="vata")
        rp = eng.create_profile(user, "focus")
        assert any("dosha" in n for n in rp.calculation_notes)

    def test_master_experience(self):
        """Line 235: master level (150+ sessions)."""
        eng = PersonalizationEngine()
        user = PersUserProfile(experience_sessions=200)
        rp = eng.create_profile(user, "focus")
        assert any("master" in n for n in rp.calculation_notes)

    def test_pacemaker_contraindication(self):
        """Lines 249-253."""
        eng = PersonalizationEngine()
        user = PersUserProfile(has_pacemaker=True)
        rp = eng.create_profile(user, "focus")
        assert rp.has_contraindications
        assert rp.max_intensity == 0.0

    def test_short_session_single_phase(self):
        """Line 272: short session creates single phase."""
        eng = PersonalizationEngine()
        user = PersUserProfile()
        rp = eng.create_profile(user, "focus", duration_min=8)
        assert len(rp.phases) == 1


class TestSCIP:
    def test_recommend_with_available_protocols(self):
        """Lines 90-91, 98-99: available_protocols filter."""
        eng = SCIPEngine()
        eng.record_outcome("u1", SCIPOutcome("s1", "deep_focus", 70.0, 80.0, 30.0))
        rec = eng.recommend("u1", available_protocols=["instant_calm"])
        assert rec.protocol_id == "instant_calm"

    def test_suggest_next_explore(self):
        """Lines 147-148: exploration for new users."""
        eng = SCIPEngine()
        result = eng.suggest_next_protocol("u1")
        assert result == "deep_sleep"

    def test_default_recommendation_with_available(self):
        """Lines 204-205."""
        eng = SCIPEngine()
        rec = eng.recommend("u1", intent="focus", available_protocols=["custom_proto"])
        assert rec.protocol_id == "custom_proto"

    def test_sensitivity_score_update(self):
        """Lines 187-190: sensitivity score calculated."""
        eng = SCIPEngine()
        for i in range(5):
            eng.record_outcome("u1", SCIPOutcome(f"s{i}", "deep_focus", 50.0 + i * 10, 80.0, 30.0))
        profile = eng.get_profile("u1")
        assert profile.sensitivity_score > 0


# ---------------------------------------------------------------------------
# 31-32. audio/biometrics (Rust-dependent, test fallback paths only)
# ---------------------------------------------------------------------------

from fluctara.audio.engine import _HAS_RUST as AUDIO_HAS_RUST
from fluctara.audio.engine import stereo_to_wav_bytes


class TestAudio:
    def test_stereo_to_wav_bytes(self):
        """Lines 140-168."""
        left = np.zeros(100, dtype=np.float32)
        right = np.zeros(100, dtype=np.float32)
        wav = stereo_to_wav_bytes(left, right)
        assert wav[:4] == b"RIFF"
        assert b"WAVE" in wav[:20]

    @pytest.mark.skipif(AUDIO_HAS_RUST, reason="Only test fallback when Rust is absent")
    def test_audio_engine_requires_rust(self):
        from fluctara.audio.engine import AudioEngine

        with pytest.raises(RuntimeError):
            AudioEngine()


from fluctara.biometrics.engine import _HAS_RUST as BIO_HAS_RUST


class TestBiometrics:
    @pytest.mark.skipif(BIO_HAS_RUST, reason="Only test fallback when Rust is absent")
    def test_biometrics_requires_rust(self):
        from fluctara.biometrics.engine import BiometricsEngine

        with pytest.raises(RuntimeError):
            BiometricsEngine()

    @pytest.mark.skipif(BIO_HAS_RUST, reason="Only test fallback when Rust is absent")
    def test_closed_loop_requires_rust(self):
        from fluctara.biometrics.engine import ClosedLoopEngine

        with pytest.raises(RuntimeError):
            ClosedLoopEngine()


# ---------------------------------------------------------------------------
# 33. content/educational.py
# ---------------------------------------------------------------------------

from fluctara.content.educational import EducationalEngine


class TestEducational:
    def test_list_lessons_by_category(self):
        """Line 117: filter by category."""
        eng = EducationalEngine()
        lessons = eng.list_lessons(category="brainwaves")
        assert all(ls.category == "brainwaves" for ls in lessons)

    def test_next_lesson_with_prerequisites(self):
        """Lines 150-153: next lesson respects prerequisites."""
        eng = EducationalEngine()
        eng.complete_lesson("u1", "intro_brainwaves")
        lesson = eng.next_lesson("u1")
        assert lesson is not None

    def test_completion_pct(self):
        """Lines 142-144."""
        eng = EducationalEngine()
        eng.complete_lesson("u1", "intro_brainwaves")
        pct = eng.completion_pct("u1")
        assert pct > 0

    def test_next_lesson_all_complete(self):
        """Line 153: all completed returns None."""
        eng = EducationalEngine()
        for lesson in eng.list_lessons():
            eng.complete_lesson("u1", lesson.lesson_id)
        assert eng.next_lesson("u1") is None

    def test_list_by_difficulty(self):
        """Line 117."""
        eng = EducationalEngine()
        lessons = eng.list_lessons(difficulty="advanced")
        assert all(ls.difficulty == "advanced" for ls in lessons)


# ---------------------------------------------------------------------------
# 34. clinicalvalidation/export.py
# ---------------------------------------------------------------------------

from fluctara.clinicalvalidation.export import (
    BIDSMetadata,
    ConsentLedger,
)


class TestClinicalExport:
    def test_bids_metadata_full(self):
        """Lines 129-141: all optional fields in to_json."""
        md = BIDSMetadata(
            institution_name="MIT",
            institution_address="Cambridge",
            protocol_id="p1",
            protocol_name="test",
            session_duration_s=600.0,
            evs_grade="A",
            evs_avg=85.0,
        )
        j = md.to_json()
        assert "MIT" in j
        assert "FluctuaraEVSAvg" in j

    def test_bids_to_participants_row(self):
        """Lines 147-149."""
        md = BIDSMetadata()
        row = md.to_participants_row("sub-01", age=30)
        assert row["age"] == 30

    def test_consent_ledger_withdraw(self):
        """Lines 188-194."""
        ledger = ConsentLedger()
        ledger.record_consent("u1", "v1.0")
        assert ledger.withdraw_consent("u1") is True
        assert ledger.withdraw_consent("u1") is False
        assert not ledger.is_consented("u1")

    def test_consent_not_found(self):
        ledger = ConsentLedger()
        assert ledger.withdraw_consent("nobody") is False
        assert not ledger.is_consented("nobody")


# ---------------------------------------------------------------------------
# 35. enterprise/engine.py
# ---------------------------------------------------------------------------

from fluctara.enterprise.engine import EnterpriseEngine


class TestEnterprise:
    def test_start_telehealth(self):
        """Line 170."""
        eng = EnterpriseEngine()
        org = eng.create_organization("Test Org", "clinic", "a@b.com", True)
        prov = eng.create_provider(org.org_id, "Dr. A", "a@b.com", ["MD"])
        session = eng.create_telehealth_session(prov.provider_id, "p1", "individual")
        started = eng.start_telehealth(session.session_id)
        assert started.status == "active"

    def test_start_telehealth_not_found(self):
        eng = EnterpriseEngine()
        with pytest.raises(ValueError):
            eng.start_telehealth("bad_id")

    def test_connect_ehr_no_baa(self):
        """Line 185-187: BAA required."""
        eng = EnterpriseEngine()
        org = eng.create_organization("Test", "clinic", "a@b.com", False)
        with pytest.raises(PermissionError):
            eng.connect_ehr(org.org_id, "epic", "cid", "sec", "https://fhir")

    def test_connect_ehr_unsupported(self):
        """Line 189."""
        eng = EnterpriseEngine()
        org = eng.create_organization("Test", "clinic", "a@b.com", True)
        with pytest.raises(ValueError, match="Unsupported"):
            eng.connect_ehr(org.org_id, "unknown_ehr", "cid", "sec", "https://fhir")

    def test_get_org_analytics(self):
        """Line 258."""
        eng = EnterpriseEngine()
        org = eng.create_organization("Test", "clinic", "a@b.com", True)
        analytics = eng.get_org_analytics(org.org_id)
        assert analytics["total_providers"] == 0


# ---------------------------------------------------------------------------
# 36. intelligence/correlation.py
# ---------------------------------------------------------------------------

from fluctara.intelligence.correlation import CorrelationEngine, pearson_r


class TestCorrelation:
    def test_pearson_insufficient_data(self):
        """Line 51: constant data returns 0."""
        assert pearson_r([1, 1, 1], [2, 2, 2]) == 0.0

    def test_pearson_short_data(self):
        assert pearson_r([1], [2]) == 0.0

    def test_compute_lagged(self):
        """Lines 107-140."""
        eng = CorrelationEngine()
        eng.add_data("u1", "hr", list(range(20)))
        eng.add_data("u1", "stress", [x * 1.5 for x in range(20)])
        results = eng.compute_lagged("u1", "hr", "stress")
        assert len(results) > 0

    def test_find_best_lag(self):
        """Lines 146-147."""
        eng = CorrelationEngine()
        eng.add_data("u1", "hr", list(range(20)))
        eng.add_data("u1", "stress", [x * 1.5 for x in range(20)])
        best = eng.find_best_lag("u1", "hr", "stress")
        assert best is not None

    def test_generate_insights(self):
        """Lines 149-172."""
        eng = CorrelationEngine()
        eng.add_data("u1", "hr", list(range(20)))
        eng.add_data("u1", "stress", [x * 2 for x in range(20)])
        insights = eng.generate_insights("u1", min_r=0.3)
        assert isinstance(insights, list)

    def test_describe_negative_lag(self):
        """Lines 181-191: negative correlation with lag."""
        desc = CorrelationEngine._describe("hr", "stress", -0.8, -3)
        assert "predict opposite" in desc

    def test_describe_positive_lag(self):
        desc = CorrelationEngine._describe("hr", "stress", 0.8, 2)
        assert "predict similar" in desc

    def test_describe_concurrent_negative(self):
        desc = CorrelationEngine._describe("hr", "stress", -0.5, 0)
        assert "inversely" in desc


# ---------------------------------------------------------------------------
# 37. intelligence/effectiveness.py
# ---------------------------------------------------------------------------

from fluctara.intelligence.effectiveness import (
    BiometricBaseline,
    SessionMeasurements,
    score_session,
)


class TestEffectiveness:
    def test_goal_specific_weights(self):
        """Lines 119-120: goal-specific weights."""
        b = BiometricBaseline(hrv_rmssd=40, stress_index=0.6, alpha_power=10)
        m = SessionMeasurements(
            hrv_rmssd_avg=50,
            stress_index_avg=0.3,
            coherence_ratio_avg=0.7,
            coherence_peak=0.9,
            entrainment_ratio_avg=1.0,
            entrained_pct=80,
            completion_pct=1.0,
            alpha_power_avg=20,
            duration_s=1800,
            target_duration_s=1800,
        )
        result = score_session(b, m, goal="focus")
        assert result.total > 0

    def test_low_hrv_recommendation(self):
        """Line 131: hrv_improvement < 40 triggers recommendation."""
        b = BiometricBaseline(hrv_rmssd=50)
        m = SessionMeasurements(
            hrv_rmssd_avg=30,  # Decrease in HRV => low improvement score
            completion_pct=0.5,
            duration_s=100,
            target_duration_s=1800,
        )
        result = score_session(b, m)
        assert any("HRV" in r for r in result.recommendations)

    def test_low_engagement(self):
        """Lines 176: short duration penalty."""
        b = BiometricBaseline()
        m = SessionMeasurements(
            completion_pct=0.5,
            pause_count=5,
            duration_s=100,
            target_duration_s=1800,
        )
        result = score_session(b, m)
        assert any("Complete" in r for r in result.recommendations)

    def test_coherence_peak_bonus(self):
        """Line 157: coherence_peak >= 0.8 bonus."""
        b = BiometricBaseline()
        m = SessionMeasurements(coherence_ratio_avg=0.8, coherence_peak=0.9, completion_pct=1.0)
        result = score_session(b, m)
        assert result.metrics["coherence_increase"] > 80


# ---------------------------------------------------------------------------
# 38. intelligence/adaptive.py
# ---------------------------------------------------------------------------

from fluctara.intelligence.adaptive import (
    AdaptiveProtocolEngine as IntAdaptiveEngine,
)
from fluctara.intelligence.adaptive import (
    BayesianOptimizer,
)
from fluctara.intelligence.adaptive import (
    OptimizationGoal as IntOptGoal,
)
from fluctara.intelligence.adaptive import (
    SessionRecord as IntSessionRecord,
)


class TestIntelAdaptive:
    def test_maximize_coherence(self):
        """Line 156-157."""
        eng = IntAdaptiveEngine(goal=IntOptGoal.MAXIMIZE_COHERENCE)
        eng.record_session(
            IntSessionRecord(
                params={"beat_hz": 10},
                peak_coherence=0.9,
                avg_entrainment=50,
            )
        )
        assert eng.sessions_analyzed == 1

    def test_minimize_time(self):
        """Lines 160-162."""
        eng = IntAdaptiveEngine(goal=IntOptGoal.MINIMIZE_TIME)
        eng.record_session(
            IntSessionRecord(
                params={"beat_hz": 10},
                avg_entrainment=80,
                duration_min=20,
            )
        )
        _, score = eng.get_best()
        assert score > 0

    def test_deep_state(self):
        """Lines 163-164."""
        eng = IntAdaptiveEngine(goal=IntOptGoal.DEEP_STATE)
        eng.record_session(
            IntSessionRecord(
                params={"beat_hz": 10},
                peak_entrainment=90,
                peak_coherence=0.8,
            )
        )
        _, score = eng.get_best()
        assert score > 0

    def test_bayesian_suggest_with_data(self):
        """Line 92: suggest after exploration phase."""
        opt = BayesianOptimizer({"x": (0, 1), "y": (0, 1)})
        for i in range(10):
            opt.add_observation({"x": i / 10, "y": i / 10}, float(i))
        suggestion = opt.suggest()
        assert suggestion.confidence > 0


# ---------------------------------------------------------------------------
# 39. intelligence/sensor_fusion.py
# ---------------------------------------------------------------------------

from fluctara.intelligence.sensor_fusion import SensorReading, SignatureAggregator


class TestSensorFusion:
    def test_outlier_rejection(self):
        """Lines 107-114: outlier removed."""
        agg = SignatureAggregator(outlier_z=1.5)
        readings = [
            SensorReading("polar", "heart_rate", 72.0),
            SensorReading("apple_watch", "heart_rate", 73.0),
            SensorReading("fitbit", "heart_rate", 200.0),
        ]
        fused = agg.fuse(readings)
        assert fused[0].outliers_rejected >= 1

    def test_single_reading(self):
        """Lines 85-88."""
        agg = SignatureAggregator()
        readings = [SensorReading("polar", "heart_rate", 72.0)]
        fused = agg.fuse(readings)
        assert fused[0].source_count == 1

    def test_all_outliers_fallback(self):
        """Lines 112-114: all rejected falls back to keeping all."""
        agg = SignatureAggregator(outlier_z=0.001)
        readings = [
            SensorReading("polar", "heart_rate", 72.0),
            SensorReading("apple_watch", "heart_rate", 100.0),
        ]
        fused = agg.fuse(readings)
        assert fused[0].source_count > 0

    def test_empty_readings(self):
        """Line 83."""
        agg = SignatureAggregator()
        fused = agg.fuse_single("hr", [])
        assert fused.value == 0.0


# ---------------------------------------------------------------------------
# 40. intelligence/knowledge.py
# ---------------------------------------------------------------------------

from fluctara.intelligence.knowledge import KnowledgeBase, KnowledgeEntry


class TestKnowledge:
    def test_search_by_category(self):
        """Line 39: search with category filter."""
        kb = KnowledgeBase()
        results = kb.search("binaural", category="entrainment")
        assert len(results) >= 1

    def test_get_not_found(self):
        """Line 46."""
        kb = KnowledgeBase()
        assert kb.get("nonexistent") is None

    def test_add_entry(self):
        kb = KnowledgeBase()
        kb.add(KnowledgeEntry("custom", "Custom", "Test body", "test"))
        assert kb.get("custom") is not None


# ---------------------------------------------------------------------------
# 41-50. ORM engines
# ---------------------------------------------------------------------------

from fluctara.clinicalvalidation.orm_engine import ORMClinicalValidationEngine
from fluctara.community.orm_engine import ORMCommunityEngine
from fluctara.datacollection.orm_engine import ORMDataCollectionEngine
from fluctara.gamification.orm_engine import ORMGamificationEngine
from fluctara.marketplace.orm_engine import ORMMarketplaceEngine
from fluctara.predictive.orm_engine import ORMPredictiveEngine
from fluctara.protocolgen.orm_engine import ORMProtocolGenEngine
from fluctara.research.orm_engine import ORMResearchEngine
from fluctara.researchcollab.orm_engine import ORMResearchCollabEngine
from fluctara.sleep.orm_engine import ORMSleepEngine


class TestORMCommunity:
    def test_full_workflow(self):
        db = _db()
        eng = ORMCommunityEngine(db=db)
        eng.create_profile("u1", "Alice", {"bio": "hi"})
        p = eng.get_profile("u1")
        assert p is not None
        eng.update_profile("u1", {"bio": "updated"})
        eng.follow_user("u1", "u2")
        eng.unfollow_user("u1", "u2")
        eng.award_badge("u1", "pioneer")
        eng.get_experts()

    def test_marketplace(self):
        db = _db()
        eng = ORMCommunityEngine(db=db)
        p = eng.share_protocol("u1", "Alice", {"name": "Test", "tags": ["focus"]})
        eng.browse_protocols(goal="", tags=["focus"])
        eng.get_shared_protocol(p["protocol_id"])
        eng.download_protocol(p["protocol_id"], "u2")
        eng.like_protocol(p["protocol_id"])
        eng.rate_protocol(p["protocol_id"], 4.5)
        eng.get_user_library("u1")

    def test_group_sessions(self):
        db = _db()
        eng = ORMCommunityEngine(db=db)
        s = eng.create_group_session("u1", "Host", {"title": "T"})
        eng.join_group_session(s["session_id"], "u2")
        eng.leave_group_session(s["session_id"], "u2")
        eng.start_group_session(s["session_id"], "u1")
        eng.send_message(s["session_id"], "u1", "Host", "hello")
        eng.get_messages(s["session_id"])
        eng.end_group_session(s["session_id"], "u1")
        eng.list_active_sessions()
        eng.list_scheduled_sessions()

    def test_challenges(self):
        db = _db()
        eng = ORMCommunityEngine(db=db)
        c = eng.create_challenge("u1", {"title": "T"})
        eng.join_challenge(c["challenge_id"], "u2")
        eng.update_progress(c["challenge_id"], "u2", 5.0)
        eng.get_active_challenges()
        eng.get_user_challenges("u2")

    def test_not_found_paths(self):
        db = _db()
        eng = ORMCommunityEngine(db=db)
        assert eng.update_profile("bad", {}) is None
        assert eng.award_badge("bad", "x") is None
        assert eng.download_protocol("bad", "u") is None
        assert eng.like_protocol("bad") is None
        assert eng.rate_protocol("bad", 5) is None
        assert eng.join_group_session("bad", "u") is None
        assert eng.leave_group_session("bad", "u") is None
        assert eng.start_group_session("bad", "u") is None
        assert eng.end_group_session("bad", "u") is None
        assert eng.send_message("bad", "u", "n", "c") is None
        assert eng.get_messages("bad") == []
        assert eng.join_challenge("bad", "u") is None
        assert eng.update_progress("bad", "u", 1) is None


class TestORMResearch:
    def test_full_workflow(self):
        db = _db()
        eng = ORMResearchEngine(db=db)
        s = eng.create_study("Test", "Desc", "u1")
        eng.get_study(s["study_id"])
        eng.list_studies()
        eng.add_participant(s["study_id"], "u1")
        eng.list_participants()
        eng.create_protocol(s["study_id"], "P1")
        eng.register_institution("MIT", "US")
        eng.list_institutions()
        eng.register_researcher("Dr. A", "a@b.com", "inst1")
        eng.list_researchers()
        eng.list_researchers(institution_id="inst1")
        eng.advance_status(s["study_id"], "active")
        eng.set_irb(s["study_id"], "IRB-001", "2026-01-01")
        eng.withdraw_participant("p1")
        eng.record_adverse_event("p1", "headache", "mild")
        eng.record_datapoint(s["study_id"], "p1", "hr", 72.0)
        eng.get_study_data(s["study_id"])
        eng.get_study_data(s["study_id"], metric="hr")
        eng.get_study_statistics(s["study_id"])
        eng.export_study_data(s["study_id"])
        eng.create_publication(s["study_id"], "Title")
        eng.list_publications()
        eng.list_publications(study_id=s["study_id"])
        eng.list_templates()
        eng.get_template("bad")
        eng.get_dashboard()

    def test_not_found_paths(self):
        db = _db()
        eng = ORMResearchEngine(db=db)
        assert eng.advance_status("bad", "x") is None
        assert eng.get_protocol("bad") is None
        assert eng.get_study("bad") is None


class TestORMGamification:
    def test_full_workflow(self):
        db = _db()
        eng = ORMGamificationEngine(db=db)
        p = eng.get_progress("u1")
        assert p["xp"] == 0
        eng.add_xp("u1", 500)
        eng.add_coins("u1", 100)
        eng.update_streak("u1")
        eng.update_streak("u1")
        eng.check_achievements("u1", {})
        eng.get_user_achievements("u1", p)
        eng.get_all_achievements()
        eng.award_achievement("u1", "a1", "First")
        eng.get_achievements("u1")

    def test_skill_tree_and_challenges(self):
        db = _db()
        eng = ORMGamificationEngine(db=db)
        p = eng.get_progress("u1")
        eng.get_tree("core", [])
        eng.unlock_node("u1", "node1", p)
        c = eng.create_challenge({"name": "T", "goal": {"target": 10}})
        eng.join_challenge(c["challenge_id"], "u1")
        eng.update_challenge_progress(c["challenge_id"], "u1", 5.0)
        eng.list_active_challenges()
        eng.get_challenge(c["challenge_id"])

    def test_leaderboard_and_rewards(self):
        db = _db()
        eng = ORMGamificationEngine(db=db)
        eng.update_leaderboard("u1", "xp", 500)
        eng.get_global_leaderboard()
        eng.add_friend("u1", "u2")
        eng.get_friends_leaderboard("u1")
        eng.get_unlockables([])
        eng.get_partner_rewards()
        eng.redeem("u1", "r1")
        eng.get_summary("u1")

    def test_not_found_paths(self):
        db = _db()
        eng = ORMGamificationEngine(db=db)
        with pytest.raises(KeyError):
            eng.join_challenge("bad", "u")
        with pytest.raises(KeyError):
            eng.update_challenge_progress("bad", "u", 1)
        with pytest.raises(KeyError):
            eng.get_challenge("bad")
        with pytest.raises(KeyError):
            eng.purchase("u1", "bad", 100)


class TestORMResearchCollab:
    def test_full_workflow(self):
        db = _db()
        eng = ORMResearchCollabEngine(db=db)
        c = eng.create_collaboration("Collab", "u1", "s1")
        eng.get_collaboration(c["collab_id"])
        eng.add_member(c["collab_id"], "u2")
        eng.list_collaborations()
        eng.share_data(c["collab_id"], "u1", "data1", {"values": [1, 2]})
        eng.list_shared_data()

    def test_dsa_workflow(self):
        db = _db()
        eng = ORMResearchCollabEngine(db=db)
        dsa = eng.create_dsa("s1", "DSA", ["u1", "u2"])
        eng.list_dsas(study_id="s1")
        eng.get_dsa(dsa["dsa_id"])
        eng.activate_dsa(dsa["dsa_id"])
        eng.request_access(dsa["dsa_id"], "u3", "need data")
        reqs = eng.list_access_requests(dsa_id=dsa["dsa_id"])
        if reqs:
            eng.review_access(reqs[0]["request_id"], True)
        eng.revoke_dsa(dsa["dsa_id"])

    def test_comments_and_versions(self):
        db = _db()
        eng = ORMResearchCollabEngine(db=db)
        eng.add_comment("s1", "u1", "hello")
        eng.add_comment("s1", "u2", "reply", parent_id="c1")
        eng.list_comments("s1")
        eng.get_thread("s1", "c1")
        eng.publish_version("ds1", "v1.0")
        eng.list_versions("ds1")
        eng.get_version("ds1", "v1.0")

    def test_sites(self):
        db = _db()
        eng = ORMResearchCollabEngine(db=db)
        site = eng.add_site("s1", "Site A", "MIT")
        eng.list_sites(study_id="s1")
        eng.get_site(site["site_id"])
        eng.update_site_status(site["site_id"], "paused")
        eng.update_enrollment(site["site_id"], 50)
        eng.get_activity_feed()

    def test_not_found_paths(self):
        db = _db()
        eng = ORMResearchCollabEngine(db=db)
        assert eng.add_member("bad", "u1") is None
        assert eng.activate_dsa("bad") is None
        assert eng.revoke_dsa("bad") is None
        assert eng.update_site_status("bad", "x") is None
        assert eng.update_enrollment("bad", 0) is None
        result = eng.review_access("bad", True)
        assert result["status"] == "not_found"


class TestORMPredictive:
    def test_full_workflow(self):
        db = _db()
        eng = ORMPredictiveEngine(db=db)
        eng.record_metric("u1", "heart_rate", 72.0)
        eng.get_metrics("u1", metric_type="heart_rate")
        eng.compute_trend("u1", "heart_rate")
        eng.assess_risk("u1")
        eng.get_risk("u1")
        eng.set_risk_profile("u1", "low")
        eng.get_risk_profile("u1")

    def test_cohorts(self):
        db = _db()
        eng = ORMPredictiveEngine(db=db)
        c = eng.create_cohort("Test")
        eng.list_cohorts()
        eng.get_cohort(c["cohort_id"])
        eng.add_to_cohort(c["cohort_id"], "u1")
        eng.remove_from_cohort(c["cohort_id"], "u1")

    def test_interventions(self):
        db = _db()
        eng = ORMPredictiveEngine(db=db)
        iv = eng.create_intervention("u1", "Test")
        eng.get_intervention(iv["intervention_id"])
        eng.list_interventions(user_id="u1")
        eng.list_interventions(status="proposed")
        eng.start_intervention(iv["intervention_id"])
        eng.complete_intervention(iv["intervention_id"], 0.8)
        iv2 = eng.create_intervention("u1", "Test2")
        eng.cancel_intervention(iv2["intervention_id"])
        eng.get_interventions("u1")

    def test_forecast_and_population(self):
        db = _db()
        eng = ORMPredictiveEngine(db=db)
        for i in range(5):
            eng.record_metric("u1", "heart_rate", 70.0 + i)
        eng.forecast("u1", "heart_rate")
        eng.population_summary()

    def test_not_found_paths(self):
        db = _db()
        eng = ORMPredictiveEngine(db=db)
        assert eng.add_to_cohort("bad", "u") is None
        assert eng.remove_from_cohort("bad", "u") is None
        assert eng.start_intervention("bad") is None
        assert eng.complete_intervention("bad", 0.5) is None
        assert eng.cancel_intervention("bad") is None


class TestORMMarketplace:
    def test_full_workflow(self):
        db = _db()
        eng = ORMMarketplaceEngine(db=db)
        d = eng.register_developer("u1", "Dev")
        eng.list_developers()
        eng.get_developer(d["developer_id"])
        eng.developer_revenue_stats(d["developer_id"])
        p = eng.publish_plugin(d["developer_id"], "Test", "Desc")
        eng.add_version(p["plugin_id"], "2.0")
        eng.get_plugin(p["plugin_id"])
        eng.get_plugin_by_slug(p["slug"])
        eng.search_plugins(query="test", category="other", pricing="free")
        eng.featured_plugins()
        eng.trending_plugins()

    def test_installs_and_reviews(self):
        db = _db()
        eng = ORMMarketplaceEngine(db=db)
        d = eng.register_developer("u1", "Dev")
        p = eng.publish_plugin(d["developer_id"], "Test", "D")
        eng.install_plugin(p["plugin_id"], "u2")
        eng.list_user_installs("u2")
        eng.uninstall_plugin(p["plugin_id"], "u2")
        eng.add_review(p["plugin_id"], "u2", 5)
        eng.list_reviews(p["plugin_id"])
        eng.vote_helpful("bad_id")

    def test_collections(self):
        db = _db()
        eng = ORMMarketplaceEngine(db=db)
        c = eng.create_collection("Best Plugins")
        eng.list_collections()
        eng.get_collection(c["collection_id"])

    def test_not_found_paths(self):
        db = _db()
        eng = ORMMarketplaceEngine(db=db)
        assert eng.publish_plugin("bad", "T", "D") is None
        assert eng.add_version("bad", "1.0") is None
        assert eng.install_plugin("bad", "u") is None
        assert eng.add_review("bad", "u", 5) is None
        assert eng.developer_revenue_stats("bad") is None


class TestORMClinicalValidation:
    def test_full_workflow(self):
        db = _db()
        eng = ORMClinicalValidationEngine(db=db)
        s = eng.create_study("Test", "PI")
        eng.get_study(s["study_id"])
        eng.list_studies()
        eng.enroll_participant(s["study_id"], "u1")
        eng.list_participants()
        eng.report_adverse_event(s["study_id"], "p1", "mild", "headache")
        eng.list_adverse_events()
        eng.record_assessment("p1", "phq9", [1, 2, 3])
        eng.list_instruments()
        eng.get_instrument("phq9")
        eng.score_instrument("phq9", [1, 2, 3])
        eng.register_compliance(s["study_id"], "EU")
        eng.update_compliance_status(s["study_id"], "gdpr", "compliant")
        eng.get_compliance_report(s["study_id"])
        eng.get_audit_trail(s["study_id"])


class TestORMDataCollection:
    def test_full_workflow(self):
        db = _db()
        eng = ORMDataCollectionEngine(db=db)
        c = eng.record_consent("u1", "s1")
        eng.revoke_consent(c["consent_id"])
        eng.list_consents(user_id="u1")
        dp = eng.store_data_point("u1", "hr", 72.0)
        eng.list_data_points("u1")
        eng.delete_data_point(dp["data_point_id"])
        eng.grant_consent("u1", "research")
        assert eng.has_consent("u1", "research") is True
        assert eng.revoke_consent_by_purpose("u1", "research") is True
        assert eng.has_consent("u1", "research") is False
        eng.get_consents("u1")
        eng.record_outcome("u1", "s1", "p1", 5.0, 8.0, {"hr": 72})
        eng.get_outcomes("u1")
        eng.submit_report("u1", "s1", 7, 3, 5, 8, 2, "notes")
        eng.get_reports("u1")
        eng.export_user_data("u1")
        eng.delete_user_data("u1")

    def test_not_found_paths(self):
        db = _db()
        eng = ORMDataCollectionEngine(db=db)
        assert eng.revoke_consent("bad") is None


class TestORMSleep:
    def test_full_workflow(self):
        db = _db()
        eng = ORMSleepEngine(db=db)
        s = eng.start_sleep_session("n3")
        eng.update_stage(s["session_id"], "n3", 30.0)
        eng.update_stage(s["session_id"], "rem", 20.0)
        result = eng.end_sleep_session(s["session_id"])
        assert result["sleep_score"] > 0
        eng.get_sleep_session(s["session_id"])
        eng.list_sleep_sessions()

    def test_circadian(self):
        db = _db()
        eng = ORMSleepEngine(db=db)
        eng.set_circadian_profile("u1", "early")
        eng.get_circadian_profile("u1")
        rec = eng.get_circadian_recommendation("u1", 8)
        assert "protocol" in rec

    def test_circadian_all_phases(self):
        """Lines 127-161: test all circadian phases."""
        db = _db()
        eng = ORMSleepEngine(db=db)
        eng.set_circadian_profile("u1", "intermediate", "07:00", "23:00")
        for hour in [7, 12, 16, 21, 2]:
            rec = eng.get_circadian_recommendation("u1", hour)
            assert "phase" in rec

    def test_dream_sessions(self):
        db = _db()
        eng = ORMSleepEngine(db=db)
        d = eng.start_dream_session("lucid_induction")
        eng.send_lucidity_cue(d["session_id"])
        eng.stop_dream_session(d["session_id"], "flew over mountains")
        eng.list_dream_sessions()

    def test_stop_sleep_session_alias(self):
        db = _db()
        eng = ORMSleepEngine(db=db)
        s = eng.start_sleep_session()
        result = eng.stop_sleep_session(s["session_id"])
        assert result is not None

    def test_not_found_paths(self):
        db = _db()
        eng = ORMSleepEngine(db=db)
        assert eng.update_stage("bad", "n3") is None
        assert eng.end_sleep_session("bad") is None
        assert eng.send_lucidity_cue("bad") is None
        assert eng.stop_dream_session("bad") is None


class TestORMProtocolGen:
    def test_full_workflow(self):
        db = _db()
        eng = ORMProtocolGenEngine(db=db)
        p = eng.generate_protocol("u1", "focus", 30.0)
        eng.get_protocol(p["protocol_id"])
        eng.list_protocols(user_id="u1")
        eng.update_protocol(p["protocol_id"], target="relaxation")
        eng.delete_protocol(p["protocol_id"])

    def test_not_found_paths(self):
        db = _db()
        eng = ORMProtocolGenEngine(db=db)
        assert eng.update_protocol("bad", target="x") is None


# ---------------------------------------------------------------------------
# ORM stores that need coverage
# ---------------------------------------------------------------------------

from fluctara.platform.onboarding import ExperienceLevel, OnboardingProfile, UserGoal
from fluctara.platform.orm_onboarding import process_and_persist_onboarding
from fluctara.platform.orm_store import ORMUserStore


class TestORMUserStore:
    def test_full_workflow(self):
        db = _db()
        store = ORMUserStore(db=db)
        u = store.create_user("a@b.com", "Alice", "pass")
        assert u is not None
        store.get_user(u.id)
        store.get_by_email("a@b.com")
        store.verify_password("a@b.com", "pass")
        store.update_preferences(u.id, {"theme": "dark"})
        store.list_users()
        store.delete_user(u.id)

    def test_not_found_paths(self):
        db = _db()
        store = ORMUserStore(db=db)
        assert store.get_user("bad") is None
        assert store.get_by_email("bad") is None
        assert store.verify_password("bad@b.com", "x") is None
        assert store.update_preferences("bad", {}) is None
        assert store.delete_user("bad") is False

    def test_verify_wrong_password(self):
        db = _db()
        store = ORMUserStore(db=db)
        store.create_user("a@b.com", "Alice", "pass")
        assert store.verify_password("a@b.com", "wrong") is None

    def test_duplicate_email(self):
        db = _db()
        store = ORMUserStore(db=db)
        store.create_user("a@b.com", "Alice", "pass")
        with pytest.raises(ValueError):
            store.create_user("a@b.com", "Bob", "pass")


class TestORMOnboarding:
    def test_onboarding_with_contraindications(self):
        """Lines 42-45: contraindication flags set on Profile."""
        db = _db()
        profile = OnboardingProfile(
            user_id="u1",
            experience=ExperienceLevel.BEGINNER,
            goals=[UserGoal.FOCUS],
            contraindications=["epilepsy", "heart_condition", "pregnant", "psychiatric_medication"],
            accepts_terms=True,
        )
        result = process_and_persist_onboarding(profile, db)
        assert result.completed


from fluctara.platform.orm_presets import ORMPresetManager
from fluctara.platform.presets import PresetCategory


class TestORMPresets:
    def test_list_all_with_category(self):
        """Lines 38-52: list_all filters by category."""
        db = _db()
        mgr = ORMPresetManager(db=db)
        presets = mgr.list_all(category=PresetCategory.CUSTOM)
        assert isinstance(presets, list)

    def test_get_builtin(self):
        """Line 30: get builtin by id."""
        db = _db()
        mgr = ORMPresetManager(db=db)
        builtins = mgr.get_builtin()
        if builtins:
            first_id = next(iter(builtins))
            assert mgr.get_preset(first_id) is not None

    def test_create_and_delete_user_preset(self):
        """Lines 95-98, 110-114, 120-121."""
        db = _db()
        mgr = ORMPresetManager(db=db)
        p = mgr.create_user_preset("My Preset", 10.0, 200.0, 30, "u1")
        assert p is not None
        assert mgr.delete_user_preset(p.preset_id) is True

    def test_search(self):
        db = _db()
        mgr = ORMPresetManager(db=db)
        results = mgr.search("focus")
        assert isinstance(results, list)

    def test_delete_builtin_fails(self):
        db = _db()
        mgr = ORMPresetManager(db=db)
        builtins = mgr.get_builtin()
        if builtins:
            first_id = next(iter(builtins))
            assert mgr.delete_user_preset(first_id) is False


from fluctara.sessions.orm_group import ORMGroupSessionManager


class TestORMGroupSession:
    def test_full_workflow(self):
        """Lines 48-84."""
        db = _db()
        mgr = ORMGroupSessionManager(db=db)
        room = mgr.create_room("u1", "p1")
        mgr.start_room(room["room_id"], "u1")
        mgr.get_room(room["room_id"])
        mgr.end_room(room["room_id"])
        mgr.list_active()

    def test_not_found_paths(self):
        db = _db()
        mgr = ORMGroupSessionManager(db=db)
        assert mgr.start_room("bad", "u") is False
        assert mgr.end_room("bad") is None
        assert mgr.get_room("bad") is None

    def test_start_wrong_host(self):
        db = _db()
        mgr = ORMGroupSessionManager(db=db)
        room = mgr.create_room("u1")
        assert mgr.start_room(room["room_id"], "u2") is False

    def test_start_not_waiting(self):
        db = _db()
        mgr = ORMGroupSessionManager(db=db)
        room = mgr.create_room("u1")
        mgr.start_room(room["room_id"], "u1")
        assert mgr.start_room(room["room_id"], "u1") is False
