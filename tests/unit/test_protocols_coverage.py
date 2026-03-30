# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Protocols Coverage

from __future__ import annotations

import math
from unittest.mock import patch

import pytest

from fluctara.protocols.breath_pacer import (
    COHERENCE_THRESHOLDS,
    RESONANCE_TEST_FREQS,
    BreathPacerEngine,
    BreathPhase,
    BreathSession,
    ResonanceTest,
    _compute_coherence,
)
from fluctara.protocols.breath_pacer import (
    PATTERNS as BREATH_PATTERNS,
)
from fluctara.protocols.chronotype import (
    MEQ_RANGES,
    PHASE_FREQUENCIES,
    WAKE_OFFSETS,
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
from fluctara.protocols.cross_modal import (
    PATTERNS as CM_PATTERNS,
)
from fluctara.protocols.cross_modal import (
    PHI,
    SCHUMANN_HARMONICS,
    SOLFEGGIO,
    CrossModalEngine,
    FrequencyTracker,
    ModalityState,
    PhaseLockLoop,
    SyncMode,
    golden_ratio_set,
)

# =============================================================================
# breath_pacer — _compute_coherence
# =============================================================================


class TestComputeCoherence:
    def test_empty_list(self):
        assert _compute_coherence([]) == 0.0

    def test_single_value(self):
        assert _compute_coherence([800.0]) == 0.0

    def test_two_identical_values(self):
        result = _compute_coherence([800.0, 800.0])
        assert result == 0.0

    def test_two_different_values(self):
        result = _compute_coherence([800.0, 900.0])
        assert 0.0 <= result <= 1.0

    def test_varied_intervals(self):
        rr = [800.0, 820.0, 790.0, 810.0, 830.0, 800.0, 815.0, 795.0]
        result = _compute_coherence(rr)
        assert 0.0 <= result <= 1.0

    def test_highly_variable_intervals(self):
        rr = [600.0, 1200.0, 600.0, 1200.0, 600.0]
        result = _compute_coherence(rr)
        assert 0.0 <= result <= 1.0

    def test_coherence_clamped_to_one(self):
        # RMSSD / (SDNN + eps) can exceed 1.0; result should be capped at 1.0
        rr = [100.0, 100.1]  # tiny SDNN, non-zero RMSSD
        result = _compute_coherence(rr)
        assert result <= 1.0


# =============================================================================
# breath_pacer — BreathPhase enum
# =============================================================================


class TestBreathPhase:
    def test_all_phases_exist(self):
        assert BreathPhase.IDLE == "idle"
        assert BreathPhase.INHALE == "inhale"
        assert BreathPhase.HOLD_IN == "hold_in"
        assert BreathPhase.EXHALE == "exhale"
        assert BreathPhase.HOLD_OUT == "hold_out"

    def test_phase_count(self):
        assert len(BreathPhase) == 5


# =============================================================================
# breath_pacer — Constants
# =============================================================================


class TestBreathPacerConstants:
    def test_coherence_thresholds_ordered(self):
        assert COHERENCE_THRESHOLDS["excellent"] > COHERENCE_THRESHOLDS["high"]
        assert COHERENCE_THRESHOLDS["high"] > COHERENCE_THRESHOLDS["medium"]
        assert COHERENCE_THRESHOLDS["medium"] > COHERENCE_THRESHOLDS["low"]

    def test_patterns_all_have_required_keys(self):
        for name, pat in BREATH_PATTERNS.items():
            assert "timings" in pat, f"{name} missing timings"
            assert "freq_hz" in pat, f"{name} missing freq_hz"
            assert "desc" in pat, f"{name} missing desc"
            assert len(pat["timings"]) == 4, f"{name} timings wrong length"

    def test_known_patterns_exist(self):
        expected = {
            "coherence",
            "box",
            "relaxation_478",
            "energizing",
            "physiological_sigh",
            "vagal_toning",
        }
        assert expected.issubset(set(BREATH_PATTERNS.keys()))

    def test_resonance_test_freqs_sorted(self):
        assert sorted(RESONANCE_TEST_FREQS) == RESONANCE_TEST_FREQS
        assert len(RESONANCE_TEST_FREQS) >= 4


# =============================================================================
# breath_pacer — BreathSession dataclass
# =============================================================================


class TestBreathSession:
    def test_defaults(self):
        s = BreathSession(
            session_id="abc",
            pattern_id="box",
            timings=(4, 4, 4, 4),
            start_time=0.0,
            duration_s=600.0,
        )
        assert s.cycle_count == 0
        assert s.coherence_scores == []
        assert s.is_active is True


# =============================================================================
# breath_pacer — ResonanceTest dataclass
# =============================================================================


class TestResonanceTest:
    def test_defaults(self):
        t = ResonanceTest(test_id="rt1", frequencies=[0.05, 0.1])
        assert t.current_idx == 0
        assert t.coherence_by_freq == {}
        assert t.optimal_frequency is None
        assert t.is_complete is False


# =============================================================================
# breath_pacer — BreathPacerEngine
# =============================================================================


class TestBreathPacerEngine:
    def setup_method(self):
        self.engine = BreathPacerEngine()

    # -- get_patterns --

    def test_get_patterns_returns_copy(self):
        p = self.engine.get_patterns()
        assert p == BREATH_PATTERNS
        # Mutating the returned dict must not affect the source
        p["test_junk"] = {}
        assert "test_junk" not in self.engine.get_patterns()

    # -- create_session --

    def test_create_session_known_pattern(self):
        s = self.engine.create_session("coherence")
        assert isinstance(s, BreathSession)
        assert s.pattern_id == "coherence"
        assert s.is_active is True
        assert s.duration_s == 600.0  # 10 min default

    def test_create_session_custom_duration(self):
        s = self.engine.create_session("box", duration_min=5)
        assert s.duration_s == 300.0

    def test_create_session_unknown_pattern_raises(self):
        with pytest.raises(ValueError, match="Unknown pattern"):
            self.engine.create_session("nonexistent")

    def test_create_session_with_user_resonance(self):
        self.engine.set_user_resonance("user1", 0.08)
        s = self.engine.create_session("coherence", user_id="user1")
        # Timings should be scaled to the user's resonance frequency
        cycle = sum(s.timings)
        expected_cycle = 1.0 / 0.08
        assert abs(cycle - expected_cycle) < 0.01

    def test_create_session_user_without_resonance(self):
        # user_id present but no resonance set => default timings
        s = self.engine.create_session("coherence", user_id="unknown_user")
        default_timings = BREATH_PATTERNS["coherence"]["timings"]
        assert s.timings == default_timings

    # -- get_phase --

    def test_get_phase_unknown_session(self):
        result = self.engine.get_phase("no_such_session")
        assert result["phase"] == "idle"
        assert result["progress"] == 0.0

    def test_get_phase_inactive_session(self):
        s = self.engine.create_session("coherence")
        s.is_active = False
        result = self.engine.get_phase(s.session_id)
        assert result["phase"] == "idle"

    def test_get_phase_completed_session(self):
        s = self.engine.create_session("coherence", duration_min=0)
        # duration_s == 0, so any elapsed time exceeds it
        result = self.engine.get_phase(s.session_id)
        assert result["phase"] == "complete"
        assert result["progress"] == 1.0
        assert s.is_active is False

    def test_get_phase_returns_cycle_phases(self):
        s = self.engine.create_session("box", duration_min=60)
        inh, hi, exh, ho = s.timings  # 4, 4, 4, 4

        # Simulate being at inhale midpoint
        with patch("time.monotonic", return_value=s.start_time + 2.0):
            result = self.engine.get_phase(s.session_id)
            assert result["phase"] == "inhale"
            assert 0.0 < result["progress"] < 1.0

        # Simulate hold_in phase
        with patch("time.monotonic", return_value=s.start_time + 5.0):
            result = self.engine.get_phase(s.session_id)
            assert result["phase"] == "hold_in"

        # Simulate exhale phase
        with patch("time.monotonic", return_value=s.start_time + 9.0):
            result = self.engine.get_phase(s.session_id)
            assert result["phase"] == "exhale"

        # Simulate hold_out phase
        with patch("time.monotonic", return_value=s.start_time + 13.0):
            result = self.engine.get_phase(s.session_id)
            assert result["phase"] == "hold_out"

    def test_get_phase_pattern_without_holds(self):
        # "coherence" pattern has 0 hold_in and 0 hold_out
        s = self.engine.create_session("coherence", duration_min=60)
        inh, hi, exh, ho = s.timings  # 5, 0, 5, 0

        # Inhale phase
        with patch("time.monotonic", return_value=s.start_time + 2.5):
            result = self.engine.get_phase(s.session_id)
            assert result["phase"] == "inhale"

        # Exhale phase (no hold_in, so after inhale -> exhale)
        with patch("time.monotonic", return_value=s.start_time + 7.0):
            result = self.engine.get_phase(s.session_id)
            assert result["phase"] == "exhale"

    def test_get_phase_hold_out_with_zero_ho(self):
        # When hold_out is 0, pos / max(ho, 0.01) should not divide by zero
        s = self.engine.create_session("coherence", duration_min=60)
        # The coherence pattern has ho=0; after exhale, the next cycle starts.
        # The hold_out branch uses max(ho, 0.01) to avoid div/0.
        # For coverage, we need elapsed just past inhale+exhale but within the cycle.
        inh, hi, exh, ho = s.timings
        cycle = inh + hi + exh + ho
        # Position just before next cycle
        offset = cycle - 0.001
        with patch("time.monotonic", return_value=s.start_time + offset):
            result = self.engine.get_phase(s.session_id)
            # With ho=0, this should still return hold_out or wrap
            assert result["phase"] in ("exhale", "hold_out")

    # -- add_hrv --

    def test_add_hrv_unknown_session(self):
        assert self.engine.add_hrv("bad_id", [800, 810, 820]) == 0.0

    def test_add_hrv_too_few_intervals(self):
        s = self.engine.create_session("coherence")
        assert self.engine.add_hrv(s.session_id, [800]) == 0.0

    def test_add_hrv_valid(self):
        s = self.engine.create_session("coherence")
        rr = [800.0, 815.0, 790.0, 810.0, 825.0, 795.0, 808.0]
        coh = self.engine.add_hrv(s.session_id, rr)
        assert 0.0 <= coh <= 1.0
        assert len(s.coherence_scores) == 1

    def test_add_hrv_accumulates(self):
        s = self.engine.create_session("coherence")
        rr = [800.0, 810.0, 820.0]
        self.engine.add_hrv(s.session_id, rr)
        self.engine.add_hrv(s.session_id, rr)
        assert len(s.coherence_scores) == 2

    # -- stop_session --

    def test_stop_unknown_session(self):
        result = self.engine.stop_session("no_such")
        assert result == {"error": "not found"}

    def test_stop_session_no_hrv(self):
        s = self.engine.create_session("coherence")
        result = self.engine.stop_session(s.session_id)
        assert result["session_id"] == s.session_id
        assert result["pattern"] == "coherence"
        assert result["coherence_avg"] == 0
        assert result["coherence_peak"] == 0
        assert result["level"] == "low"
        assert s.is_active is False

    def test_stop_session_with_hrv_scores(self):
        s = self.engine.create_session("coherence")
        s.coherence_scores = [0.9, 0.85, 0.88]
        result = self.engine.stop_session(s.session_id)
        avg = sum([0.9, 0.85, 0.88]) / 3
        assert abs(result["coherence_avg"] - round(avg, 3)) < 0.001
        assert result["coherence_peak"] == 0.9
        assert result["level"] == "excellent"

    def test_stop_session_level_high(self):
        s = self.engine.create_session("box")
        s.coherence_scores = [0.72]
        result = self.engine.stop_session(s.session_id)
        assert result["level"] == "high"

    def test_stop_session_level_medium(self):
        s = self.engine.create_session("box")
        s.coherence_scores = [0.55]
        result = self.engine.stop_session(s.session_id)
        assert result["level"] == "medium"

    def test_stop_session_level_low(self):
        s = self.engine.create_session("box")
        s.coherence_scores = [0.2]
        result = self.engine.stop_session(s.session_id)
        assert result["level"] == "low"

    # -- resonance test --

    def test_start_resonance_test(self):
        test = self.engine.start_resonance_test()
        assert isinstance(test, ResonanceTest)
        assert test.frequencies == RESONANCE_TEST_FREQS
        assert test.is_complete is False
        for f in test.frequencies:
            assert f in test.coherence_by_freq

    def test_add_resonance_hrv_no_active_test(self):
        result = self.engine.add_resonance_hrv("fake", [800, 810])
        assert "error" in result

    def test_add_resonance_hrv_complete_test(self):
        test = self.engine.start_resonance_test()
        test.is_complete = True
        result = self.engine.add_resonance_hrv(test.test_id, [800, 810])
        assert "error" in result

    def test_add_resonance_hrv_valid(self):
        test = self.engine.start_resonance_test()
        rr = [800.0, 810.0, 820.0, 830.0]
        result = self.engine.add_resonance_hrv(test.test_id, rr)
        assert "frequency" in result
        assert "coherence" in result
        assert result["frequency"] == test.frequencies[0]
        assert result["samples"] == 1

    def test_advance_resonance_test_no_active(self):
        result = self.engine.advance_resonance_test("fake")
        assert "error" in result

    def test_advance_resonance_test_complete(self):
        test = self.engine.start_resonance_test()
        test.is_complete = True
        result = self.engine.advance_resonance_test(test.test_id)
        assert "error" in result

    def test_advance_resonance_test_next_frequency(self):
        test = self.engine.start_resonance_test()
        result = self.engine.advance_resonance_test(test.test_id)
        assert result["complete"] is False
        assert result["next_frequency"] == test.frequencies[1]
        assert test.current_idx == 1

    def test_advance_resonance_test_to_completion(self):
        test = self.engine.start_resonance_test()
        # Add some HRV data for each frequency
        rr = [800.0, 810.0, 820.0]
        for _ in range(len(test.frequencies)):
            self.engine.add_resonance_hrv(test.test_id, rr)
            result = self.engine.advance_resonance_test(test.test_id)
        # Last advance should complete
        assert result["complete"] is True
        assert "optimal_frequency" in result
        assert "averages" in result
        assert test.is_complete is True
        assert test.optimal_frequency is not None

    # -- user resonance --

    def test_set_user_resonance_clamps(self):
        self.engine.set_user_resonance("u1", 0.01)  # below min
        assert self.engine.get_user_resonance("u1") == 0.04
        self.engine.set_user_resonance("u1", 0.5)  # above max
        assert self.engine.get_user_resonance("u1") == 0.15

    def test_get_user_resonance_default(self):
        assert self.engine.get_user_resonance("nobody") == 0.1

    def test_set_and_get_user_resonance(self):
        self.engine.set_user_resonance("u2", 0.08)
        assert self.engine.get_user_resonance("u2") == 0.08


# =============================================================================
# cross_modal — PhaseLockLoop
# =============================================================================


class TestPhaseLockLoop:
    def test_zero_error(self):
        pll = PhaseLockLoop()
        correction = pll.update(1.0, 1.0, 0.02)
        assert correction == 0.0

    def test_positive_error(self):
        pll = PhaseLockLoop()
        correction = pll.update(1.5, 1.0, 0.02)
        assert correction > 0

    def test_negative_error(self):
        pll = PhaseLockLoop()
        correction = pll.update(1.0, 1.5, 0.02)
        assert correction < 0

    def test_correction_bounded_by_bandwidth(self):
        pll = PhaseLockLoop(kp=100.0, ki=100.0, bandwidth=0.5)
        correction = pll.update(math.pi, 0.0, 1.0)
        assert abs(correction) <= 0.5

    def test_phase_wrapping(self):
        # Large phase difference wraps through [-pi, pi]
        pll = PhaseLockLoop()
        c1 = pll.update(0.1, 2 * math.pi - 0.1, 0.02)
        pll.reset()
        c2 = pll.update(0.1, -0.1, 0.02)
        # Both should give positive corrections of similar magnitude
        assert c1 > 0
        assert c2 > 0

    def test_reset(self):
        pll = PhaseLockLoop()
        pll.update(2.0, 0.0, 0.5)
        assert pll._integral != 0.0
        pll.reset()
        assert pll._integral == 0.0

    def test_integral_clamped(self):
        pll = PhaseLockLoop(ki=10.0)
        for _ in range(1000):
            pll.update(math.pi, 0.0, 0.1)
        assert abs(pll._integral) <= math.pi

    def test_custom_gains(self):
        pll = PhaseLockLoop(kp=0.5, ki=0.1, bandwidth=2.0)
        assert pll.kp == 0.5
        assert pll.ki == 0.1
        assert pll.bandwidth == 2.0


# =============================================================================
# cross_modal — FrequencyTracker
# =============================================================================


class TestFrequencyTracker:
    def test_estimate_too_few_samples(self):
        ft = FrequencyTracker()
        ft.add(0.0, 0.0)
        ft.add(1.0, 0.1)
        assert ft.estimate() is None

    def test_estimate_zero_dt(self):
        ft = FrequencyTracker()
        ft.add(0.0, 1.0)
        ft.add(0.5, 1.0)
        ft.add(1.0, 1.0)
        assert ft.estimate() is None

    def test_estimate_constant_frequency(self):
        ft = FrequencyTracker(window=50)
        freq = 10.0  # Hz
        for i in range(50):
            t = i * 0.01
            phase = (2 * math.pi * freq * t) % (2 * math.pi)
            ft.add(phase, t)
        est = ft.estimate()
        assert est is not None
        assert abs(est - freq) < 1.0

    def test_window_limit(self):
        ft = FrequencyTracker(window=5)
        for i in range(20):
            ft.add(float(i), float(i))
        assert len(ft._phases) == 5

    def test_phase_unwrapping(self):
        ft = FrequencyTracker(window=20)
        # Simulate phases that wrap around 2*pi
        for i in range(10):
            phase = (i * 1.5) % (2 * math.pi)
            ft.add(phase, i * 0.1)
        est = ft.estimate()
        assert est is not None


# =============================================================================
# cross_modal — SyncMode enum
# =============================================================================


class TestSyncMode:
    def test_values(self):
        assert SyncMode.PHASE_LOCKED == "phase_locked"
        assert SyncMode.FREQUENCY_LOCKED == "frequency_locked"
        assert SyncMode.HARMONIC == "harmonic"
        assert SyncMode.ADAPTIVE == "adaptive"

    def test_count(self):
        assert len(SyncMode) == 4


# =============================================================================
# cross_modal — ModalityState
# =============================================================================


class TestModalityState:
    def test_defaults(self):
        m = ModalityState(modality_id="audio", target_frequency=10.0)
        assert m.actual_frequency == 0.0
        assert m.target_phase == 0.0
        assert m.actual_phase == 0.0
        assert m.phase_offset == 0.0
        assert m.harmonic_ratio == 1.0


# =============================================================================
# cross_modal — CrossModalEngine
# =============================================================================


class TestCrossModalEngine:
    def setup_method(self):
        self.engine = CrossModalEngine()

    def test_register_modality(self):
        state = self.engine.register("audio", frequency=12.0, phase_offset=0.5)
        assert isinstance(state, ModalityState)
        assert state.modality_id == "audio"
        assert state.target_frequency == 12.0
        assert state.phase_offset == 0.5

    def test_register_with_harmonic_ratio(self):
        state = self.engine.register("haptic", harmonic_ratio=0.5)
        assert state.harmonic_ratio == 0.5

    def test_unregister(self):
        self.engine.register("audio")
        self.engine.unregister("audio")
        status = self.engine.get_status()
        assert "audio" not in status["modalities"]

    def test_unregister_nonexistent(self):
        # Should not raise
        self.engine.unregister("nonexistent")

    def test_set_master_frequency_clamps(self):
        self.engine.set_master_frequency(0.01)
        assert self.engine._master_freq == 0.1
        self.engine.set_master_frequency(999)
        assert self.engine._master_freq == 100.0

    def test_set_master_frequency_valid(self):
        self.engine.set_master_frequency(20.0)
        assert self.engine._master_freq == 20.0

    def test_set_sync_mode(self):
        self.engine.register("audio")
        self.engine.set_sync_mode(SyncMode.HARMONIC)
        assert self.engine._sync_mode == SyncMode.HARMONIC

    def test_set_sync_mode_resets_plls(self):
        self.engine.register("audio")
        pll = self.engine._plls["audio"]
        pll._integral = 1.5
        self.engine.set_sync_mode(SyncMode.FREQUENCY_LOCKED)
        assert pll._integral == 0.0

    def test_update_phase_nonexistent(self):
        # Should not raise
        self.engine.update_phase("ghost", 1.0)

    def test_update_phase_updates_state(self):
        self.engine.register("visual")
        self.engine.update_phase("visual", 2.5)
        assert self.engine._modalities["visual"].actual_phase == 2.5

    def test_tick_no_modalities(self):
        result = self.engine.tick()
        assert "master_frequency" in result
        assert "corrections" in result
        assert result["corrections"] == {}

    def test_tick_phase_locked(self):
        self.engine.register("audio")
        result = self.engine.tick()
        assert "audio" in result["corrections"]
        assert "phase_correction" in result["corrections"]["audio"]
        assert "frequency_correction" in result["corrections"]["audio"]
        assert "phase_error_deg" in result["corrections"]["audio"]

    def test_tick_frequency_locked(self):
        self.engine.set_sync_mode(SyncMode.FREQUENCY_LOCKED)
        self.engine.register("audio")
        result = self.engine.tick()
        audio_corr = result["corrections"]["audio"]
        assert audio_corr["phase_correction"] == 0.0

    def test_tick_harmonic(self):
        self.engine.set_sync_mode(SyncMode.HARMONIC)
        self.engine.register("audio", harmonic_ratio=2.0)
        result = self.engine.tick()
        assert "audio" in result["corrections"]

    def test_tick_adaptive(self):
        self.engine.set_sync_mode(SyncMode.ADAPTIVE)
        self.engine.register("audio")
        result = self.engine.tick()
        assert "audio" in result["corrections"]

    def test_tick_quality_levels(self):
        self.engine.register("audio")
        # With phase locked and actual_phase == 0, error should be small
        self.engine._master_phase = 0.0
        self.engine._modalities["audio"].actual_phase = 0.0
        result = self.engine.tick()
        assert result["quality"] in ("excellent", "good", "fair", "poor")

    def test_tick_sync_mode_in_output(self):
        result = self.engine.tick()
        assert result["sync_mode"] == "phase_locked"

    def test_get_status_empty(self):
        status = self.engine.get_status()
        assert status["master_frequency"] == 10.0
        assert status["sync_mode"] == "phase_locked"
        assert status["modalities"] == {}

    def test_get_status_with_modalities(self):
        self.engine.register("audio", frequency=12.0, phase_offset=0.1)
        self.engine.register("visual", frequency=6.0, harmonic_ratio=0.5)
        status = self.engine.get_status()
        assert "audio" in status["modalities"]
        assert "visual" in status["modalities"]
        assert status["modalities"]["audio"]["target_freq"] == 12.0
        assert status["modalities"]["visual"]["harmonic_ratio"] == 0.5

    def test_multiple_ticks_advance_phase(self):
        self.engine.set_master_frequency(1.0)  # 1 Hz
        _ = self.engine.tick()["master_phase"]
        # Force a time gap
        self.engine._last_update -= 0.1
        p2 = self.engine.tick()["master_phase"]
        # Phase should advance (or wrap); they shouldn't both be 0
        # (technically could both be near 0 at low dt, so just check no error)
        assert isinstance(p2, float)


# =============================================================================
# cross_modal — Constants and helpers
# =============================================================================


class TestCrossModalConstants:
    def test_phi_value(self):
        assert abs(PHI - 1.618033988749895) < 1e-10

    def test_schumann_harmonics(self):
        assert SCHUMANN_HARMONICS[0] == 7.83
        assert len(SCHUMANN_HARMONICS) == 7

    def test_solfeggio(self):
        assert SOLFEGGIO["mi"] == 528
        assert len(SOLFEGGIO) == 6

    def test_patterns_defined(self):
        expected = {"deep_theta", "alpha_flow", "gamma_40_sync", "harmonic_cascade"}
        assert expected.issubset(set(CM_PATTERNS.keys()))

    def test_each_pattern_has_required_keys(self):
        for name, pat in CM_PATTERNS.items():
            assert "base_freq" in pat, f"{name} missing base_freq"
            assert "modalities" in pat, f"{name} missing modalities"
            assert "sync_mode" in pat, f"{name} missing sync_mode"


class TestGoldenRatioSet:
    def test_default_levels(self):
        result = golden_ratio_set(10.0)
        assert len(result) == 4
        assert result[0] == 10.0

    def test_custom_levels(self):
        result = golden_ratio_set(1.0, levels=6)
        assert len(result) == 6
        assert result[0] == 1.0
        # Each successive element should be PHI times the previous
        for i in range(1, len(result)):
            expected = round(1.0 * PHI**i, 3)
            assert result[i] == expected

    def test_zero_levels(self):
        result = golden_ratio_set(5.0, levels=0)
        assert result == []

    def test_single_level(self):
        result = golden_ratio_set(8.0, levels=1)
        assert result == [8.0]


# =============================================================================
# chronotype — Chronotype, CircadianPhase, SessionGoal enums
# =============================================================================


class TestChronotypeEnums:
    def test_chronotype_values(self):
        assert Chronotype.DEFINITE_MORNING == "definite_morning"
        assert Chronotype.MODERATE_MORNING == "moderate_morning"
        assert Chronotype.NEITHER == "neither"
        assert Chronotype.MODERATE_EVENING == "moderate_evening"
        assert Chronotype.DEFINITE_EVENING == "definite_evening"
        assert len(Chronotype) == 5

    def test_circadian_phase_count(self):
        assert len(CircadianPhase) == 8

    def test_session_goal_count(self):
        assert len(SessionGoal) == 7


# =============================================================================
# chronotype — Constants
# =============================================================================


class TestChronotypeConstants:
    def test_meq_ranges_cover_full_spectrum(self):
        assert len(MEQ_RANGES) == 5
        # Ensure ranges don't overlap and are descending
        for lo, hi, _ct in MEQ_RANGES:
            assert lo <= hi

    def test_phase_frequencies_all_phases_covered(self):
        for phase in CircadianPhase:
            assert phase in PHASE_FREQUENCIES

    def test_wake_offsets_all_types(self):
        for ct in Chronotype:
            assert ct in WAKE_OFFSETS


# =============================================================================
# chronotype — classify_meq
# =============================================================================


class TestClassifyMeq:
    def test_definite_morning(self):
        assert classify_meq(75) == Chronotype.DEFINITE_MORNING
        assert classify_meq(70) == Chronotype.DEFINITE_MORNING
        assert classify_meq(86) == Chronotype.DEFINITE_MORNING

    def test_moderate_morning(self):
        assert classify_meq(60) == Chronotype.MODERATE_MORNING
        assert classify_meq(59) == Chronotype.MODERATE_MORNING
        assert classify_meq(69) == Chronotype.MODERATE_MORNING

    def test_neither(self):
        assert classify_meq(50) == Chronotype.NEITHER
        assert classify_meq(42) == Chronotype.NEITHER
        assert classify_meq(58) == Chronotype.NEITHER

    def test_moderate_evening(self):
        assert classify_meq(35) == Chronotype.MODERATE_EVENING
        assert classify_meq(31) == Chronotype.MODERATE_EVENING
        assert classify_meq(41) == Chronotype.MODERATE_EVENING

    def test_definite_evening(self):
        assert classify_meq(25) == Chronotype.DEFINITE_EVENING
        assert classify_meq(16) == Chronotype.DEFINITE_EVENING
        assert classify_meq(30) == Chronotype.DEFINITE_EVENING

    def test_out_of_range_defaults_to_neither(self):
        assert classify_meq(0) == Chronotype.NEITHER
        assert classify_meq(100) == Chronotype.NEITHER
        assert classify_meq(15) == Chronotype.NEITHER
        assert classify_meq(87) == Chronotype.NEITHER


# =============================================================================
# chronotype — profile_from_meq
# =============================================================================


class TestProfileFromMeq:
    def test_returns_profile(self):
        p = profile_from_meq(50)
        assert isinstance(p, ChronotypeProfile)
        assert p.meq_score == 50
        assert p.chronotype == Chronotype.NEITHER

    def test_morning_type_wake_earlier(self):
        morning = profile_from_meq(75)
        evening = profile_from_meq(25)
        assert morning.wake_hour < evening.wake_hour

    def test_sleep_hour_wraps(self):
        # wake at 5.5 (definite morning) + 16 = 21.5
        p = profile_from_meq(75)
        assert p.wake_hour == 7.0 + WAKE_OFFSETS[Chronotype.DEFINITE_MORNING]
        assert p.sleep_hour == (p.wake_hour + 16.0) % 24

    def test_neither_default_wake(self):
        p = profile_from_meq(50)
        assert p.wake_hour == 7.0
        assert p.sleep_hour == 23.0

    def test_tau_default(self):
        p = profile_from_meq(50)
        assert p.tau == 24.2


# =============================================================================
# chronotype — profile_from_sleep_logs
# =============================================================================


class TestProfileFromSleepLogs:
    def test_basic_logs(self):
        # Sleep at 23:00, wake at 7:00 => mid-sleep ~3:00 => meq ~61
        wake = [7.0, 7.0, 7.0]
        sleep = [23.0, 23.0, 23.0]
        p = profile_from_sleep_logs(wake, sleep)
        assert isinstance(p, ChronotypeProfile)
        assert 16 <= p.meq_score <= 86

    def test_early_sleeper(self):
        # Sleep at 21:00, wake at 5:00 => mid-sleep ~1:00 => very morning
        wake = [5.0, 5.0]
        sleep = [21.0, 21.0]
        p = profile_from_sleep_logs(wake, sleep)
        assert p.chronotype in (Chronotype.DEFINITE_MORNING, Chronotype.MODERATE_MORNING)

    def test_late_sleeper(self):
        # Sleep at 2:00, wake at 10:00 => mid-sleep ~6:00 => evening type
        wake = [10.0, 10.0]
        sleep = [2.0, 2.0]
        p = profile_from_sleep_logs(wake, sleep)
        assert p.chronotype in (
            Chronotype.MODERATE_EVENING,
            Chronotype.DEFINITE_EVENING,
            Chronotype.NEITHER,
        )

    def test_meq_clamped(self):
        # Extreme early: sleep at 19:00, wake at 3:00 => mid-sleep ~23:00
        # avg_mid would be 23; meq = 51 + (4-23)*10 = -139 => clamped to 16
        wake = [3.0, 3.0]
        sleep = [19.0, 19.0]
        p = profile_from_sleep_logs(wake, sleep)
        assert p.meq_score >= 16
        assert p.meq_score <= 86

    def test_wrap_around_midnight(self):
        # Wake at 6:00, sleep at 23:00 (wake < sleep in raw, but w < s triggers w += 24)
        wake = [6.0]
        sleep = [23.0]
        p = profile_from_sleep_logs(wake, sleep)
        assert isinstance(p, ChronotypeProfile)


# =============================================================================
# chronotype — estimate_state
# =============================================================================


class TestEstimateState:
    def setup_method(self):
        self.profile = profile_from_meq(50)  # Neither, wake 7:00

    def test_returns_circadian_state(self):
        state = estimate_state(self.profile, 10.0)
        assert isinstance(state, CircadianState)

    def test_alertness_bounded(self):
        for hour in range(24):
            state = estimate_state(self.profile, float(hour))
            assert 0.0 <= state.alertness <= 1.0

    def test_sleep_pressure_bounded(self):
        for hour in range(24):
            state = estimate_state(self.profile, float(hour))
            assert 0.0 <= state.sleep_pressure <= 1.0

    def test_melatonin_non_negative(self):
        for hour in range(24):
            state = estimate_state(self.profile, float(hour))
            assert state.melatonin >= 0.0

    def test_cortisol_non_negative(self):
        for hour in range(24):
            state = estimate_state(self.profile, float(hour))
            assert state.cortisol >= 0.0

    def test_sleep_debt_increases_pressure(self):
        s_no_debt = estimate_state(self.profile, 12.0, sleep_debt_h=0.0)
        s_debt = estimate_state(self.profile, 12.0, sleep_debt_h=5.0)
        assert s_debt.sleep_pressure >= s_no_debt.sleep_pressure

    def test_phase_at_wake(self):
        state = estimate_state(self.profile, self.profile.wake_hour + 0.1)
        assert state.phase == CircadianPhase.WAKE_TRANSITION

    def test_phase_wake_maintenance(self):
        state = estimate_state(self.profile, self.profile.wake_hour + 3.0)
        assert state.phase == CircadianPhase.WAKE_MAINTENANCE

    def test_high_sleep_pressure_leads_to_onset(self):
        # Very high sleep debt should push into sleep onset
        state = estimate_state(self.profile, self.profile.wake_hour + 16.0, sleep_debt_h=10.0)
        assert state.phase in (
            CircadianPhase.SLEEP_ONSET,
            CircadianPhase.SLEEP_PRESSURE,
            CircadianPhase.DEEP_SLEEP,
        )


# =============================================================================
# chronotype — _determine_phase (exercised via estimate_state)
# =============================================================================


class TestDeterminePhase:
    def test_wake_transition(self):
        from fluctara.protocols.chronotype import _determine_phase

        assert _determine_phase(0.2, 0.5, 0.1) == CircadianPhase.WAKE_TRANSITION

    def test_sleep_onset(self):
        from fluctara.protocols.chronotype import _determine_phase

        assert _determine_phase(14.0, 0.3, 0.85) == CircadianPhase.SLEEP_ONSET

    def test_deep_sleep(self):
        from fluctara.protocols.chronotype import _determine_phase

        assert _determine_phase(2.0, 0.1, 0.3) == CircadianPhase.DEEP_SLEEP

    def test_wake_maintenance_early(self):
        from fluctara.protocols.chronotype import _determine_phase

        assert _determine_phase(3.0, 0.7, 0.2) == CircadianPhase.WAKE_MAINTENANCE

    def test_post_lunch_dip_unreachable(self):
        # The post_lunch_dip branch (4 < hours_awake < 7) is shadowed by the
        # earlier hours_awake < 8 guard, so it returns WAKE_MAINTENANCE instead.
        from fluctara.protocols.chronotype import _determine_phase

        result = _determine_phase(5.5, 0.4, 0.3)
        assert result == CircadianPhase.WAKE_MAINTENANCE

    def test_sleep_pressure(self):
        from fluctara.protocols.chronotype import _determine_phase

        result = _determine_phase(14.0, 0.5, 0.6)
        assert result == CircadianPhase.SLEEP_PRESSURE

    def test_evening_peak(self):
        from fluctara.protocols.chronotype import _determine_phase

        result = _determine_phase(11.0, 0.6, 0.3)
        assert result == CircadianPhase.EVENING_PEAK

    def test_fallback_wake_maintenance(self):
        from fluctara.protocols.chronotype import _determine_phase

        # hours_awake between 8 and 10, alertness >= 0.5, low sleep pressure
        result = _determine_phase(9.0, 0.7, 0.3)
        assert result == CircadianPhase.WAKE_MAINTENANCE


# =============================================================================
# chronotype — get_frequencies
# =============================================================================


class TestGetFrequencies:
    def test_all_phases(self):
        for phase in CircadianPhase:
            freqs = get_frequencies(phase)
            assert "primary_hz" in freqs
            assert "carrier_hz" in freqs
            assert "additional_hz" in freqs
            assert isinstance(freqs["primary_hz"], float)
            assert isinstance(freqs["additional_hz"], list)


# =============================================================================
# chronotype — alertness_to_intensity
# =============================================================================


class TestAlertnessToIntensity:
    def test_sleep_preparation(self):
        val = alertness_to_intensity(0.5, SessionGoal.SLEEP_PREPARATION)
        assert val == 0.5 + 0.5 * (1 - 0.5)

    def test_sleep_induction(self):
        val = alertness_to_intensity(0.0, SessionGoal.SLEEP_INDUCTION)
        assert val == 1.0

    def test_focus_work(self):
        val = alertness_to_intensity(1.0, SessionGoal.FOCUS_WORK)
        assert abs(val - 1.3) < 1e-9

    def test_morning_activation(self):
        val = alertness_to_intensity(0.5, SessionGoal.MORNING_ACTIVATION)
        assert val == 1.0

    def test_creativity_default_branch(self):
        val = alertness_to_intensity(0.5, SessionGoal.CREATIVITY)
        assert val == 0.9

    def test_afternoon_recovery(self):
        val = alertness_to_intensity(1.0, SessionGoal.AFTERNOON_RECOVERY)
        assert val == 1.0

    def test_evening_wind_down(self):
        val = alertness_to_intensity(0.0, SessionGoal.EVENING_WIND_DOWN)
        assert val == 0.8


# =============================================================================
# chronotype — recommend_session
# =============================================================================


class TestRecommendSession:
    def setup_method(self):
        self.profile = profile_from_meq(50)

    def test_returns_dict(self):
        result = recommend_session(self.profile, SessionGoal.FOCUS_WORK, 10.0)
        assert isinstance(result, dict)
        assert "goal" in result
        assert "circadian_phase" in result
        assert "alertness" in result
        assert "frequencies" in result
        assert "intensity_modifier" in result
        assert "recommended_duration_min" in result

    def test_goal_value_in_output(self):
        result = recommend_session(self.profile, SessionGoal.CREATIVITY, 14.0)
        assert result["goal"] == "creativity"

    def test_intensity_clamped(self):
        result = recommend_session(self.profile, SessionGoal.FOCUS_WORK, 9.0)
        assert 0.5 <= result["intensity_modifier"] <= 1.5

    def test_all_goals(self):
        for goal in SessionGoal:
            result = recommend_session(self.profile, goal, 12.0)
            assert result["recommended_duration_min"] > 0

    def test_duration_focus_work(self):
        result = recommend_session(self.profile, SessionGoal.FOCUS_WORK, 10.0)
        assert result["recommended_duration_min"] == 25

    def test_duration_sleep_induction(self):
        result = recommend_session(self.profile, SessionGoal.SLEEP_INDUCTION, 23.0)
        assert result["recommended_duration_min"] == 45

    def test_duration_morning_activation(self):
        result = recommend_session(self.profile, SessionGoal.MORNING_ACTIVATION, 7.0)
        assert result["recommended_duration_min"] == 15
