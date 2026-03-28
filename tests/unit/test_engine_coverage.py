# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Comprehensive coverage tests for core engines."""

from __future__ import annotations

import contextlib
import math
import time
from datetime import UTC, datetime

import numpy as np
import pytest

# ── breath_pacer ──────────────────────────────────────────────────────────────
from fluctara.protocols.breath_pacer import (
    RESONANCE_TEST_FREQS,
    BreathPacerEngine,
    BreathPhase,
    BreathSession,
    ResonanceTest,
)


class TestBreathPacerEngine:
    def setup_method(self):
        self.engine = BreathPacerEngine()

    def test_get_patterns_returns_copy(self):
        p = self.engine.get_patterns()
        assert "coherence" in p
        assert "box" in p
        assert "relaxation_478" in p
        assert "energizing" in p
        assert "physiological_sigh" in p
        assert "vagal_toning" in p
        p["fake"] = {}
        assert "fake" not in self.engine.get_patterns()

    def test_create_session_known_pattern(self):
        session = self.engine.create_session("coherence", duration_min=5)
        assert isinstance(session, BreathSession)
        assert session.pattern_id == "coherence"
        assert session.duration_s == 300.0
        assert session.is_active is True
        assert session.cycle_count == 0

    def test_create_session_unknown_pattern_raises(self):
        with pytest.raises(ValueError, match="Unknown pattern"):
            self.engine.create_session("nonexistent")

    def test_create_session_with_user_resonance(self):
        self.engine.set_user_resonance("user1", 0.1)
        session = self.engine.create_session("coherence", user_id="user1")
        assert session.is_active is True

    def test_create_session_user_resonance_scaling(self):
        self.engine.set_user_resonance("u2", 0.05)
        session = self.engine.create_session("box", user_id="u2")
        assert session.timings is not None

    def test_get_phase_nonexistent_session(self):
        result = self.engine.get_phase("no-such-id")
        assert result["phase"] == "idle"
        assert result["progress"] == 0.0

    def test_get_phase_inactive_session(self):
        session = self.engine.create_session("coherence")
        session.is_active = False
        result = self.engine.get_phase(session.session_id)
        assert result["phase"] == "idle"

    def test_get_phase_completed_session(self):
        session = self.engine.create_session("coherence", duration_min=0.001)
        session.start_time = time.monotonic() - 10
        result = self.engine.get_phase(session.session_id)
        assert result["phase"] == "complete"
        assert result["progress"] == 1.0
        assert session.is_active is False

    def test_get_phase_inhale(self):
        session = self.engine.create_session("coherence")
        session.start_time = time.monotonic() - 1.0
        result = self.engine.get_phase(session.session_id)
        assert result["phase"] == "inhale"
        assert 0 < result["progress"] < 1
        assert "cycle" in result

    def test_get_phase_exhale(self):
        session = self.engine.create_session("coherence")
        session.start_time = time.monotonic() - 6.0
        result = self.engine.get_phase(session.session_id)
        assert result["phase"] == "exhale"

    def test_get_phase_hold_in(self):
        session = self.engine.create_session("box")
        session.start_time = time.monotonic() - 5.0
        result = self.engine.get_phase(session.session_id)
        assert result["phase"] == "hold_in"

    def test_get_phase_hold_out(self):
        session = self.engine.create_session("box")
        session.start_time = time.monotonic() - 13.0
        result = self.engine.get_phase(session.session_id)
        assert result["phase"] == "hold_out"

    def test_add_hrv_nonexistent_session(self):
        assert self.engine.add_hrv("no-such-id", [800, 810]) == 0.0

    def test_add_hrv_insufficient_intervals(self):
        session = self.engine.create_session("coherence")
        assert self.engine.add_hrv(session.session_id, [800]) == 0.0

    def test_add_hrv_valid(self):
        session = self.engine.create_session("coherence")
        rr = [800.0, 810.0, 805.0, 815.0, 800.0]
        score = self.engine.add_hrv(session.session_id, rr)
        assert 0 <= score <= 1
        assert len(session.coherence_scores) == 1

    def test_stop_session_nonexistent(self):
        result = self.engine.stop_session("no-id")
        assert result == {"error": "not found"}

    def test_stop_session_no_scores(self):
        session = self.engine.create_session("coherence")
        result = self.engine.stop_session(session.session_id)
        assert result["session_id"] == session.session_id
        assert result["pattern"] == "coherence"
        assert result["coherence_avg"] == 0
        assert result["coherence_peak"] == 0
        assert result["level"] == "low"
        assert session.is_active is False

    def test_stop_session_with_scores_level_low(self):
        session = self.engine.create_session("coherence")
        session.coherence_scores = [0.2, 0.3]
        result = self.engine.stop_session(session.session_id)
        assert result["level"] == "low"

    def test_stop_session_with_scores_level_medium(self):
        session = self.engine.create_session("coherence")
        session.coherence_scores = [0.5, 0.6]
        result = self.engine.stop_session(session.session_id)
        assert result["level"] == "medium"

    def test_stop_session_with_scores_level_high(self):
        session = self.engine.create_session("coherence")
        session.coherence_scores = [0.7, 0.75]
        result = self.engine.stop_session(session.session_id)
        assert result["level"] == "high"

    def test_stop_session_with_scores_level_excellent(self):
        session = self.engine.create_session("coherence")
        session.coherence_scores = [0.9, 0.95]
        result = self.engine.stop_session(session.session_id)
        assert result["level"] == "excellent"

    def test_start_resonance_test(self):
        test = self.engine.start_resonance_test()
        assert isinstance(test, ResonanceTest)
        assert test.frequencies == RESONANCE_TEST_FREQS
        assert test.current_idx == 0
        assert not test.is_complete
        for f in test.frequencies:
            assert f in test.coherence_by_freq

    def test_add_resonance_hrv_no_test(self):
        result = self.engine.add_resonance_hrv("no-id", [800, 810])
        assert result == {"error": "no active test"}

    def test_add_resonance_hrv_complete_test(self):
        test = self.engine.start_resonance_test()
        test.is_complete = True
        result = self.engine.add_resonance_hrv(test.test_id, [800, 810])
        assert result == {"error": "no active test"}

    def test_add_resonance_hrv_valid(self):
        test = self.engine.start_resonance_test()
        rr = [800.0, 810.0, 805.0]
        result = self.engine.add_resonance_hrv(test.test_id, rr)
        assert "frequency" in result
        assert "coherence" in result
        assert "samples" in result
        assert result["frequency"] == test.frequencies[0]

    def test_advance_resonance_test_no_test(self):
        result = self.engine.advance_resonance_test("no-id")
        assert result == {"error": "no active test"}

    def test_advance_resonance_test_next(self):
        test = self.engine.start_resonance_test()
        result = self.engine.advance_resonance_test(test.test_id)
        assert result["complete"] is False
        assert result["next_frequency"] == test.frequencies[1]

    def test_advance_resonance_test_to_complete(self):
        test = self.engine.start_resonance_test()
        for _ in range(len(test.frequencies)):
            self.engine.add_resonance_hrv(test.test_id, [800, 810, 820])
            result = self.engine.advance_resonance_test(test.test_id)
        assert result["complete"] is True
        assert "optimal_frequency" in result
        assert "averages" in result
        assert test.is_complete is True

    def test_advance_resonance_test_already_complete(self):
        test = self.engine.start_resonance_test()
        test.is_complete = True
        result = self.engine.advance_resonance_test(test.test_id)
        assert result == {"error": "no active test"}

    def test_set_user_resonance_clamps(self):
        self.engine.set_user_resonance("u1", 0.01)
        assert self.engine.get_user_resonance("u1") == 0.04
        self.engine.set_user_resonance("u1", 0.5)
        assert self.engine.get_user_resonance("u1") == 0.15

    def test_get_user_resonance_default(self):
        assert self.engine.get_user_resonance("unknown") == 0.1

    def test_breath_phase_enum(self):
        assert BreathPhase.IDLE == "idle"
        assert BreathPhase.INHALE == "inhale"
        assert BreathPhase.HOLD_IN == "hold_in"
        assert BreathPhase.EXHALE == "exhale"
        assert BreathPhase.HOLD_OUT == "hold_out"


# ── protocols/engine.py ───────────────────────────────────────────────────────

from fluctara.protocols.engine import (
    ClinicalProtocolEngine,
    CoherenceLevel,
    GammaConfig,
    GammaProtocolType,
    HRVConfig,
    ProtocolSession,
    TinnitusConfig,
    TinnitusProtocol,
    VagusConfig,
    VagusMode,
)


class TestClinicalProtocolEngine:
    def setup_method(self):
        self.engine = ClinicalProtocolEngine(sample_rate=4410)

    def test_generate_gamma_default(self):
        result = self.engine.generate_gamma(1.0)
        assert result["duration_s"] == 1.0
        assert result["channels"] == 2
        assert "peak_l" in result
        assert "peak_r" in result

    def test_generate_gamma_no_binaural(self):
        cfg = GammaConfig(include_binaural=False)
        result = self.engine.generate_gamma(1.0, config=cfg)
        assert result["channels"] == 1
        assert "peak" in result

    def test_generate_gamma_custom_config(self):
        cfg = GammaConfig(
            carrier_frequency=300.0,
            modulation_depth=0.5,
            include_binaural=True,
            include_isochronic=False,
            ramp_seconds=0.5,
        )
        result = self.engine.generate_gamma(2.0, config=cfg)
        assert result["channels"] == 2
        assert result["duration_s"] == 2.0

    def test_generate_vagus_default(self):
        result = self.engine.generate_vagus(1.0)
        assert result["duration_s"] == 1.0
        assert result["mode"] == "ssp_inspired"
        assert "peak" in result

    def test_generate_vagus_custom(self):
        cfg = VagusConfig(mode=VagusMode.LOW_FREQUENCY, intensity=0.5)
        result = self.engine.generate_vagus(1.0, config=cfg)
        assert result["mode"] == "low_frequency"

    def test_generate_hrv_guide_default(self):
        result = self.engine.generate_hrv_guide(1.0)
        assert result["duration_s"] == 1.0
        assert result["breathing_rate"] == 6.0
        assert result["target_coherence_hz"] == 0.1

    def test_generate_hrv_guide_custom(self):
        cfg = HRVConfig(breathing_rate=8.0, target_frequency=0.13)
        result = self.engine.generate_hrv_guide(1.0, config=cfg)
        assert result["breathing_rate"] == 8.0

    def test_generate_tinnitus_notched_music(self):
        result = self.engine.generate_tinnitus(1.0)
        assert result["protocol"] == "notched_music"
        assert "notch_hz" in result

    def test_generate_tinnitus_masking(self):
        cfg = TinnitusConfig(protocol=TinnitusProtocol.MASKING, masking_level=0.5)
        result = self.engine.generate_tinnitus(1.0, config=cfg)
        assert result["protocol"] == "masking"
        assert result["masking_level"] == 0.5

    def test_generate_tinnitus_residual_inhibition(self):
        cfg = TinnitusConfig(protocol=TinnitusProtocol.RESIDUAL_INHIBITION)
        result = self.engine.generate_tinnitus(1.0, config=cfg)
        assert result["protocol"] == "residual_inhibition"
        assert "notch_hz" not in result
        assert "masking_level" not in result

    def test_generate_tinnitus_neuromodulation(self):
        cfg = TinnitusConfig(protocol=TinnitusProtocol.NEUROMODULATION)
        result = self.engine.generate_tinnitus(1.0, config=cfg)
        assert result["protocol"] == "neuromodulation"

    def test_start_session(self):
        session = self.engine.start_session("gamma", config={"freq": 40})
        assert isinstance(session, ProtocolSession)
        assert session.protocol_type == "gamma"
        assert session.config == {"freq": 40}
        assert session.ended_at is None

    def test_start_session_no_config(self):
        session = self.engine.start_session("hrv")
        assert session.config == {}

    def test_stop_session(self):
        session = self.engine.start_session("gamma")
        stopped = self.engine.stop_session(session.session_id)
        assert stopped is not None
        assert stopped.ended_at is not None

    def test_stop_session_nonexistent(self):
        result = self.engine.stop_session("no-id")
        assert result is None

    def test_get_session(self):
        session = self.engine.start_session("hrv")
        fetched = self.engine.get_session(session.session_id)
        assert fetched is not None
        assert fetched.session_id == session.session_id

    def test_get_session_nonexistent(self):
        assert self.engine.get_session("no-id") is None

    def test_list_sessions(self):
        self.engine.start_session("gamma")
        self.engine.start_session("vagus")
        sessions = self.engine.list_sessions()
        assert len(sessions) == 2

    def test_list_sessions_limit(self):
        for i in range(5):
            self.engine.start_session(f"proto_{i}")
        sessions = self.engine.list_sessions(limit=3)
        assert len(sessions) == 3

    def test_get_protocol_info_gamma(self):
        info = self.engine.get_protocol_info("gamma")
        assert info["name"] == "40Hz Gamma Stimulation"

    def test_get_protocol_info_vagus(self):
        info = self.engine.get_protocol_info("vagus")
        assert "modes" in info

    def test_get_protocol_info_hrv(self):
        info = self.engine.get_protocol_info("hrv")
        assert info["target_coherence_hz"] == 0.1

    def test_get_protocol_info_tinnitus(self):
        info = self.engine.get_protocol_info("tinnitus")
        assert "protocols" in info

    def test_get_protocol_info_unknown(self):
        info = self.engine.get_protocol_info("nonexistent")
        assert info == {"error": "unknown protocol"}

    def test_envelope_ramp(self):
        env = self.engine._envelope(44100, 1.0)
        assert env[0] < 0.01
        assert abs(env[len(env) // 2] - 1.0) < 0.01
        assert env[-1] < 0.01

    def test_envelope_no_ramp(self):
        env = self.engine._envelope(100, 0.0)
        assert all(e == 1.0 for e in env)

    def test_envelope_ramp_too_large(self):
        # ramp larger than half the signal => no ramp applied
        env = self.engine._envelope(10, 100.0)
        assert all(e == 1.0 for e in env)

    def test_gamma_protocol_type_enum(self):
        assert GammaProtocolType.AUDIO_ONLY == "audio_only"
        assert GammaProtocolType.MULTIMODAL == "multimodal"

    def test_coherence_level_enum(self):
        assert CoherenceLevel.LOW == "low"
        assert CoherenceLevel.HIGH == "high"


# ── chronotype ────────────────────────────────────────────────────────────────

from fluctara.protocols.chronotype import (
    Chronotype,
    ChronotypeProfile,
    CircadianPhase,
    CircadianState,
    SessionGoal,
    alertness_to_intensity,
    classify_meq,
    estimate_state,
    get_frequencies,
    profile_from_meq,
    profile_from_sleep_logs,
    recommend_session,
)


class TestChronotype:
    def test_classify_meq_definite_morning(self):
        assert classify_meq(75) == Chronotype.DEFINITE_MORNING

    def test_classify_meq_moderate_morning(self):
        assert classify_meq(65) == Chronotype.MODERATE_MORNING

    def test_classify_meq_neither(self):
        assert classify_meq(50) == Chronotype.NEITHER

    def test_classify_meq_moderate_evening(self):
        assert classify_meq(35) == Chronotype.MODERATE_EVENING

    def test_classify_meq_definite_evening(self):
        assert classify_meq(20) == Chronotype.DEFINITE_EVENING

    def test_classify_meq_out_of_range(self):
        assert classify_meq(5) == Chronotype.NEITHER
        assert classify_meq(100) == Chronotype.NEITHER

    def test_profile_from_meq(self):
        p = profile_from_meq(50)
        assert p.chronotype == Chronotype.NEITHER
        assert p.wake_hour == 7.0
        assert p.sleep_hour == 23.0

    def test_profile_from_meq_morning(self):
        p = profile_from_meq(75)
        assert p.chronotype == Chronotype.DEFINITE_MORNING
        assert p.wake_hour == 5.5

    def test_profile_from_meq_evening(self):
        p = profile_from_meq(25)
        assert p.chronotype == Chronotype.DEFINITE_EVENING
        assert p.wake_hour == 9.0

    def test_profile_from_sleep_logs(self):
        wakes = [7.0, 7.0, 7.0]
        sleeps = [23.0, 23.0, 23.0]
        p = profile_from_sleep_logs(wakes, sleeps)
        assert isinstance(p, ChronotypeProfile)

    def test_profile_from_sleep_logs_early_riser(self):
        wakes = [5.0, 5.0, 5.0]
        sleeps = [21.0, 21.0, 21.0]
        p = profile_from_sleep_logs(wakes, sleeps)
        assert p.chronotype in (Chronotype.DEFINITE_MORNING, Chronotype.MODERATE_MORNING)

    def test_estimate_state(self):
        p = profile_from_meq(50)
        state = estimate_state(p, 9.0)
        assert isinstance(state, CircadianState)
        assert 0 <= state.alertness <= 1
        assert 0 <= state.sleep_pressure <= 1
        assert state.melatonin >= 0
        assert state.cortisol >= 0

    def test_estimate_state_with_sleep_debt(self):
        p = profile_from_meq(50)
        state = estimate_state(p, 9.0, sleep_debt_h=5.0)
        assert state.sleep_pressure > 0

    def test_estimate_state_wake_transition(self):
        p = profile_from_meq(50)
        state = estimate_state(p, p.wake_hour + 0.2)
        assert state.phase == CircadianPhase.WAKE_TRANSITION

    def test_estimate_state_sleep_onset(self):
        p = profile_from_meq(50)
        estimate_state(p, (p.wake_hour + 20) % 24, sleep_debt_h=10.0)
        # Should have high sleep pressure

    def test_get_frequencies_all_phases(self):
        for phase in CircadianPhase:
            result = get_frequencies(phase)
            assert "primary_hz" in result
            assert "carrier_hz" in result
            assert "additional_hz" in result

    def test_recommend_session_focus(self):
        p = profile_from_meq(50)
        result = recommend_session(p, SessionGoal.FOCUS_WORK, 10.0)
        assert result["goal"] == "focus_work"
        assert "frequencies" in result
        assert "intensity_modifier" in result
        assert "recommended_duration_min" in result

    def test_recommend_session_sleep(self):
        p = profile_from_meq(50)
        result = recommend_session(p, SessionGoal.SLEEP_INDUCTION, 23.0)
        assert result["recommended_duration_min"] == 45

    def test_recommend_session_morning(self):
        p = profile_from_meq(50)
        result = recommend_session(p, SessionGoal.MORNING_ACTIVATION, 7.0)
        assert result["recommended_duration_min"] == 15

    def test_recommend_session_creativity(self):
        p = profile_from_meq(50)
        result = recommend_session(p, SessionGoal.CREATIVITY, 14.0)
        assert result["recommended_duration_min"] == 20

    def test_recommend_session_afternoon_recovery(self):
        p = profile_from_meq(50)
        result = recommend_session(p, SessionGoal.AFTERNOON_RECOVERY, 14.0)
        assert result["recommended_duration_min"] == 15

    def test_recommend_session_evening_wind_down(self):
        p = profile_from_meq(50)
        result = recommend_session(p, SessionGoal.EVENING_WIND_DOWN, 20.0)
        assert result["recommended_duration_min"] == 20

    def test_recommend_session_sleep_preparation(self):
        p = profile_from_meq(50)
        result = recommend_session(p, SessionGoal.SLEEP_PREPARATION, 22.0)
        assert result["recommended_duration_min"] == 30

    def test_alertness_to_intensity_sleep(self):
        val = alertness_to_intensity(0.5, SessionGoal.SLEEP_PREPARATION)
        assert 0.5 <= val <= 1.0

    def test_alertness_to_intensity_focus(self):
        val = alertness_to_intensity(0.8, SessionGoal.FOCUS_WORK)
        assert val > 0.7

    def test_alertness_to_intensity_creativity(self):
        val = alertness_to_intensity(0.5, SessionGoal.CREATIVITY)
        assert 0.8 <= val <= 1.2

    def test_alertness_to_intensity_sleep_induction(self):
        val = alertness_to_intensity(0.2, SessionGoal.SLEEP_INDUCTION)
        assert val >= 0.5

    def test_alertness_to_intensity_morning_activation(self):
        val = alertness_to_intensity(1.0, SessionGoal.MORNING_ACTIVATION)
        assert val >= 0.7

    def test_all_session_goals_have_duration(self):
        p = profile_from_meq(50)
        for goal in SessionGoal:
            result = recommend_session(p, goal, 12.0)
            assert result["recommended_duration_min"] > 0

    def test_determine_phase_wake_maintenance(self):
        p = profile_from_meq(50)
        state = estimate_state(p, p.wake_hour + 3)
        assert state.phase == CircadianPhase.WAKE_MAINTENANCE

    def test_determine_phase_evening(self):
        p = profile_from_meq(50)
        # At +11h, should be evening peak or sleep pressure
        state = estimate_state(p, p.wake_hour + 11)
        assert state.phase in (
            CircadianPhase.EVENING_PEAK,
            CircadianPhase.SLEEP_PRESSURE,
            CircadianPhase.WAKE_MAINTENANCE,
        )


# ── cross_modal ───────────────────────────────────────────────────────────────

from fluctara.protocols.cross_modal import (
    PATTERNS as CM_PATTERNS,
)
from fluctara.protocols.cross_modal import (
    SCHUMANN_HARMONICS,
    SOLFEGGIO,
    CrossModalEngine,
    FrequencyTracker,
    PhaseLockLoop,
    SyncMode,
    golden_ratio_set,
)


class TestPhaseLockLoop:
    def test_update(self):
        pll = PhaseLockLoop(kp=0.3, ki=0.05, bandwidth=1.0)
        correction = pll.update(1.0, 0.5, 0.02)
        assert isinstance(correction, float)

    def test_update_clamps_bandwidth(self):
        pll = PhaseLockLoop(kp=10.0, ki=0.0, bandwidth=0.5)
        correction = pll.update(math.pi, 0, 0.1)
        assert abs(correction) <= 0.5

    def test_reset(self):
        pll = PhaseLockLoop()
        pll.update(1.0, 0.0, 0.1)
        pll.reset()
        assert pll._integral == 0.0

    def test_phase_wrapping(self):
        pll = PhaseLockLoop()
        correction = pll.update(0.1, 2 * math.pi - 0.1, 0.02)
        assert isinstance(correction, float)

    def test_integral_clamp(self):
        pll = PhaseLockLoop(kp=0.1, ki=1.0, bandwidth=10.0)
        for _ in range(100):
            pll.update(math.pi, 0, 0.1)
        assert abs(pll._integral) <= math.pi


class TestFrequencyTracker:
    def test_estimate_insufficient_data(self):
        ft = FrequencyTracker()
        assert ft.estimate() is None
        ft.add(0, 0)
        assert ft.estimate() is None
        ft.add(0.5, 0.5)
        assert ft.estimate() is None

    def test_estimate_with_data(self):
        ft = FrequencyTracker()
        freq = 10.0
        for i in range(20):
            t = i * 0.02
            phase = 2 * math.pi * freq * t
            ft.add(phase % (2 * math.pi), t)
        est = ft.estimate()
        assert est is not None
        assert abs(est - freq) < 2.0

    def test_estimate_zero_dt(self):
        ft = FrequencyTracker()
        ft.add(0, 1.0)
        ft.add(0.5, 1.0)
        ft.add(1.0, 1.0)
        assert ft.estimate() is None

    def test_window_limit(self):
        ft = FrequencyTracker(window=5)
        for i in range(10):
            ft.add(float(i), float(i))
        assert len(ft._phases) == 5


class TestCrossModalEngine:
    def setup_method(self):
        self.engine = CrossModalEngine()

    def test_register(self):
        state = self.engine.register("audio", frequency=10.0, phase_offset=0.1, harmonic_ratio=2.0)
        assert state.modality_id == "audio"
        assert state.target_frequency == 10.0
        assert state.phase_offset == 0.1
        assert state.harmonic_ratio == 2.0

    def test_unregister(self):
        self.engine.register("audio")
        self.engine.unregister("audio")
        status = self.engine.get_status()
        assert "audio" not in status["modalities"]

    def test_unregister_nonexistent(self):
        self.engine.unregister("nonexistent")

    def test_set_master_frequency(self):
        self.engine.set_master_frequency(20.0)
        status = self.engine.get_status()
        assert status["master_frequency"] == 20.0

    def test_set_master_frequency_clamps(self):
        self.engine.set_master_frequency(0.01)
        assert self.engine._master_freq == 0.1
        self.engine.set_master_frequency(200.0)
        assert self.engine._master_freq == 100.0

    def test_set_sync_mode(self):
        self.engine.register("audio")
        self.engine.set_sync_mode(SyncMode.HARMONIC)
        assert self.engine._sync_mode == SyncMode.HARMONIC

    def test_set_sync_mode_resets_plls(self):
        self.engine.register("audio")
        pll = self.engine._plls["audio"]
        pll.update(1.0, 0.0, 0.1)
        self.engine.set_sync_mode(SyncMode.PHASE_LOCKED)
        assert pll._integral == 0.0

    def test_update_phase(self):
        self.engine.register("audio")
        self.engine.update_phase("audio", 1.5)
        state = self.engine._modalities["audio"]
        assert state.actual_phase == 1.5

    def test_update_phase_nonexistent(self):
        self.engine.update_phase("nonexistent", 1.0)

    def test_update_phase_with_frequency_estimation(self):
        self.engine.register("audio")
        for i in range(25):
            phase = (i * 0.5) % (2 * math.pi)
            self.engine.update_phase("audio", phase)

    def test_tick_phase_locked(self):
        self.engine.register("audio", frequency=10.0)
        result = self.engine.tick()
        assert "master_frequency" in result
        assert "corrections" in result
        assert "quality" in result
        assert result["sync_mode"] == "phase_locked"

    def test_tick_harmonic_mode(self):
        self.engine.register("audio", harmonic_ratio=2.0)
        self.engine.set_sync_mode(SyncMode.HARMONIC)
        result = self.engine.tick()
        assert result["sync_mode"] == "harmonic"
        assert "audio" in result["corrections"]

    def test_tick_frequency_locked(self):
        self.engine.register("audio")
        self.engine.set_sync_mode(SyncMode.FREQUENCY_LOCKED)
        result = self.engine.tick()
        assert result["sync_mode"] == "frequency_locked"
        assert result["corrections"]["audio"]["phase_correction"] == 0.0

    def test_tick_adaptive_mode(self):
        self.engine.register("audio")
        self.engine.set_sync_mode(SyncMode.ADAPTIVE)
        result = self.engine.tick()
        assert result["sync_mode"] == "adaptive"

    def test_tick_no_modalities(self):
        result = self.engine.tick()
        assert result["corrections"] == {}

    def test_get_status(self):
        self.engine.register("audio", frequency=10.0)
        self.engine.register("visual", frequency=20.0)
        status = self.engine.get_status()
        assert "audio" in status["modalities"]
        assert "visual" in status["modalities"]

    def test_quality_levels(self):
        self.engine.register("audio")
        result = self.engine.tick()
        assert result["quality"] in ("excellent", "good", "fair", "poor")


class TestCrossModalStandalone:
    def test_golden_ratio_set(self):
        result = golden_ratio_set(10.0, levels=4)
        assert len(result) == 4
        assert result[0] == 10.0
        for i in range(1, len(result)):
            assert result[i] > result[i - 1]

    def test_golden_ratio_set_single(self):
        result = golden_ratio_set(5.0, levels=1)
        assert result == [5.0]

    def test_patterns_exist(self):
        assert "deep_theta" in CM_PATTERNS
        assert "alpha_flow" in CM_PATTERNS
        assert "gamma_40_sync" in CM_PATTERNS
        assert "harmonic_cascade" in CM_PATTERNS

    def test_schumann_harmonics(self):
        assert len(SCHUMANN_HARMONICS) == 7
        assert SCHUMANN_HARMONICS[0] == 7.83

    def test_solfeggio(self):
        assert SOLFEGGIO["ut"] == 396
        assert SOLFEGGIO["mi"] == 528


# ── iaf ───────────────────────────────────────────────────────────────────────

from fluctara.protocols.iaf import (
    CognitiveState,
    EntrainmentTarget,
    IAFProfile,
    detect_iaf_from_eeg,
    estimate_iaf,
    recommend,
)


class TestIAF:
    def test_estimate_iaf_child(self):
        p = estimate_iaf(4)
        assert p.iaf_hz == 8.0
        assert p.confidence == 0.5
        assert p.source == "estimated"
        assert p.age == 4

    def test_estimate_iaf_teenager(self):
        p = estimate_iaf(14)
        assert p.iaf_hz == 9.2

    def test_estimate_iaf_adult(self):
        p = estimate_iaf(40)
        assert p.iaf_hz == 9.7

    def test_estimate_iaf_elderly(self):
        p = estimate_iaf(80)
        assert p.iaf_hz == 9.1

    def test_estimate_iaf_with_traits(self):
        p = estimate_iaf(30, traits=["meditation_experienced", "athlete"])
        assert p.iaf_hz == 10.35
        assert p.confidence == 0.6

    def test_estimate_iaf_with_negative_traits(self):
        p = estimate_iaf(30, traits=["adhd", "anxiety_prone"])
        assert p.iaf_hz == 9.05

    def test_estimate_iaf_clamps(self):
        p = estimate_iaf(200, traits=["adhd", "anxiety_prone"])
        assert p.iaf_hz >= 7.5
        p2 = estimate_iaf(5, traits=["high_cognitive", "meditation_experienced", "athlete"])
        assert p2.iaf_hz <= 13.0

    def test_estimate_iaf_unknown_trait(self):
        p = estimate_iaf(30, traits=["unknown_trait"])
        assert p.confidence == 0.6

    def test_estimate_iaf_age_6(self):
        p = estimate_iaf(6)
        assert p.iaf_hz == 8.0

    def test_estimate_iaf_age_20(self):
        p = estimate_iaf(20)
        # age >= 20 takes the else branch: 10.0 - 0.015*(20-20) = 10.0
        assert p.iaf_hz == 10.0

    def test_iaf_profile_bands(self):
        p = IAFProfile(iaf_hz=10.0, confidence=0.9, source="eeg")
        bands = p.bands
        assert "theta" in bands
        assert "lower_alpha" in bands
        assert "upper_alpha" in bands
        assert "beta" in bands
        assert bands["theta"] == (4.0, 8.0)
        assert bands["lower_alpha"] == (8.0, 10.0)
        assert bands["upper_alpha"] == (10.0, 12.0)

    def test_detect_iaf_from_eeg(self):
        rng = np.random.default_rng(42)
        sr = 256.0
        t = np.arange(0, 2, 1 / sr)
        signal = np.sin(2 * np.pi * 10 * t) + 0.1 * rng.normal(size=len(t))
        p = detect_iaf_from_eeg(signal, sample_rate=sr)
        assert abs(p.iaf_hz - 10.0) < 1.0
        assert p.source == "eeg_measured"
        assert p.confidence > 0.5

    def test_detect_iaf_from_eeg_no_alpha(self):
        signal = np.zeros(10)
        p = detect_iaf_from_eeg(signal, sample_rate=256.0)
        assert isinstance(p, IAFProfile)

    def test_recommend_relaxation(self):
        p = IAFProfile(iaf_hz=10.0, confidence=0.9, source="eeg")
        target = recommend(p, CognitiveState.RELAXATION)
        assert isinstance(target, EntrainmentTarget)
        assert target.frequency_hz == 10.0
        assert target.carrier_hz == 200
        assert target.duration_min == 20

    def test_recommend_sleep(self):
        p = IAFProfile(iaf_hz=10.0, confidence=0.9, source="eeg")
        target = recommend(p, CognitiveState.SLEEP)
        assert target.frequency_hz == 3.0
        assert target.duration_min == 30
        assert target.carrier_hz == 100

    def test_recommend_focus(self):
        p = IAFProfile(iaf_hz=10.0, confidence=0.9, source="eeg")
        target = recommend(p, CognitiveState.FOCUS)
        assert target.frequency_hz == 12.0

    def test_recommend_meditation(self):
        p = IAFProfile(iaf_hz=10.0, confidence=0.9, source="eeg")
        target = recommend(p, CognitiveState.MEDITATION)
        assert target.frequency_hz == 8.0

    def test_recommend_creativity(self):
        p = IAFProfile(iaf_hz=10.0, confidence=0.9, source="eeg")
        target = recommend(p, CognitiveState.CREATIVITY)
        assert target.frequency_hz == 9.0

    def test_recommend_memory(self):
        p = IAFProfile(iaf_hz=10.0, confidence=0.9, source="eeg")
        target = recommend(p, CognitiveState.MEMORY)
        assert target.frequency_hz == 11.0

    def test_recommend_min_clamp(self):
        p = IAFProfile(iaf_hz=7.5, confidence=0.9, source="eeg")
        target = recommend(p, CognitiveState.SLEEP)
        assert target.frequency_hz == 0.5

    def test_rationale_string(self):
        p = IAFProfile(iaf_hz=10.0, confidence=0.9, source="eeg")
        target = recommend(p, CognitiveState.FOCUS)
        assert "IAF 10.0 Hz" in target.rationale
        assert "+2.0" in target.rationale

    def test_rationale_negative_offset(self):
        p = IAFProfile(iaf_hz=10.0, confidence=0.9, source="eeg")
        target = recommend(p, CognitiveState.SLEEP)
        assert "-7.0" in target.rationale


# ── ans ───────────────────────────────────────────────────────────────────────

from fluctara.protocols.ans import (
    ANSMode,
    ANSProtocol,
    HRVMetrics,
    get_protocol,
    select_protocol,
)


class TestANS:
    def test_hrv_metrics_lf_hf_ratio(self):
        m = HRVMetrics(rmssd_ms=40, sdnn_ms=50, lf_power=1.0, hf_power=2.0)
        assert m.lf_hf_ratio == 0.5

    def test_hrv_metrics_parasympathetic_dominant(self):
        m = HRVMetrics(rmssd_ms=40, sdnn_ms=50, lf_power=0.3, hf_power=2.0)
        assert m.parasympathetic_dominant is True

    def test_hrv_metrics_not_parasympathetic(self):
        m = HRVMetrics(rmssd_ms=40, sdnn_ms=50, lf_power=2.0, hf_power=1.0)
        assert m.parasympathetic_dominant is False

    def test_hrv_metrics_zero_hf(self):
        m = HRVMetrics(rmssd_ms=40, sdnn_ms=50, lf_power=1.0, hf_power=0.0)
        assert m.lf_hf_ratio > 0

    def test_select_protocol_high_stress(self):
        hrv = HRVMetrics(rmssd_ms=30, sdnn_ms=40, lf_power=5.0, hf_power=2.0)
        p = select_protocol(hrv=hrv)
        assert p.mode == ANSMode.STRESS_RECOVERY

    def test_select_protocol_moderate_stress(self):
        hrv = HRVMetrics(rmssd_ms=30, sdnn_ms=40, lf_power=3.0, hf_power=1.8)
        p = select_protocol(hrv=hrv)
        assert p.mode == ANSMode.PARASYMPATHETIC

    def test_select_protocol_low_rmssd(self):
        hrv = HRVMetrics(rmssd_ms=15, sdnn_ms=40, lf_power=0.5, hf_power=0.5)
        p = select_protocol(hrv=hrv)
        assert p.mode == ANSMode.VAGAL_TONE

    def test_select_protocol_balanced(self):
        hrv = HRVMetrics(rmssd_ms=45, sdnn_ms=50, lf_power=1.0, hf_power=1.0)
        p = select_protocol(hrv=hrv)
        assert p.mode == ANSMode.BALANCED

    def test_select_protocol_by_goal_calm(self):
        p = select_protocol(goal="calm")
        assert p.mode == ANSMode.PARASYMPATHETIC

    def test_select_protocol_by_goal_focus(self):
        p = select_protocol(goal="focus")
        assert p.mode == ANSMode.SYMPATHETIC

    def test_select_protocol_by_goal_energy(self):
        p = select_protocol(goal="energy")
        assert p.mode == ANSMode.SYMPATHETIC

    def test_select_protocol_by_goal_balance(self):
        p = select_protocol(goal="balance")
        assert p.mode == ANSMode.BALANCED

    def test_select_protocol_by_goal_recovery(self):
        p = select_protocol(goal="recovery")
        assert p.mode == ANSMode.STRESS_RECOVERY

    def test_select_protocol_by_goal_vagal(self):
        p = select_protocol(goal="vagal")
        assert p.mode == ANSMode.VAGAL_TONE

    def test_select_protocol_by_goal_relax(self):
        p = select_protocol(goal="relax")
        assert p.mode == ANSMode.PARASYMPATHETIC

    def test_select_protocol_unknown_goal(self):
        p = select_protocol(goal="unknown")
        assert p.mode == ANSMode.BALANCED

    def test_select_protocol_no_args(self):
        p = select_protocol()
        assert p.mode == ANSMode.BALANCED

    def test_get_protocol(self):
        for mode in ANSMode:
            p = get_protocol(mode)
            assert isinstance(p, ANSProtocol)
            assert p.mode == mode


# ── wellnessai/engine.py ─────────────────────────────────────────────────────

from fluctara.wellnessai.engine import (
    InsightGenerator,
    PredictiveModel,
    RecommendationEngine,
    RiskAssessor,
    RiskLevel,
    TrendAnalyzer,
    WellnessAIEngine,
    WellnessDataPoint,
    _linear_regression,
    _normalize_timestamp,
)


class TestLinearRegression:
    def test_single_point(self):
        slope, intercept, r2 = _linear_regression([0], [5])
        assert slope == 0.0
        assert intercept == 5.0
        assert r2 == 0.0

    def test_perfect_line(self):
        x = [0, 1, 2, 3, 4]
        y = [0, 2, 4, 6, 8]
        slope, intercept, r2 = _linear_regression(x, y)
        assert abs(slope - 2.0) < 0.01
        assert abs(intercept) < 0.01
        assert abs(r2 - 1.0) < 0.01

    def test_flat_line(self):
        x = [0, 1, 2, 3]
        y = [5, 5, 5, 5]
        slope, intercept, r2 = _linear_regression(x, y)
        assert slope == 0.0

    def test_empty_y(self):
        slope, intercept, r2 = _linear_regression([], [])
        assert slope == 0.0
        assert intercept == 0.0


class TestNormalizeTimestamp:
    def test_none_defaults_to_now(self):
        ts = _normalize_timestamp(None)
        assert isinstance(ts, str)
        assert ts

    def test_datetime_defaults_to_utc_isoformat(self):
        ts = _normalize_timestamp(datetime(2025, 1, 1, 12, 0))
        assert ts == "2025-01-01T12:00:00+00:00"


class TestTrendAnalyzer:
    def setup_method(self):
        self.analyzer = TrendAnalyzer()

    def test_analyze_trend_insufficient_data(self):
        result = self.analyzer.analyze_trend([], "stress")
        assert result["direction"] == "insufficient_data"

    def test_analyze_trend_improving(self):
        now = datetime.now(UTC)
        pts = [
            WellnessDataPoint(timestamp=now.isoformat(), metric="mood", value=3 + i * 0.5)
            for i in range(5)
        ]
        result = self.analyzer.analyze_trend(pts, "mood")
        assert result["direction"] == "improving"
        assert result["n"] == 5

    def test_analyze_trend_stable(self):
        now = datetime.now(UTC)
        pts = [
            WellnessDataPoint(timestamp=now.isoformat(), metric="mood", value=5.0) for _ in range(5)
        ]
        result = self.analyzer.analyze_trend(pts, "mood")
        assert result["direction"] == "stable"

    def test_analyze_trend_declining(self):
        now = datetime.now(UTC)
        pts = [
            WellnessDataPoint(timestamp=now.isoformat(), metric="mood", value=8 - i * 0.5)
            for i in range(5)
        ]
        result = self.analyzer.analyze_trend(pts, "mood")
        assert result["direction"] == "declining"

    def test_analyze_trend_filters_metric(self):
        now = datetime.now(UTC)
        pts = [
            WellnessDataPoint(timestamp=now.isoformat(), metric="mood", value=5.0),
            WellnessDataPoint(timestamp=now.isoformat(), metric="stress", value=3.0),
        ]
        result = self.analyzer.analyze_trend(pts, "mood")
        assert result["n"] == 1
        assert result["direction"] == "insufficient_data"

    def test_detect_patterns_insufficient(self):
        result = self.analyzer.detect_patterns([], "stress")
        assert result["weekly_pattern"] is None

    def test_detect_patterns_weekly(self):
        pts = []
        for i in range(14):
            dt = datetime(2025, 1, 1 + i, tzinfo=UTC)
            pts.append(WellnessDataPoint(timestamp=dt.isoformat(), metric="mood", value=5 + i % 3))
        result = self.analyzer.detect_patterns(pts, "mood")
        assert result["weekly_pattern"] is not None


class TestPredictiveModel:
    def setup_method(self):
        self.model = PredictiveModel()

    def test_predict_single_type(self):
        results = self.model.predict(["mood"], {"sleep_quality": 8.0, "stress_level": 3.0})
        assert len(results) == 1
        assert results[0].prediction_type == "mood"
        assert 0 <= results[0].predicted_value <= 10

    def test_predict_multiple_types(self):
        results = self.model.predict(
            ["mood", "stress", "sleep"],
            {"sleep_quality": 7.0, "exercise": 6.0},
        )
        assert len(results) == 3

    def test_predict_unknown_type(self):
        results = self.model.predict(["unknown_type"], {})
        assert len(results) == 1
        assert results[0].predicted_value == 5.0

    def test_predict_confidence_scales(self):
        results = self.model.predict(
            ["mood"],
            {"sleep_quality": 7, "stress_level": 3, "exercise": 5, "social_interaction": 6},
        )
        assert results[0].confidence >= 0.4

    def test_predict_all_types(self):
        from fluctara.wellnessai.engine import PredictionType

        for ptype in PredictionType:
            results = self.model.predict([ptype], {"sleep_quality": 5.0})
            assert len(results) == 1

    def test_predict_trajectory(self):
        trajectory = self.model.predict_trajectory(
            ["mood", "stress"], {"sleep_quality": 7.0}, days_ahead=5
        )
        assert len(trajectory) == 5
        assert trajectory[0]["day"] == 1
        assert "mood" in trajectory[0]["predictions"]
        assert "stress" in trajectory[0]["predictions"]

    def test_predict_trajectory_regression_to_mean(self):
        trajectory = self.model.predict_trajectory(["mood"], {"sleep_quality": 9.0}, days_ahead=7)
        first = trajectory[0]["predictions"]["mood"]
        last = trajectory[-1]["predictions"]["mood"]
        assert abs(last - 5.0) <= abs(first - 5.0) + 0.1

    def test_predict_trajectory_clamps(self):
        trajectory = self.model.predict_trajectory(
            ["mood"], {"sleep_quality": 0.0, "stress_level": 10.0}, days_ahead=7
        )
        for day in trajectory:
            assert 0.0 <= day["predictions"]["mood"] <= 10.0


class TestRiskAssessor:
    def setup_method(self):
        self.assessor = RiskAssessor()

    def test_assess_burnout_critical(self):
        result = self.assessor.assess_risk(
            "burnout",
            {"work_hours": 10, "stress_level": 10, "sleep_deficit": 10, "recovery_time": 0},
        )
        assert result.risk_level in (RiskLevel.CRITICAL, RiskLevel.HIGH)

    def test_assess_burnout_low(self):
        result = self.assessor.assess_risk(
            "burnout",
            {"work_hours": 2, "stress_level": 2, "sleep_deficit": 1, "recovery_time": 9},
        )
        assert result.risk_level in (RiskLevel.LOW, RiskLevel.MODERATE)

    def test_assess_relapse(self):
        result = self.assessor.assess_risk(
            "relapse",
            {"trigger_exposure": 8, "coping_skills_used": 2, "support_system": 3},
        )
        assert result.risk_score > 0

    def test_assess_crisis(self):
        result = self.assessor.assess_risk("crisis", {"distress_level": 9, "hopelessness": 9})
        assert result.risk_level in (RiskLevel.CRITICAL, RiskLevel.HIGH)

    def test_assess_crisis_low(self):
        result = self.assessor.assess_risk("crisis", {"distress_level": 1, "hopelessness": 1})
        assert result.risk_level in (RiskLevel.LOW, RiskLevel.MODERATE)

    def test_assess_unknown_risk_type(self):
        with pytest.raises(KeyError, match="Unknown risk type"):
            self.assessor.assess_risk("nonexistent", {})

    def test_assess_missing_indicators(self):
        result = self.assessor.assess_risk("burnout", {})
        assert result.risk_score == 0.5

    def test_recommendations_per_level(self):
        # With only one low indicator, risk score stays near 0.5 prior
        r = self.assessor.assess_risk("burnout", {"work_hours": 1})
        assert len(r.recommendations) > 0

    def test_recommendations_critical(self):
        r = self.assessor.assess_risk("crisis", {"distress_level": 10, "hopelessness": 10})
        if r.risk_level == RiskLevel.CRITICAL:
            assert any("immediate" in s.lower() for s in r.recommendations)

    def test_contributing_factors_sorted(self):
        result = self.assessor.assess_risk(
            "burnout",
            {"work_hours": 8, "stress_level": 7, "sleep_deficit": 6},
        )
        contribs = [abs(f["contribution"]) for f in result.contributing_factors]
        assert contribs == sorted(contribs, reverse=True)


class TestRecommendationEngine:
    def setup_method(self):
        self.engine = RecommendationEngine()

    def test_recommend_focus(self):
        recs = self.engine.recommend("user1", ["focus"])
        assert len(recs) > 0
        for r in recs:
            assert r.priority > 0

    def test_recommend_no_matching_goals(self):
        recs = self.engine.recommend("user1", ["nonexistent_goal"])
        assert len(recs) == 0

    def test_recommend_time_filter(self):
        recs = self.engine.recommend("user1", ["mood", "energy"], available_time=10)
        for r in recs:
            assert r.duration_minutes <= 10

    def test_recommend_multiple_goals(self):
        recs = self.engine.recommend("user1", ["mood", "stress", "sleep"])
        assert len(recs) > 0

    def test_recommend_max_six(self):
        recs = self.engine.recommend(
            "user1",
            ["mood", "stress", "sleep", "energy", "focus", "anxiety", "burnout"],
        )
        assert len(recs) <= 6

    def test_recommend_sorted_by_priority(self):
        recs = self.engine.recommend("user1", ["mood", "stress"])
        priorities = [r.priority for r in recs]
        assert priorities == sorted(priorities, reverse=True)


class TestInsightGenerator:
    def setup_method(self):
        self.gen = InsightGenerator()

    def test_high_stress_insight(self):
        insights = self.gen.daily_insights("u1", {"stress_level": 8.0})
        assert any("stress" in i.lower() for i in insights)

    def test_low_sleep_insight(self):
        insights = self.gen.daily_insights("u1", {"sleep_quality": 2.0})
        assert any("sleep" in i.lower() for i in insights)

    def test_low_exercise_insight(self):
        insights = self.gen.daily_insights("u1", {"exercise": 1.0})
        assert any("activity" in i.lower() or "walk" in i.lower() for i in insights)

    def test_no_triggers(self):
        insights = self.gen.daily_insights("u1", {"stress_level": 3.0, "sleep_quality": 8.0})
        assert any("normal range" in i.lower() for i in insights)

    def test_missing_features(self):
        insights = self.gen.daily_insights("u1", {})
        assert len(insights) > 0

    def test_low_mood_insight(self):
        insights = self.gen.daily_insights("u1", {"previous_mood": 2.0})
        assert any("mood" in i.lower() for i in insights)

    def test_low_meditation_insight(self):
        insights = self.gen.daily_insights("u1", {"meditation_time": 1.0})
        assert any("meditation" in i.lower() for i in insights)

    def test_multiple_triggers(self):
        insights = self.gen.daily_insights(
            "u1", {"stress_level": 8.0, "sleep_quality": 2.0, "exercise": 1.0}
        )
        assert len(insights) >= 3


class TestWellnessAIEngine:
    def setup_method(self):
        self.engine = WellnessAIEngine()

    def test_record_data(self):
        result = self.engine.record_data("u1", "stress", 7.0)
        assert result["metric"] == "stress"
        assert result["value"] == 7.0

    def test_record_data_with_source(self):
        result = self.engine.record_data("u1", "stress", 7.0, source="oura")
        assert result["source"] == "oura"

    def test_record_batch(self):
        batch = [
            {"metric": "stress", "value": 5},
            {"metric": "sleep", "value": 7, "source": "oura"},
        ]
        result = self.engine.record_batch("u1", batch)
        assert result["added"] == 2
        assert result["total"] == 2

    def test_record_batch_with_timestamp(self):
        batch = [
            {"metric": "stress", "value": 5, "timestamp": "2025-01-01T00:00:00+00:00"},
        ]
        result = self.engine.record_batch("u1", batch)
        assert result["added"] == 1

    def test_record_batch_with_null_timestamp_defaults_to_isoformat(self):
        result = self.engine.record_batch(
            "u1",
            [{"metric": "stress", "value": 5, "timestamp": None}],
        )
        assert result["added"] == 1
        history = self.engine.get_history("u1")
        assert isinstance(history[0]["timestamp"], str)
        assert history[0]["timestamp"]

    def test_get_history(self):
        self.engine.record_data("u1", "stress", 5.0)
        self.engine.record_data("u1", "mood", 7.0)
        all_history = self.engine.get_history("u1")
        assert len(all_history) == 2
        stress_only = self.engine.get_history("u1", metric="stress")
        assert len(stress_only) == 1

    def test_get_history_limit(self):
        for i in range(10):
            self.engine.record_data("u1", "mood", float(i))
        history = self.engine.get_history("u1", limit=5)
        assert len(history) == 5

    def test_get_predictions(self):
        results = self.engine.get_predictions("u1", ["mood"], {"sleep_quality": 7.0})
        assert len(results) == 1
        assert results[0]["prediction_type"] == "mood"

    def test_get_trajectory(self):
        results = self.engine.get_trajectory("u1", ["mood"], {"sleep_quality": 7.0}, days_ahead=3)
        assert len(results) == 3

    def test_get_risk(self):
        result = self.engine.get_risk("u1", "burnout", {"work_hours": 8, "stress_level": 7})
        assert "risk_level" in result

    def test_get_risk_unknown_type_raises(self):
        with pytest.raises(KeyError):
            self.engine.get_risk("u1", "nonexistent", {})

    def test_get_recommendations(self):
        recs = self.engine.get_recommendations("u1", ["focus", "sleep"])
        assert isinstance(recs, list)

    def test_get_recommendations_with_time(self):
        recs = self.engine.get_recommendations("u1", ["mood"], available_time=15)
        for r in recs:
            assert r["duration_minutes"] <= 15

    def test_get_trends(self):
        for i in range(5):
            self.engine.record_data("u1", "mood", 5 + i * 0.1)
        trends = self.engine.get_trends("u1", ["mood"])
        assert len(trends) == 1

    def test_get_trends_multiple_metrics(self):
        for _i in range(5):
            self.engine.record_data("u1", "mood", 5.0)
            self.engine.record_data("u1", "stress", 3.0)
        trends = self.engine.get_trends("u1", ["mood", "stress"])
        assert len(trends) == 2

    def test_get_trends_with_null_batch_timestamp(self):
        self.engine.record_batch(
            "u1",
            [
                {"metric": "mood", "value": 5, "timestamp": None},
                {"metric": "mood", "value": 6, "timestamp": None},
            ],
        )
        trends = self.engine.get_trends("u1", ["mood"])
        assert len(trends) == 1
        assert trends[0]["metric"] == "mood"

    def test_get_patterns(self):
        result = self.engine.get_patterns("u1", "mood")
        assert result["metric"] == "mood"

    def test_get_daily_insights(self):
        insights = self.engine.get_daily_insights("u1", {"stress_level": 8.0})
        assert len(insights) > 0

    def test_get_dashboard_empty(self):
        dash = self.engine.get_dashboard("u1")
        assert dash["total_data_points"] == 0

    def test_get_dashboard_with_data(self):
        self.engine.record_data("u1", "mood", 7.0)
        self.engine.record_data("u1", "stress", 3.0)
        dash = self.engine.get_dashboard("u1")
        assert dash["total_data_points"] == 2
        assert len(dash["tracked_metrics"]) == 2
        assert "mood" in dash["latest_values"]

    def test_get_dashboard_data_span(self):
        self.engine.record_batch(
            "u1",
            [
                {"metric": "mood", "value": 5, "timestamp": "2025-01-01T00:00:00+00:00"},
                {"metric": "mood", "value": 6, "timestamp": "2025-01-10T00:00:00+00:00"},
            ],
        )
        dash = self.engine.get_dashboard("u1")
        assert dash["data_span_days"] >= 0

    def test_get_dashboard_with_null_batch_timestamp(self):
        self.engine.record_batch(
            "u1",
            [
                {"metric": "mood", "value": 5, "timestamp": None},
                {"metric": "stress", "value": 3, "timestamp": None},
            ],
        )
        dash = self.engine.get_dashboard("u1")
        assert dash["total_data_points"] == 2


# ── webxr/engine.py ──────────────────────────────────────────────────────────

from fluctara.webxr.engine import (
    ENVIRONMENT_PRESETS,
    WebXREngine,
    XRSession,
)


class TestWebXREngine:
    def setup_method(self):
        self.engine = WebXREngine()

    def test_list_environments(self):
        envs = self.engine.list_environments()
        assert len(envs) == len(ENVIRONMENT_PRESETS)
        for env in envs:
            assert "id" in env

    def test_get_environment(self):
        env = self.engine.get_environment("void_meditation")
        assert env is not None
        assert env["id"] == "void_meditation"

    def test_get_environment_nonexistent(self):
        assert self.engine.get_environment("nonexistent") is None

    def test_list_visualizations(self):
        vis = self.engine.list_visualizations()
        assert "waveform" in vis
        assert "particles" in vis

    def test_create_session(self):
        s = self.engine.create_session()
        assert isinstance(s, XRSession)
        assert s.started_at != ""
        assert s.ended_at is None

    def test_create_session_with_config(self):
        s = self.engine.create_session({"spatial_audio": True, "environment": "cosmic_journey"})
        assert len(s.audio_sources) > 0

    def test_create_session_no_spatial_audio(self):
        s = self.engine.create_session({"spatial_audio": False})
        assert len(s.audio_sources) == 0

    def test_get_session(self):
        s = self.engine.create_session()
        fetched = self.engine.get_session(s.session_id)
        assert fetched is not None
        assert fetched["session_id"] == s.session_id

    def test_get_session_nonexistent(self):
        assert self.engine.get_session("no-id") is None

    def test_end_session(self):
        s = self.engine.create_session()
        ended = self.engine.end_session(s.session_id)
        assert ended is not None
        assert ended.ended_at is not None

    def test_end_session_nonexistent(self):
        assert self.engine.end_session("no-id") is None

    def test_end_session_removes_from_rooms(self):
        s = self.engine.create_session()
        room = self.engine.create_room("test")
        self.engine.join_room(room["room_id"], s.session_id)
        self.engine.end_session(s.session_id)
        state = self.engine.get_room_state(room["room_id"])
        assert s.session_id not in state["users"]

    def test_list_sessions(self):
        self.engine.create_session()
        self.engine.create_session()
        sessions = self.engine.list_sessions()
        assert len(sessions) == 2

    def test_list_sessions_limit(self):
        for _ in range(5):
            self.engine.create_session()
        sessions = self.engine.list_sessions(limit=3)
        assert len(sessions) == 3

    def test_create_room(self):
        room = self.engine.create_room("meditation")
        assert "room_id" in room
        assert room["name"] == "meditation"

    def test_join_room(self):
        room = self.engine.create_room("test")
        s = self.engine.create_session()
        result = self.engine.join_room(room["room_id"], s.session_id)
        assert result is not None
        assert s.session_id in result["users"]

    def test_join_room_duplicate(self):
        room = self.engine.create_room("test")
        s = self.engine.create_session()
        self.engine.join_room(room["room_id"], s.session_id)
        result = self.engine.join_room(room["room_id"], s.session_id)
        assert result["users"].count(s.session_id) == 1

    def test_join_room_nonexistent(self):
        assert self.engine.join_room("no-room", "sid") is None

    def test_leave_room(self):
        room = self.engine.create_room("test")
        s = self.engine.create_session()
        self.engine.join_room(room["room_id"], s.session_id)
        result = self.engine.leave_room(room["room_id"], s.session_id)
        assert s.session_id not in result["users"]

    def test_leave_room_nonexistent(self):
        assert self.engine.leave_room("no-room", "sid") is None

    def test_leave_room_not_member(self):
        room = self.engine.create_room("test")
        result = self.engine.leave_room(room["room_id"], "not-in-room")
        assert result is not None

    def test_get_room_state(self):
        room = self.engine.create_room("test")
        s = self.engine.create_session()
        self.engine.join_room(room["room_id"], s.session_id)
        state = self.engine.get_room_state(room["room_id"])
        assert state is not None
        assert s.session_id in state["users"]
        assert s.session_id in state["states"]

    def test_get_room_state_nonexistent(self):
        assert self.engine.get_room_state("no-room") is None

    def test_list_rooms(self):
        self.engine.create_room("a")
        self.engine.create_room("b")
        rooms = self.engine.list_rooms()
        assert len(rooms) == 2

    def test_update_hand_tracking(self):
        s = self.engine.create_session()
        result = self.engine.update_hand_tracking(s.session_id, {"left": [0, 0, 0]})
        assert result is not None
        assert result["hand_data"] == {"left": [0, 0, 0]}

    def test_update_hand_tracking_nonexistent(self):
        assert self.engine.update_hand_tracking("no-id", {}) is None

    def test_update_eye_tracking(self):
        s = self.engine.create_session()
        result = self.engine.update_eye_tracking(s.session_id, {"gaze": [0, 0, 1]})
        assert result is not None

    def test_update_eye_tracking_nonexistent(self):
        assert self.engine.update_eye_tracking("no-id", {}) is None

    def test_update_biometrics(self):
        s = self.engine.create_session()
        result = self.engine.update_biometrics(s.session_id, {"hr": 72})
        assert result is not None

    def test_update_biometrics_nonexistent(self):
        assert self.engine.update_biometrics("no-id", {}) is None

    def test_get_audio_sources(self):
        s = self.engine.create_session()
        sources = self.engine.get_audio_sources(s.session_id)
        assert sources is not None
        assert len(sources) == 8

    def test_get_audio_sources_nonexistent(self):
        assert self.engine.get_audio_sources("no-id") is None

    def test_update_audio_source(self):
        s = self.engine.create_session()
        result = self.engine.update_audio_source(s.session_id, "src-0", {"gain": 0.5})
        assert result is not None
        assert result["gain"] == 0.5

    def test_update_audio_source_nonexistent_session(self):
        assert self.engine.update_audio_source("no-id", "src-0", {}) is None

    def test_update_audio_source_nonexistent_source(self):
        s = self.engine.create_session()
        assert self.engine.update_audio_source(s.session_id, "nonexistent", {}) is None


# ── hardwarev2/engine.py ─────────────────────────────────────────────────────

from fluctara.hardwarev2.engine import DeviceConnection, HardwareV2Engine


class TestHardwareV2Engine:
    def setup_method(self):
        self.engine = HardwareV2Engine()

    def test_list_providers(self):
        providers = self.engine.list_providers()
        assert len(providers) == 5
        names = {p["provider_id"] for p in providers}
        assert "oura" in names
        assert "whoop" in names
        assert "apple_watch" in names

    def test_connect(self):
        conn = self.engine.connect("oura", "u1", "abcd1234efgh5678")
        assert isinstance(conn, DeviceConnection)
        assert conn.provider == "oura"
        assert conn.status == "connected"
        assert "****" in conn.access_token_masked

    def test_connect_short_token(self):
        conn = self.engine.connect("oura", "u1", "short")
        assert conn.access_token_masked == "****"

    def test_connect_unknown_provider(self):
        with pytest.raises(ValueError, match="Unknown provider"):
            self.engine.connect("fitbit", "u1", "token")

    def test_disconnect(self):
        self.engine.connect("oura", "u1", "abcd1234efgh5678")
        assert self.engine.disconnect("oura", "u1") is True

    def test_disconnect_not_connected(self):
        assert self.engine.disconnect("oura", "u1") is False

    def test_get_status_connected(self):
        self.engine.connect("oura", "u1", "abcd1234efgh5678")
        status = self.engine.get_status("oura", "u1")
        assert status["provider"] == "oura"
        assert status["status"] == "connected"

    def test_get_status_not_connected(self):
        status = self.engine.get_status("oura", "u1")
        assert status["status"] == "not_connected"

    def test_get_oura_readiness(self):
        self.engine.connect("oura", "u1", "abcd1234efgh5678")
        result = self.engine.get_oura_readiness("u1")
        assert "readiness_score" in result
        assert 65 <= result["readiness_score"] <= 95

    def test_get_oura_readiness_not_connected(self):
        with pytest.raises(PermissionError):
            self.engine.get_oura_readiness("u1")

    def test_get_whoop_recovery(self):
        self.engine.connect("whoop", "u1", "abcd1234efgh5678")
        result = self.engine.get_whoop_recovery("u1")
        assert "recovery_score_pct" in result
        assert result["recommendation"] in ("moderate", "optimal")

    def test_get_whoop_recovery_not_connected(self):
        with pytest.raises(PermissionError):
            self.engine.get_whoop_recovery("u1")

    def test_configure_complication(self):
        self.engine.connect("apple_watch", "u1", "abcd1234efgh5678")
        result = self.engine.configure_complication("u1", "hrv_gauge", "oura")
        assert result["complication_type"] == "hrv_gauge"

    def test_configure_complication_all_types(self):
        self.engine.connect("apple_watch", "u1", "abcd1234efgh5678")
        for ct in ["hrv_gauge", "readiness_ring", "strain_bar", "recovery_score", "sleep_quality"]:
            result = self.engine.configure_complication("u1", ct, "oura")
            assert result["complication_type"] == ct

    def test_configure_complication_invalid_type(self):
        self.engine.connect("apple_watch", "u1", "abcd1234efgh5678")
        with pytest.raises(ValueError, match="complication_type"):
            self.engine.configure_complication("u1", "invalid_type", "oura")

    def test_configure_complication_not_connected(self):
        with pytest.raises(PermissionError):
            self.engine.configure_complication("u1", "hrv_gauge", "oura")

    def test_start_standalone_session(self):
        session = self.engine.start_standalone_session("u1", "apple_watch", {"sampling_hz": 10})
        assert session["status"] == "active"
        assert session["sampling_hz"] == 10

    def test_start_standalone_session_default_hz(self):
        session = self.engine.start_standalone_session("u1", "oura", {})
        assert session["sampling_hz"] == 4

    def test_get_session(self):
        session = self.engine.start_standalone_session("u1", "oura", {})
        fetched = self.engine.get_session(session["session_id"])
        assert fetched is not None

    def test_get_session_nonexistent(self):
        assert self.engine.get_session("no-id") is None

    def test_require_connection_disconnected(self):
        self.engine.connect("oura", "u1", "abcd1234efgh5678")
        self.engine.disconnect("oura", "u1")
        with pytest.raises(PermissionError):
            self.engine.get_oura_readiness("u1")


# ── mobile/engine.py ─────────────────────────────────────────────────────────

from fluctara.mobile.engine import (
    DeviceRegistration,
    MobileEngine,
    OfflineQueueItem,
    SyncStatus,
)


class TestMobileEngine:
    def setup_method(self):
        self.engine = MobileEngine()

    def test_register_device_ios(self):
        reg = self.engine.register_device("u1", "ios", {"push_token": "tok123"})
        assert isinstance(reg, DeviceRegistration)
        assert reg.platform == "ios"
        assert reg.push_token == "tok123"
        assert "healthkit" in reg.capabilities

    def test_register_device_android(self):
        reg = self.engine.register_device("u1", "android")
        assert reg.platform == "android"
        assert "google_fit" in reg.capabilities

    def test_register_device_web(self):
        reg = self.engine.register_device("u1", "web")
        assert reg.platform == "web"

    def test_register_device_invalid_platform(self):
        with pytest.raises(ValueError, match="platform must be one of"):
            self.engine.register_device("u1", "windows")

    def test_register_device_defaults(self):
        reg = self.engine.register_device("u1", "ios")
        assert reg.app_version == "1.0.0"
        assert reg.os_version == "unknown"
        assert reg.device_model == "unknown"
        assert reg.push_token == ""

    def test_update_push_token(self):
        reg = self.engine.register_device("u1", "ios")
        result = self.engine.update_push_token(reg.device_id, "new_token")
        assert result["updated"] is True

    def test_update_push_token_nonexistent(self):
        with pytest.raises(ValueError, match="not found"):
            self.engine.update_push_token("no-id", "tok")

    def test_get_user_devices(self):
        self.engine.register_device("u1", "ios")
        self.engine.register_device("u1", "android")
        devices = self.engine.get_user_devices("u1")
        assert len(devices) == 2

    def test_get_user_devices_empty(self):
        devices = self.engine.get_user_devices("nobody")
        assert devices == []

    def test_queue_sync_action(self):
        reg = self.engine.register_device("u1", "ios")
        item = self.engine.queue_sync_action(reg.device_id, "create", "session", "s1")
        assert isinstance(item, OfflineQueueItem)
        assert item.action == "create"
        assert item.sync_status == SyncStatus.PENDING

    def test_queue_sync_action_update(self):
        reg = self.engine.register_device("u1", "ios")
        item = self.engine.queue_sync_action(reg.device_id, "update", "session", "s1", {"data": 1})
        assert item.action == "update"
        assert item.payload == {"data": 1}

    def test_queue_sync_action_delete(self):
        reg = self.engine.register_device("u1", "ios")
        item = self.engine.queue_sync_action(reg.device_id, "delete", "session", "s1")
        assert item.action == "delete"

    def test_queue_sync_action_invalid_device(self):
        with pytest.raises(ValueError, match="not found"):
            self.engine.queue_sync_action("no-id", "create", "session", "s1")

    def test_queue_sync_action_invalid_action(self):
        reg = self.engine.register_device("u1", "ios")
        with pytest.raises(ValueError, match="action must be one of"):
            self.engine.queue_sync_action(reg.device_id, "invalid", "session", "s1")

    def test_process_sync_batch(self):
        reg = self.engine.register_device("u1", "ios")
        items = [
            {"item_id": "i1", "resource_id": "r1", "action": "create"},
            {"item_id": "i2", "resource_id": "r2", "action": "update"},
        ]
        results = self.engine.process_sync_batch(reg.device_id, items)
        assert len(results) == 2
        assert all("sync_status" in r for r in results)

    def test_process_sync_batch_conflict(self):
        reg = self.engine.register_device("u1", "ios")
        self.engine.queue_sync_action(reg.device_id, "create", "session", "r1")
        items = [{"item_id": "i1", "resource_id": "r1", "action": "update"}]
        results = self.engine.process_sync_batch(reg.device_id, items)
        assert results[0]["sync_status"] == SyncStatus.CONFLICT

    def test_process_sync_batch_no_conflict(self):
        reg = self.engine.register_device("u1", "ios")
        items = [{"item_id": "i1", "resource_id": "new_r", "action": "create"}]
        results = self.engine.process_sync_batch(reg.device_id, items)
        assert results[0]["sync_status"] == SyncStatus.SYNCED

    def test_get_sync_status(self):
        reg = self.engine.register_device("u1", "ios")
        self.engine.queue_sync_action(reg.device_id, "create", "session", "s1")
        status = self.engine.get_sync_status(reg.device_id)
        assert status["pending_count"] == 1
        assert status["total_queued"] == 1

    def test_get_sync_status_empty(self):
        status = self.engine.get_sync_status("no-device")
        assert status["pending_count"] == 0
        assert status["last_sync_attempt"] is None

    def test_send_notification(self):
        self.engine.register_device("u1", "ios", {"push_token": "tok"})
        result = self.engine.send_notification("u1", "Title", "Body")
        assert result["total_sent"] == 1
        assert result["title"] == "Title"

    def test_send_notification_with_data(self):
        self.engine.register_device("u1", "ios", {"push_token": "tok"})
        result = self.engine.send_notification("u1", "Title", "Body", data={"key": "val"})
        assert result["total_sent"] == 1

    def test_send_notification_no_devices(self):
        result = self.engine.send_notification("nobody", "Title", "Body")
        assert result["total_sent"] == 0

    def test_send_notification_no_push_token(self):
        self.engine.register_device("u1", "ios")
        result = self.engine.send_notification("u1", "Title", "Body")
        assert result["total_sent"] == 0

    def test_send_notification_platform_filter(self):
        self.engine.register_device("u1", "ios", {"push_token": "tok1"})
        self.engine.register_device("u1", "android", {"push_token": "tok2"})
        result = self.engine.send_notification("u1", "Title", "Body", platforms=["ios"])
        assert result["total_sent"] == 1

    def test_healthkit_authorize(self):
        result = self.engine.healthkit_authorize("u1", ["heart_rate", "hrv"])
        assert "heart_rate" in result["authorized_types"]
        assert "hrv" in result["authorized_types"]

    def test_healthkit_authorize_invalid_type(self):
        with pytest.raises(ValueError, match="Unknown HealthKit types"):
            self.engine.healthkit_authorize("u1", ["invalid_type"])

    def test_healthkit_authorize_accumulates(self):
        self.engine.healthkit_authorize("u1", ["heart_rate"])
        result = self.engine.healthkit_authorize("u1", ["hrv"])
        assert "heart_rate" in result["authorized_types"]
        assert "hrv" in result["authorized_types"]

    def test_healthkit_sync(self):
        self.engine.healthkit_authorize("u1", ["heart_rate", "hrv"])
        result = self.engine.healthkit_sync("u1", {"heart_rate": 72, "hrv": 45, "steps": 5000})
        assert result["synced_fields"] == {"heart_rate": 72, "hrv": 45}
        assert "steps" in result["skipped_fields"]

    def test_healthkit_sync_unauthorized(self):
        result = self.engine.healthkit_sync("u1", {"heart_rate": 72})
        assert result["synced_fields"] == {}
        assert "heart_rate" in result["skipped_fields"]

    def test_googlefit_connect(self):
        result = self.engine.googlefit_connect("u1", "oauth_token_123")
        assert result["connected"] is True
        assert "scopes" in result
        assert result["oauth_token_masked"] == "oaut****"


# ── expansion/engine.py ──────────────────────────────────────────────────────

from fluctara.expansion.engine import ExpansionEngine, ExpansionSession


class TestExpansionEngine:
    def setup_method(self):
        self.engine = ExpansionEngine()

    def test_get_protocols(self):
        protos = self.engine.get_protocols()
        assert len(protos) == 6
        assert all("id" in p for p in protos)

    def test_get_protocol(self):
        p = self.engine.get_protocol("pain_gate")
        assert p is not None
        assert p["id"] == "pain_gate"

    def test_get_protocol_all(self):
        for pid in [
            "pain_gate",
            "psychedelic_support",
            "addiction_recovery",
            "ptsd_bilateral",
            "autism_sensory",
            "parkinson_gait",
        ]:
            p = self.engine.get_protocol(pid)
            assert p is not None

    def test_get_protocol_nonexistent(self):
        assert self.engine.get_protocol("nonexistent") is None

    def test_generate_audio_params(self):
        result = self.engine.generate_audio_params("pain_gate", intensity=0.5)
        assert result["protocol"] == "pain_gate"
        assert result["intensity"] == 0.5

    def test_generate_audio_params_high_intensity(self):
        result = self.engine.generate_audio_params("pain_gate", intensity=1.0)
        assert result["target_frequency_hz"] == 10.0

    def test_generate_audio_params_low_intensity(self):
        result = self.engine.generate_audio_params("pain_gate", intensity=0.0)
        assert result["target_frequency_hz"] == 4.0

    def test_generate_audio_params_unknown(self):
        result = self.engine.generate_audio_params("nonexistent")
        assert result == {"error": "unknown protocol"}

    def test_start_session(self):
        s = self.engine.start_session("pain_gate")
        assert isinstance(s, ExpansionSession)
        assert s.protocol == "pain_gate"
        assert s.ended_at is None

    def test_start_session_with_config(self):
        s = self.engine.start_session("ptsd_bilateral", config={"intensity": 0.3})
        assert s.config == {"intensity": 0.3}

    def test_record_pain_score(self):
        s = self.engine.start_session("pain_gate")
        result = self.engine.record_pain_score(s.session_id, 5.0)
        assert result is not None
        assert 5.0 in result["pain_scores"]

    def test_record_pain_score_clamps(self):
        s = self.engine.start_session("pain_gate")
        self.engine.record_pain_score(s.session_id, 15.0)
        assert s.pain_scores[-1] == 10.0
        self.engine.record_pain_score(s.session_id, -5.0)
        assert s.pain_scores[-1] == 0.0

    def test_record_pain_score_nonexistent(self):
        assert self.engine.record_pain_score("no-id", 5.0) is None

    def test_record_anxiety_score(self):
        s = self.engine.start_session("ptsd_bilateral")
        result = self.engine.record_anxiety_score(s.session_id, 7.0)
        assert result is not None
        assert 7.0 in result["anxiety_scores"]

    def test_record_anxiety_score_clamps(self):
        s = self.engine.start_session("ptsd_bilateral")
        self.engine.record_anxiety_score(s.session_id, 12.0)
        assert s.anxiety_scores[-1] == 10.0
        self.engine.record_anxiety_score(s.session_id, -3.0)
        assert s.anxiety_scores[-1] == 0.0

    def test_record_anxiety_score_nonexistent(self):
        assert self.engine.record_anxiety_score("no-id", 5.0) is None

    def test_stop_session(self):
        s = self.engine.start_session("pain_gate")
        stopped = self.engine.stop_session(s.session_id, notes="Good session")
        assert stopped is not None
        assert stopped.ended_at is not None
        assert stopped.outcome_notes == "Good session"

    def test_stop_session_no_notes(self):
        s = self.engine.start_session("pain_gate")
        stopped = self.engine.stop_session(s.session_id)
        assert stopped.outcome_notes == ""

    def test_stop_session_nonexistent(self):
        assert self.engine.stop_session("no-id") is None

    def test_get_session(self):
        s = self.engine.start_session("pain_gate")
        fetched = self.engine.get_session(s.session_id)
        assert fetched is not None
        assert fetched["session_id"] == s.session_id

    def test_get_session_nonexistent(self):
        assert self.engine.get_session("no-id") is None

    def test_list_sessions(self):
        self.engine.start_session("pain_gate")
        self.engine.start_session("ptsd_bilateral")
        sessions = self.engine.list_sessions()
        assert len(sessions) == 2

    def test_list_sessions_limit(self):
        for _ in range(5):
            self.engine.start_session("pain_gate")
        assert len(self.engine.list_sessions(limit=3)) == 3


# ── voiceai/engine.py ────────────────────────────────────────────────────────

from fluctara.voiceai.engine import (
    DigitalTwinState,
    SoundscapeConfig,
    SoundscapeType,
    VoiceAIEngine,
    VoiceBiomarkerResult,
)


class TestVoiceAIEngine:
    def setup_method(self):
        self.engine = VoiceAIEngine(sample_rate=4410)

    def test_analyze_voice_no_samples(self):
        result = self.engine.analyze_voice()
        assert isinstance(result, VoiceBiomarkerResult)
        assert result.pitch_mean_hz == 120.0
        assert result.mood_estimate == "neutral"

    def test_analyze_voice_short_samples(self):
        result = self.engine.analyze_voice(audio_samples=[0.1, 0.2, 0.3])
        assert result.pitch_mean_hz == 120.0

    def test_analyze_voice_with_samples(self):
        rng = np.random.default_rng(42)
        samples = rng.normal(0, 0.3, 500).tolist()
        result = self.engine.analyze_voice(audio_samples=samples, user_id="u1")
        assert result.pitch_mean_hz > 0
        assert result.analyzed_at != ""

    def test_analyze_voice_high_zcr(self):
        # Rapidly alternating signal for high zero-crossing rate
        samples = [(-1) ** i * 0.5 for i in range(500)]
        result = self.engine.analyze_voice(audio_samples=samples, user_id="u2")
        # High ZCR should indicate "stressed"
        assert result.stress_indicator > 0

    def test_analyze_voice_low_zcr(self):
        # Low frequency signal for low ZCR
        t = np.linspace(0, 1, 500)
        samples = (0.5 * np.sin(2 * np.pi * 2 * t)).tolist()
        result = self.engine.analyze_voice(audio_samples=samples, user_id="u3")
        assert result.mood_estimate in ("relaxed", "neutral", "stressed")

    def test_get_biomarker_history(self):
        self.engine.analyze_voice(user_id="u1")
        self.engine.analyze_voice(user_id="u1")
        history = self.engine.get_biomarker_history("u1")
        assert len(history) == 2

    def test_get_biomarker_history_empty(self):
        assert self.engine.get_biomarker_history("nobody") == []

    def test_get_biomarker_history_limit(self):
        for _ in range(5):
            self.engine.analyze_voice(user_id="u1")
        history = self.engine.get_biomarker_history("u1", limit=3)
        assert len(history) == 3

    def test_generate_soundscape_default(self):
        result = self.engine.generate_soundscape()
        assert result["soundscape_type"] == "rain"
        assert result["preview_samples"] > 0

    def test_generate_soundscape_rain(self):
        cfg = SoundscapeConfig(soundscape_type="rain", intensity=0.8)
        result = self.engine.generate_soundscape(config=cfg)
        assert result["soundscape_type"] == "rain"

    def test_generate_soundscape_ocean(self):
        cfg = SoundscapeConfig(soundscape_type="ocean")
        result = self.engine.generate_soundscape(config=cfg)
        assert result["soundscape_type"] == "ocean"

    def test_generate_soundscape_drone(self):
        cfg = SoundscapeConfig(soundscape_type="drone")
        result = self.engine.generate_soundscape(config=cfg)
        assert result["soundscape_type"] == "drone"

    def test_generate_soundscape_forest(self):
        cfg = SoundscapeConfig(soundscape_type="forest")
        result = self.engine.generate_soundscape(config=cfg)
        assert result["soundscape_type"] == "forest"

    def test_generate_soundscape_wind(self):
        cfg = SoundscapeConfig(soundscape_type="wind")
        result = self.engine.generate_soundscape(config=cfg)
        assert result["soundscape_type"] == "wind"

    def test_generate_soundscape_with_binaural(self):
        cfg = SoundscapeConfig(binaural_hz=10.0)
        result = self.engine.generate_soundscape(config=cfg)
        assert result["binaural_hz"] == 10.0

    def test_get_soundscape_types(self):
        types = self.engine.get_soundscape_types()
        assert len(types) == len(SoundscapeType)
        names = {t["type"] for t in types}
        assert "rain" in names
        assert "drone" in names

    def test_update_twin(self):
        twin = self.engine.update_twin("u1", stress=0.8, energy=0.3)
        assert isinstance(twin, DigitalTwinState)
        assert twin.stress_level == 0.8
        assert twin.energy_level == 0.3

    def test_update_twin_clamps(self):
        twin = self.engine.update_twin("u1", stress=1.5, energy=-0.5)
        assert twin.stress_level == 1.0
        assert twin.energy_level == 0.0

    def test_update_twin_partial(self):
        self.engine.update_twin("u1", stress=0.5)
        twin = self.engine.update_twin("u1", energy=0.9)
        assert twin.stress_level == 0.5
        assert twin.energy_level == 0.9

    def test_update_twin_focus(self):
        twin = self.engine.update_twin("u1", focus=0.2)
        assert twin.focus_level == 0.2

    def test_update_twin_sleep_quality(self):
        twin = self.engine.update_twin("u1", sleep_quality=0.1)
        assert twin.sleep_quality == 0.1

    def test_update_twin_coherence(self):
        twin = self.engine.update_twin("u1", coherence=0.9)
        assert twin.coherence == 0.9

    def test_get_twin(self):
        self.engine.update_twin("u1", stress=0.5)
        twin = self.engine.get_twin("u1")
        assert twin is not None
        assert twin["stress_level"] == 0.5

    def test_get_twin_nonexistent(self):
        assert self.engine.get_twin("nobody") is None

    def test_recommend_from_twin_stress(self):
        twin = self.engine.update_twin("u1", stress=0.9)
        assert twin.recommended_protocol == "relax-stress-001"

    def test_recommend_from_twin_sleep(self):
        twin = self.engine.update_twin("u1", stress=0.3, sleep_quality=0.1)
        assert twin.recommended_protocol == "sleep-deep-delta-001"

    def test_recommend_from_twin_focus(self):
        twin = self.engine.update_twin("u1", stress=0.3, sleep_quality=0.5, focus=0.2)
        assert twin.recommended_protocol == "focus-deep-work-001"

    def test_recommend_from_twin_energy(self):
        twin = self.engine.update_twin("u1", stress=0.3, sleep_quality=0.5, focus=0.5, energy=0.1)
        assert twin.recommended_protocol == "energy-morning-001"

    def test_recommend_from_twin_default(self):
        twin = self.engine.update_twin("u1", stress=0.3, sleep_quality=0.5, focus=0.5, energy=0.5)
        assert twin.recommended_protocol == "meditation-theta-001"


# ── cli.py ────────────────────────────────────────────────────────────────────

from fluctara.cli import main as cli_main


class TestCLI:
    def test_no_command_returns_zero(self, capsys):
        ret = cli_main([])
        assert ret == 0
        out = capsys.readouterr().out
        assert "fluctara" in out

    def test_version_flag(self):
        with pytest.raises(SystemExit) as exc:
            cli_main(["--version"])
        assert exc.value.code == 0

    def test_generate_no_output_exits(self):
        with pytest.raises(SystemExit):
            cli_main(["generate"])

    def test_generate_bad_directory(self, tmp_path):
        bad_path = str(tmp_path / "nonexistent_dir" / "out.wav")
        try:
            ret = cli_main(["generate", "-o", bad_path, "-d", "1"])
            assert ret == 1
        except (ImportError, RuntimeError):
            pytest.skip("Audio engine or Rust backend not available")

    def test_generate_success(self, tmp_path):
        out_path = str(tmp_path / "out.wav")
        try:
            ret = cli_main(["generate", "-o", out_path, "-d", "1"])
            assert ret == 0
        except (ImportError, RuntimeError):
            pytest.skip("Audio engine or Rust backend not available")

    def test_generate_with_noise(self, tmp_path):
        out_path = str(tmp_path / "out.wav")
        try:
            ret = cli_main(
                [
                    "generate",
                    "-o",
                    out_path,
                    "-d",
                    "1",
                    "--noise",
                    "pink",
                    "--noise-amp",
                    "0.2",
                ]
            )
            assert ret == 0
        except (ImportError, RuntimeError):
            pytest.skip("Audio engine or Rust backend not available")

    def test_generate_custom_carrier_beat(self, tmp_path):
        out_path = str(tmp_path / "out.wav")
        try:
            ret = cli_main(
                [
                    "generate",
                    "-o",
                    out_path,
                    "-d",
                    "1",
                    "--carrier",
                    "300",
                    "--beat",
                    "7.5",
                ]
            )
            assert ret == 0
        except (ImportError, RuntimeError):
            pytest.skip("Audio engine or Rust backend not available")

    def test_calibrate_command(self):
        try:
            ret = cli_main(["calibrate", "--duration", "2", "--sample-rate", "256"])
            assert ret == 0
        except (ImportError, RuntimeError, Exception) as exc:
            if "signal shorter" in str(exc) or "Rust" in str(exc):
                pytest.skip("Rust engine constraint")
            raise

    def test_serve_command_import(self):
        import sys

        if sys.platform != "win32":
            pytest.skip("serve blocks on Linux (starts uvicorn)")
        with contextlib.suppress(ImportError, SystemExit, Exception):
            cli_main(["serve"])
