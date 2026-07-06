# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Intelligence Batch2
"""Tests for intelligence module: monitor, optimizer, coach."""

from __future__ import annotations

import time

import numpy as np

from fluctara.intelligence.coach import BrainCoach, CoachingStyle
from fluctara.intelligence.monitor import (
    AlertLevel,
    BiometricSample,
    ContinuousMonitor,
)
from fluctara.intelligence.optimizer import (
    OptimizationGoal,
    ProtocolOptimizer,
    QTable,
    UCBOptimizer,
)

# --- ContinuousMonitor ---


def test_monitor_start_session():
    mon = ContinuousMonitor()
    session = mon.start_session("user1")
    assert session.session_id
    assert session.user_id == "user1"
    assert session.is_active


def test_monitor_add_sample_no_alerts():
    mon = ContinuousMonitor()
    session = mon.start_session("u1")
    sample = BiometricSample(timestamp=time.time(), source="test", hrv_sdnn=50.0, heart_rate=72.0)
    alerts = mon.add_sample(session.session_id, sample)
    assert alerts == []


def test_monitor_add_sample_triggers_alert():
    mon = ContinuousMonitor()
    session = mon.start_session("u1")
    sample = BiometricSample(timestamp=time.time(), source="test", hrv_sdnn=8.0, heart_rate=130.0)
    alerts = mon.add_sample(session.session_id, sample)
    assert len(alerts) >= 2
    levels = {a.level for a in alerts}
    assert AlertLevel.CRITICAL in levels


def test_monitor_add_sample_inactive():
    mon = ContinuousMonitor()
    session = mon.start_session("u1")
    mon.stop_session(session.session_id)
    sample = BiometricSample(timestamp=time.time(), source="test", hrv_sdnn=5.0)
    alerts = mon.add_sample(session.session_id, sample)
    assert alerts == []


def test_monitor_get_trends_needs_samples():
    mon = ContinuousMonitor()
    session = mon.start_session("u1")
    assert mon.get_trends(session.session_id) == []

    for i in range(10):
        sample = BiometricSample(
            timestamp=time.time() + i,
            source="test",
            hrv_sdnn=40.0 + i * 2,
            heart_rate=70.0 - i,
            coherence=0.5 + i * 0.03,
        )
        mon.add_sample(session.session_id, sample)
    trends = mon.get_trends(session.session_id)
    assert len(trends) > 0


def test_monitor_get_state():
    mon = ContinuousMonitor()
    session = mon.start_session("u1")
    sample = BiometricSample(timestamp=time.time(), source="test", heart_rate=75.0, coherence=0.6)
    mon.add_sample(session.session_id, sample)
    state = mon.get_state(session.session_id)
    assert state["sample_count"] == 1
    assert state["latest"]["heart_rate"] == 75.0


def test_monitor_get_state_nonexistent():
    mon = ContinuousMonitor()
    state = mon.get_state("fake")
    assert "error" in state


def test_monitor_stop_session():
    mon = ContinuousMonitor()
    session = mon.start_session("u1")
    result = mon.stop_session(session.session_id)
    assert result["total_samples"] == 0
    assert "duration_s" in result


def test_monitor_acknowledge_alert():
    mon = ContinuousMonitor()
    session = mon.start_session("u1")
    sample = BiometricSample(timestamp=time.time(), source="test", heart_rate=125.0)
    alerts = mon.add_sample(session.session_id, sample)
    assert len(alerts) > 0
    assert mon.acknowledge_alert(session.session_id, alerts[0].alert_id)
    assert not mon.acknowledge_alert(session.session_id, "fake_id")
    assert not mon.acknowledge_alert("fake_session", alerts[0].alert_id)


def test_monitor_on_sample_callback():
    mon = ContinuousMonitor()
    session = mon.start_session("u1")
    received = []
    mon.on_sample(lambda sid, s, a: received.append(sid))
    sample = BiometricSample(timestamp=time.time(), source="test")
    mon.add_sample(session.session_id, sample)
    assert len(received) == 1


def test_monitor_get_trends_python_fallback(monkeypatch):
    # With the Rust engine absent the trend delta is computed in Python; force
    # that path so the pure-Python deployment is exercised regardless of build.
    import fluctara.intelligence.monitor as mon_mod

    monkeypatch.setattr(mon_mod, "_HAS_RUST", False)
    mon = ContinuousMonitor()
    session = mon.start_session("u1")
    for i in range(6):
        mon.add_sample(
            session.session_id,
            BiometricSample(
                timestamp=time.time() + i, source="t", hrv_sdnn=40.0 + i * 2, heart_rate=70.0 - i
            ),
        )
    trends = mon.get_trends(session.session_id)
    assert len(trends) > 0


class TestMonitorOwnerScoping:
    """A monitoring session is reachable only by the user who started it.

    Every by-id accessor takes an opt-in ``user_id``: a supplied caller resolves
    only its own session, so a foreign id is indistinguishable from a missing one
    (no cross-user read or write, no existence oracle); ``user_id=None`` is the
    unscoped internal path and stays byte-unchanged.
    """

    @staticmethod
    def _sixpack(mon: ContinuousMonitor, sid: str, *, user_id: str | None = None) -> None:
        for i in range(6):
            mon.add_sample(
                sid,
                BiometricSample(
                    timestamp=time.time() + i,
                    source="t",
                    hrv_sdnn=40.0 + i * 2,
                    heart_rate=70.0 - i,
                ),
                user_id=user_id,
            )

    def test_foreign_add_sample_is_dropped(self):
        mon = ContinuousMonitor()
        session = mon.start_session("alice")
        alerts = mon.add_sample(
            session.session_id,
            BiometricSample(timestamp=time.time(), source="t", heart_rate=130.0),
            user_id="bob",
        )
        assert alerts == []
        # The sample never landed: the owner's session is still empty.
        assert mon.get_state(session.session_id, user_id="alice")["sample_count"] == 0

    def test_foreign_get_trends_is_empty_owner_sees_them(self):
        mon = ContinuousMonitor()
        session = mon.start_session("alice")
        self._sixpack(mon, session.session_id)
        assert mon.get_trends(session.session_id, user_id="bob") == []
        assert len(mon.get_trends(session.session_id, user_id="alice")) > 0
        # Unscoped internal callers still see the trends.
        assert len(mon.get_trends(session.session_id)) > 0

    def test_foreign_get_state_is_missing(self):
        mon = ContinuousMonitor()
        session = mon.start_session("alice")
        mon.add_sample(
            session.session_id,
            BiometricSample(timestamp=time.time(), source="t", heart_rate=75.0),
        )
        foreign = mon.get_state(session.session_id, user_id="bob")
        assert foreign == {"error": "not found"}
        assert mon.get_state(session.session_id, user_id="alice")["sample_count"] == 1

    def test_foreign_stop_is_refused_and_session_survives(self):
        mon = ContinuousMonitor()
        session = mon.start_session("alice")
        assert mon.stop_session(session.session_id, user_id="bob") == {"error": "not found"}
        # Alice's session was not deactivated — she can still stream into it.
        assert (
            mon.add_sample(
                session.session_id,
                BiometricSample(timestamp=time.time(), source="t", hrv_sdnn=50.0),
                user_id="alice",
            )
            == []
        )
        assert mon.get_state(session.session_id, user_id="alice")["sample_count"] == 1
        # The owner can stop it.
        assert "duration_s" in mon.stop_session(session.session_id, user_id="alice")

    def test_foreign_acknowledge_is_refused(self):
        mon = ContinuousMonitor()
        session = mon.start_session("alice")
        alerts = mon.add_sample(
            session.session_id,
            BiometricSample(timestamp=time.time(), source="t", heart_rate=130.0),
        )
        assert alerts
        assert not mon.acknowledge_alert(session.session_id, alerts[0].alert_id, user_id="bob")
        assert mon.acknowledge_alert(session.session_id, alerts[0].alert_id, user_id="alice")


# --- UCBOptimizer ---


def test_ucb_suggest_initial():
    opt = UCBOptimizer(n_candidates=5)
    params = opt.suggest()
    assert "beat_frequency" in params
    assert "carrier_frequency" in params


def test_ucb_suggest_and_update():
    opt = UCBOptimizer(n_candidates=3)
    for _ in range(5):
        params = opt.suggest()
        opt.update(params, reward=0.7)
    params = opt.suggest()
    assert isinstance(params, dict)


# --- QTable ---


def test_qtable_get_action():
    qt = QTable()
    state = np.array([0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5, 0.5])
    action = qt.get_action(state)
    assert "beat_frequency" in action


def test_qtable_update():
    qt = QTable()
    s = np.array([0.5] * 8)
    ns = np.array([0.6] * 8)
    action = qt.get_action(s)
    qt.update(s, action, reward=0.8, next_state=ns)
    # Should not raise


# --- ProtocolOptimizer ---


def test_protocol_optimizer_get_profile():
    opt = ProtocolOptimizer()
    profile = opt.get_profile("u1")
    assert profile.user_id == "u1"
    assert profile.session_count == 0


def test_protocol_optimizer_optimize():
    opt = ProtocolOptimizer()
    result = opt.optimize("u1", OptimizationGoal.MAXIMIZE_ENTRAINMENT)
    assert result.params
    assert 0 < result.confidence < 1.0
    # A fresh optimiser is in the cold-start exploration phase: the rationale
    # must say so honestly, not claim "UCB-optimised" before any outcome exists.
    assert "Exploring" in result.rationale
    assert "cold-start" in result.rationale


def test_ucb_optimizer_transitions_from_exploration_to_ucb():
    # The bandit explores (random / unvisited arms) until every arm has an
    # outcome, then the UCB1 acquisition drives the choice. last_phase reports
    # the real phase honestly.
    from fluctara.intelligence.optimizer import UCBOptimizer

    opt = UCBOptimizer(n_candidates=5)
    assert opt.last_phase == "exploration"
    # Feed each suggestion straight back so every arm accrues a count.
    for _ in range(40):
        params = opt.suggest()
        opt.update(params, reward=0.7)
    # After exhausting the random + unvisited-arm phases, suggestions are UCB1.
    opt.suggest()
    assert opt.last_phase == "ucb"


def test_protocol_optimizer_record_outcome():
    opt = ProtocolOptimizer()
    result = opt.optimize("u1", OptimizationGoal.DEEP_STATE)
    opt.record_outcome(
        "u1",
        OptimizationGoal.DEEP_STATE,
        result.params,
        reward=0.85,
        biometric_state=np.array([0.5] * 8),
        next_state=np.array([0.7] * 8),
    )
    profile = opt.get_profile("u1")
    assert profile.session_count == 1
    assert profile.best_score == 0.85


def test_protocol_optimizer_adapt_realtime():
    opt = ProtocolOptimizer()
    params = opt.adapt_realtime(np.array([0.4] * 8))
    assert "beat_frequency" in params


# --- BrainCoach ---


def test_coach_start_session():
    coach = BrainCoach()
    session = coach.start_session("u1", CoachingStyle.ANALYTICAL)
    assert session.session_id
    assert session.style == CoachingStyle.ANALYTICAL
    assert len(session.messages) == 1
    assert session.messages[0].role == "coach"


def test_coach_process_message():
    coach = BrainCoach()
    session = coach.start_session("u1")
    msg = coach.process_message(session.session_id, "I feel tired")
    assert msg is not None
    assert msg.role == "coach"
    assert len(msg.text) > 0


def test_coach_process_message_stress():
    coach = BrainCoach()
    session = coach.start_session("u1")
    msg = coach.process_message(session.session_id, "I'm very stressed and anxious")
    assert msg is not None
    assert msg.role == "coach"
    assert len(msg.text) > 0


def test_coach_process_message_focus():
    coach = BrainCoach()
    session = coach.start_session("u1")
    msg = coach.process_message(session.session_id, "Need to concentrate on work")
    assert msg is not None
    assert msg.role == "coach"
    assert len(msg.text) > 0


def test_coach_process_unknown_returns_default():
    coach = BrainCoach()
    session = coach.start_session("u1")
    msg = coach.process_message(session.session_id, "xyzzy")
    assert msg is not None
    assert msg.role == "coach"
    assert len(msg.text) > 0


def test_coach_process_nonexistent_session():
    coach = BrainCoach()
    assert coach.process_message("fake", "hello") is None


def test_coach_generate_debrief_good():
    coach = BrainCoach()
    debrief = coach.generate_debrief(
        "s1", evs_avg=75.0, evs_peak=92.0, evs_grade="A", duration_min=25, protocol_id="alpha_relax"
    )
    assert "Strong entrainment" in debrief.strengths[0]
    assert "deep state" in debrief.strengths[1]
    assert "Continue with alpha_relax" in debrief.next_suggestion


def test_coach_generate_debrief_poor():
    coach = BrainCoach()
    debrief = coach.generate_debrief(
        "s1", evs_avg=30.0, evs_peak=45.0, evs_grade="F", duration_min=8, protocol_id="beta_focus"
    )
    assert len(debrief.improvements) >= 2
    ns = debrief.next_suggestion.lower()
    assert "recalibrating" in ns or "different protocol" in ns


def test_coach_get_session():
    coach = BrainCoach()
    session = coach.start_session("u1")
    assert coach.get_session(session.session_id) is session
    assert coach.get_session("fake") is None


def test_coach_all_styles():
    coach = BrainCoach()
    for style in CoachingStyle:
        session = coach.start_session("u1", style)
        assert session.messages[0].text
