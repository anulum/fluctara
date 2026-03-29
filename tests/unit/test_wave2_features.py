# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Tests for Wave 2 unprecedented features."""

from __future__ import annotations

import math


class TestDoseResponseModel:
    def test_initial_state(self):
        from fluctara.intelligence.dose_response import DoseResponseModel
        m = DoseResponseModel()
        state = m.current_state()
        assert state.cumulative_dose == 0.0
        assert state.session_count == 0

    def test_add_session_increases_dose(self):
        from fluctara.intelligence.dose_response import DoseResponseModel
        m = DoseResponseModel()
        s = m.add_session(evs_score=70, duration_min=30)
        assert s.cumulative_dose > 0
        assert s.session_count == 1
        assert s.peak_effect > 0

    def test_multiple_sessions_accumulate(self):
        from fluctara.intelligence.dose_response import DoseResponseModel
        m = DoseResponseModel()
        m.add_session(60, 20)
        s = m.add_session(70, 30)
        assert s.session_count == 2
        assert s.cumulative_dose > 12.0  # 60*20/100 + 70*30/100

    def test_optimal_next_session(self):
        from fluctara.intelligence.dose_response import DoseResponseModel
        m = DoseResponseModel()
        m.add_session(50, 20)
        hours = m.optimal_next_session_hours()
        assert hours > 0

    def test_reset(self):
        from fluctara.intelligence.dose_response import DoseResponseModel
        m = DoseResponseModel()
        m.add_session(50, 20)
        m.reset()
        assert m.current_state().session_count == 0


class TestWashoutTracker:
    def test_no_data_returns_none(self):
        from fluctara.intelligence.washout import WashoutTracker
        w = WashoutTracker()
        assert w.estimate_half_life() is None

    def test_decay_estimation(self):
        from fluctara.intelligence.washout import WashoutTracker
        w = WashoutTracker()
        w.set_peak(80.0)
        w.record_baseline(60.0, 2.0)
        w.record_baseline(40.0, 6.0)
        w.record_baseline(20.0, 12.0)
        hl = w.estimate_half_life()
        assert hl is not None
        assert hl > 0

    def test_effect_remaining(self):
        from fluctara.intelligence.washout import WashoutTracker
        w = WashoutTracker()
        w.set_peak(80.0)
        w.record_baseline(60.0, 2.0)
        w.record_baseline(40.0, 6.0)
        remaining = w.effect_remaining(0.0)
        assert remaining > 0


class TestReproducibility:
    def test_perfect_reproducibility(self):
        from fluctara.intelligence.reproducibility import compute_reproducibility
        scores = [70.0, 70.0, 70.0, 70.0, 70.0]
        r = compute_reproducibility(scores)
        assert r > 0.99

    def test_low_reproducibility(self):
        from fluctara.intelligence.reproducibility import compute_reproducibility
        scores = [20.0, 80.0, 10.0, 90.0, 30.0]
        r = compute_reproducibility(scores)
        assert r < 0.5

    def test_insufficient_data(self):
        from fluctara.intelligence.reproducibility import compute_reproducibility
        assert compute_reproducibility([50.0, 60.0]) == 0.0

    def test_classify(self):
        from fluctara.intelligence.reproducibility import classify_reproducibility
        assert classify_reproducibility(0.9) == "excellent"
        assert classify_reproducibility(0.5) == "moderate"
        assert classify_reproducibility(0.1) == "unreliable"

    def test_should_rotate(self):
        from fluctara.intelligence.reproducibility import should_rotate_protocol
        assert should_rotate_protocol([20.0, 80.0, 10.0, 90.0, 30.0])
        assert not should_rotate_protocol([70.0, 72.0, 68.0, 71.0])


class TestPolyvagalClassifier:
    def test_ventral_vagal(self):
        from fluctara.protocols.polyvagal import PolyvagalClassifier, PolyvagalState
        c = PolyvagalClassifier()
        result = c.classify(rmssd_ms=50.0, hf_power=0.3, respiratory_rate=14.0)
        assert result.state == PolyvagalState.VENTRAL_VAGAL

    def test_sympathetic(self):
        from fluctara.protocols.polyvagal import PolyvagalClassifier, PolyvagalState
        c = PolyvagalClassifier()
        result = c.classify(rmssd_ms=15.0, hf_power=0.05, respiratory_rate=20.0)
        assert result.state == PolyvagalState.SYMPATHETIC

    def test_dorsal_vagal(self):
        from fluctara.protocols.polyvagal import PolyvagalClassifier, PolyvagalState
        c = PolyvagalClassifier()
        result = c.classify(rmssd_ms=8.0, hf_power=0.02, respiratory_rate=10.0, heart_rate_bpm=50.0)
        assert result.state == PolyvagalState.DORSAL_VAGAL

    def test_protocol_recommendation(self):
        from fluctara.protocols.polyvagal import PolyvagalClassifier
        c = PolyvagalClassifier()
        result = c.classify(rmssd_ms=15.0, hf_power=0.05, respiratory_rate=20.0)
        assert result.recommended_protocol == "coherence_breathing"


class TestSleepDebtTracker:
    def test_no_debt_initially(self):
        from fluctara.sleep.engine import SleepDebtTracker
        t = SleepDebtTracker()
        assert t.current_debt_hours == 0.0

    def test_deficit_accumulates(self):
        from fluctara.sleep.engine import SleepDebtTracker
        t = SleepDebtTracker(target_hours=8.0)
        t.log_sleep(6.0)
        assert t.current_debt_hours == 2.0
        t.log_sleep(5.0)
        assert t.current_debt_hours == 5.0

    def test_recovery_partial(self):
        from fluctara.sleep.engine import SleepDebtTracker
        t = SleepDebtTracker(target_hours=8.0)
        t.log_sleep(4.0)  # +4h debt
        t.log_sleep(10.0)  # -2h surplus × 0.7 = -1.4h recovery
        assert t.current_debt_hours < 4.0

    def test_session_adjustment(self):
        from fluctara.sleep.engine import SleepDebtTracker
        t = SleepDebtTracker()
        for _ in range(5):
            t.log_sleep(4.0)
        adj = t.recommended_session_adjustment()
        assert adj["intensity_factor"] < 1.0


class TestNeuralEfficiency:
    def test_basic(self):
        from fluctara.intelligence.effectiveness import neural_efficiency
        nei = neural_efficiency(evs_score=70, audio_power_rms=0.5, duration_s=1800)
        assert nei > 0

    def test_zero_power(self):
        from fluctara.intelligence.effectiveness import neural_efficiency
        assert neural_efficiency(70, 0.0, 1800) == 0.0

    def test_bounded(self):
        from fluctara.intelligence.effectiveness import neural_efficiency
        nei = neural_efficiency(100, 0.01, 60)
        assert nei <= 100.0
