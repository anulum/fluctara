# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Unit tests for BiometricsEngine and ClosedLoopEngine."""

from __future__ import annotations

import math

import pytest

try:
    from fluctara.biometrics.engine import BiometricsEngine, ClosedLoopEngine

    HAS_RUST = True
except RuntimeError:
    HAS_RUST = False

pytestmark = pytest.mark.skipif(not HAS_RUST, reason="Rust engine not built")


class TestBiometricsEngine:
    def test_hrv_buffer_starts_empty(self):
        eng = BiometricsEngine()
        assert eng.hrv_buffer_len() == 0

    def test_add_rr_and_buffer_grows(self):
        eng = BiometricsEngine()
        eng.add_rr_interval(800.0)
        eng.add_rr_interval(850.0)
        assert eng.hrv_buffer_len() == 2

    def test_analyze_hrv_insufficient_data(self):
        eng = BiometricsEngine()
        assert eng.analyze_hrv() is None

    def test_analyze_hrv_with_enough_data(self):
        eng = BiometricsEngine()
        for i in range(20):
            eng.add_rr_interval(900.0 + 20.0 * math.sin(i * 0.3))
        result = eng.analyze_hrv()
        assert result is not None
        assert "mean_rr_ms" in result
        assert "rmssd_ms" in result
        assert "stress_index" in result
        assert result["mean_hr_bpm"] > 0

    def test_eeg_band_powers(self):
        eng = BiometricsEngine(eeg_sample_rate=256.0, eeg_window=256)
        signal = [math.sin(2.0 * math.pi * 10.0 * i / 256.0) for i in range(256)]
        bp = eng.eeg_band_powers(signal)
        assert "alpha" in bp
        assert "delta" in bp
        assert bp["dominant"] == "Alpha"

    def test_eeg_peak_frequency(self):
        eng = BiometricsEngine(eeg_sample_rate=256.0, eeg_window=256)
        signal = [math.sin(2.0 * math.pi * 10.0 * i / 256.0) for i in range(256)]
        peak = eng.eeg_peak_frequency(signal)
        assert peak is not None
        assert abs(peak - 10.0) < 2.0

    def test_eeg_artifact_detection(self):
        eng = BiometricsEngine()
        clean = [10.0] * 256
        assert not eng.eeg_has_artifact(clean)
        artifact = list(clean)
        artifact[0] = -100.0
        artifact[1] = 100.0
        assert eng.eeg_has_artifact(artifact)

    def test_coherence_index_identical(self):
        signal = [math.sin(2.0 * math.pi * 5.0 * i / 128.0) for i in range(128)]
        c = BiometricsEngine.coherence_index(signal, signal)
        assert c > 0.9

    def test_pearson_correlation(self):
        x = list(range(50))
        y = [2.0 * v + 1.0 for v in x]
        r = BiometricsEngine.pearson_correlation(x, y)
        assert abs(r - 1.0) < 1e-8


class TestClosedLoopEngine:
    def test_initial_state_idle(self):
        eng = ClosedLoopEngine()
        assert eng.session_state == "idle"

    def test_start_and_stop(self):
        eng = ClosedLoopEngine(calibration_s=0.0, cooldown_s=0.0)
        eng.start()
        eng.tick(1.0)
        assert eng.session_state == "running"
        eng.stop()
        eng.tick(1.0)
        assert eng.session_state == "idle"

    def test_adaptation_rules_loaded(self):
        eng = ClosedLoopEngine()
        assert eng.rule_count() == 4

    def test_evaluate_stress_rule(self):
        eng = ClosedLoopEngine()
        outcomes = eng.evaluate_rules([0.9, 0.5, 0.5, 0.5], 0.0)
        assert len(outcomes) >= 1
        assert outcomes[0]["rule_name"] == "stress_high_reduce_freq"

    def test_pid_controller(self):
        pid = ClosedLoopEngine.pid_controller(1.0, 0.0, 0.0)
        out = pid.update(5.0, 1.0)
        assert abs(out - 5.0) < 1e-10
