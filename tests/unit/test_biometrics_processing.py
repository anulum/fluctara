# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Biometrics Engine
"""Unit tests for BiometricsAnalyzer and ClosedLoopController."""

from __future__ import annotations

import math
import time

import pytest

from fluctara.biometrics.processing import (
    _HAS_RUST,
    BiometricsAnalyzer,
    ClosedLoopController,
)
from tests.unit._perf_budget import perf_budget

pytestmark = pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")


class TestBiometricsAnalyzer:
    """Check the recording buffer, spectral analysis and paired signals."""

    def test_hrv_buffer_starts_empty(self) -> None:
        """A new recording starts without intervals."""
        eng = BiometricsAnalyzer()
        assert eng.hrv_buffer_len() == 0

    def test_add_rr_and_buffer_grows(self) -> None:
        """Both accepted intervals reach the buffer."""
        eng = BiometricsAnalyzer()
        eng.add_rr_interval(800.0)
        eng.add_rr_interval(850.0)
        assert eng.hrv_buffer_len() == 2

    def test_analyze_hrv_insufficient_data(self) -> None:
        """A single interval yields no HRV report."""
        eng = BiometricsAnalyzer()
        assert eng.analyze_hrv() is None

    def test_analyze_hrv_with_enough_data(self) -> None:
        """Twenty varying intervals produce timing and stress metrics."""
        eng = BiometricsAnalyzer()
        for i in range(20):
            eng.add_rr_interval(900.0 + 20.0 * math.sin(i * 0.3))
        result = eng.analyze_hrv()
        assert result is not None
        assert "mean_rr_ms" in result
        assert "rmssd_ms" in result
        assert "stress_index" in result
        assert result["mean_hr_bpm"] > 0

    def test_analyze_hrv_names_the_scale_of_its_band_powers(self) -> None:
        """The report identifies the one-sided Hann power scale."""
        eng = BiometricsAnalyzer()
        for i in range(20):
            eng.add_rr_interval(900.0 + 20.0 * math.sin(i * 0.3))
        result = eng.analyze_hrv()
        assert result is not None
        assert result["psd_scale"] == "parseval_one_sided_hann_v2"

    def test_analyze_hrv_exposes_nonlinear_metrics(self) -> None:
        """Sample entropy, DFA alpha and RSA reach Python, finite even when SampEn is undefined."""
        eng = BiometricsAnalyzer()
        for i in range(30):
            eng.add_rr_interval(1000.0 + 40.0 * math.sin(2.0 * math.pi * 0.25 * i))
        result = eng.analyze_hrv()
        assert result is not None
        for key in ("sample_entropy", "dfa_alpha", "rsa_ms"):
            assert math.isfinite(result[key]), key
        assert result["rsa_ms"] > 0.0

        ramp = BiometricsAnalyzer()
        for i in range(10):
            ramp.add_rr_interval(600.0 + 50.0 * i)
        ramp_result = ramp.analyze_hrv()
        assert ramp_result is not None
        # No template pair matches: the bound ln(C(8, 2)) = ln 28, not 0 ("regular").
        assert ramp_result["sample_entropy"] == pytest.approx(math.log(28.0))

    def test_eeg_band_powers(self) -> None:
        """A 10 Hz tone places the strongest power in the alpha band."""
        eng = BiometricsAnalyzer(eeg_sample_rate=256.0, eeg_window=256)
        signal = [math.sin(2.0 * math.pi * 10.0 * i / 256.0) for i in range(256)]
        bp = eng.eeg_band_powers(signal)
        assert "alpha" in bp
        assert "delta" in bp
        assert bp["dominant"] == "Alpha"

    def test_eeg_peak_frequency(self) -> None:
        """The spectral peak follows a 10 Hz test tone."""
        eng = BiometricsAnalyzer(eeg_sample_rate=256.0, eeg_window=256)
        signal = [math.sin(2.0 * math.pi * 10.0 * i / 256.0) for i in range(256)]
        peak = eng.eeg_peak_frequency(signal)
        assert peak is not None
        assert abs(peak - 10.0) < 2.0

    def test_eeg_artifact_detection(self) -> None:
        """An abrupt 200 microvolt step changes the event flag."""
        eng = BiometricsAnalyzer()
        clean = [10.0] * 256
        assert not eng.eeg_has_artifact(clean)
        artifact = list(clean)
        artifact[0] = -100.0
        artifact[1] = 100.0
        assert eng.eeg_has_artifact(artifact)

    def test_coherence_index_identical(self) -> None:
        """Two copies of the same tone have a high coherence score."""
        signal = [math.sin(2.0 * math.pi * 5.0 * i / 128.0) for i in range(128)]
        c = BiometricsAnalyzer.coherence_index(signal, signal)
        assert c > 0.9

    def test_pearson_correlation(self) -> None:
        """A positive affine transformation preserves unit correlation."""
        x = [float(v) for v in range(50)]
        y = [2.0 * v + 1.0 for v in x]
        r = BiometricsAnalyzer.pearson_correlation(x, y)
        assert abs(r - 1.0) < 1e-8


class TestClosedLoopController:
    """Check session transitions, rule evaluation and PID limits."""

    def test_initial_state_idle(self) -> None:
        """A newly created controller waits for a start request."""
        eng = ClosedLoopController()
        assert eng.session_state == "idle"

    def test_start_and_stop(self) -> None:
        """A tick completes each zero-duration transition."""
        eng = ClosedLoopController(calibration_s=0.0, cooldown_s=0.0)
        eng.start()
        eng.tick(1.0)
        assert eng.session_state == "running"
        eng.stop()
        eng.tick(1.0)
        assert eng.session_state == "idle"

    def test_adaptation_rules_loaded(self) -> None:
        """The default controller starts with four adaptation rules."""
        eng = ClosedLoopController()
        assert eng.rule_count() == 4

    def test_evaluate_stress_rule(self) -> None:
        """The first rule lowers frequency for a high stress input."""
        eng = ClosedLoopController()
        outcomes = eng.evaluate_rules([0.9, 0.5, 0.5, 0.5], 0.0)
        assert len(outcomes) >= 1
        assert outcomes[0]["rule_name"] == "stress_high_reduce_freq"

    def test_pid_controller(self) -> None:
        """A purely proportional controller with unit gain reproduces the error."""
        pid = ClosedLoopController.pid_controller(1.0, 0.0, 0.0)
        out = pid.update(5.0, 1.0)
        assert abs(out - 5.0) < 1e-10

    def test_pid_controller_with_negative_integral_gain_stays_in_range(self) -> None:
        """A reverse-acting integral is clamped to the output span instead of crashing."""
        pid = ClosedLoopController.pid_controller(0.0, -0.5, 0.0, -10.0, 10.0)
        outputs = [pid.update(1.0, 1.0) for _ in range(100)]
        assert outputs[0] == pytest.approx(-0.5)
        assert outputs[-1] == pytest.approx(-10.0)

    @pytest.mark.parametrize(("low", "high"), [(10.0, -10.0), (math.nan, 1.0), (0.0, math.nan)])
    def test_pid_controller_refuses_an_inverted_or_nan_range(self, low: float, high: float) -> None:
        """A range the native clamp would panic on is refused when the controller is built."""
        with pytest.raises(ValueError, match="output_min must not exceed output_max"):
            ClosedLoopController.pid_controller(1.0, 0.1, 0.0, low, high)

    def test_pid_controller_accepts_an_unbounded_range(self) -> None:
        """Infinite bounds are a valid clamp, so an unbounded controller is built and runs."""
        pid = ClosedLoopController.pid_controller(2.0, 0.0, 0.0, -math.inf, math.inf)
        assert pid.update(5.0, 1.0) == pytest.approx(10.0)

    @pytest.mark.parametrize(
        ("ki", "low", "high", "expected"),
        [
            (1.0, math.inf, math.inf, math.inf),
            (1.0, -math.inf, -math.inf, -math.inf),
            (math.inf, -math.inf, math.inf, math.inf),
        ],
    )
    def test_pid_controller_runs_where_the_integral_bound_is_undefined(
        self, ki: float, low: float, high: float, expected: float
    ) -> None:
        """Equal infinite bounds or an infinite gain over an infinite span run without crashing."""
        pid = ClosedLoopController.pid_controller(0.0, ki, 0.0, low, high)
        assert pid.update(1.0, 1.0) == expected

    def test_pid_controller_avoids_first_step_derivative_kick_and_refuses_nonfinite(self) -> None:
        """First-step and post-reset derivative is 0, and NaN/negative dt fail closed cleanly."""
        pid_d = ClosedLoopController.pid_controller(0.0, 0.0, 1.0, -10_000.0, 10_000.0)
        assert pid_d.update(5.0, 0.001) == pytest.approx(0.0)
        assert pid_d.update(6.0, 0.001) == pytest.approx(1000.0)
        pid_d.reset()
        assert pid_d.update(5.0, 0.001) == pytest.approx(0.0)

        pid = ClosedLoopController.pid_controller(1.0, 0.5, 0.1, -100.0, 100.0)
        assert pid.update(2.0, 0.1) == pytest.approx(2.1)
        with pytest.raises(ValueError, match="^error must be finite$"):
            pid.update(math.nan, 0.1)
        with pytest.raises(ValueError, match="^dt must be finite and non-negative$"):
            pid.update(2.0, -0.05)
        with pytest.raises(ValueError, match="^dt must be finite and non-negative$"):
            pid.update(2.0, math.nan)
        # Integral and prev_error must be unpoisoned after refused calls.
        assert pid.update(2.0, 0.1) == pytest.approx(2.2)


class TestBiometricsStaticMethods:
    """The Rust-delegating DSP static methods on BiometricsAnalyzer."""

    def test_phi_approximation(self) -> None:
        """Scaled copies produce a non-negative estimate."""
        sig = [math.sin(i * 0.3) for i in range(64)]
        phi = BiometricsAnalyzer.phi_approximation([sig, [s * 0.9 for s in sig]])
        assert isinstance(phi, float)
        assert phi >= 0.0

    def test_permutation_entropy_in_unit_range(self) -> None:
        """The entropy of a sine wave lies between zero and one."""
        sig = [math.sin(i * 0.3) for i in range(64)]
        pe = BiometricsAnalyzer.permutation_entropy(sig, order=3, delay=1)
        assert 0.0 <= pe <= 1.0

    def test_equal_numbers_of_rises_and_falls(self) -> None:
        """Two rises and two falls have unit entropy at order two."""
        signal = [0.0, 1.0, 0.0, 1.0, 0.0]
        assert BiometricsAnalyzer.permutation_entropy(signal, order=2) == pytest.approx(1.0)

    def test_permutation_entropy_constant_signal_is_low(self) -> None:
        """Repeated equal samples have little ordinal variation."""
        pe = BiometricsAnalyzer.permutation_entropy([5.0] * 64, order=3, delay=1)
        assert pe < 0.1

    def test_classify_artifact_clean(self) -> None:
        """A smooth oscillation receives a clean label."""
        sig = [math.sin(i * 0.3) for i in range(64)]
        assert BiometricsAnalyzer.classify_artifact(sig) == "Clean"

    def test_classify_artifact_keeps_physiological_alpha_clean(self) -> None:
        """20 µV, 10 Hz alpha at 256 Hz: the old slope rule called it a movement."""
        sig = [20 * math.sin(2 * math.pi * 10 * i / 256) for i in range(256)]
        assert BiometricsAnalyzer.classify_artifact(sig) == "Clean"

    def test_classify_artifact_returns_label(self) -> None:
        """The classifier returns a label for an isolated spike."""
        spike = [0.0] * 64
        spike[10] = 5000.0
        label = BiometricsAnalyzer.classify_artifact(spike)
        assert isinstance(label, str)
        assert label

    def test_heart_brain_coherence(self) -> None:
        """Cardiac and EEG series yield a bounded coupling score."""
        sig = [math.sin(i * 0.3) for i in range(64)]
        coherence = BiometricsAnalyzer.heart_brain_coherence([800, 810, 790, 805] * 4, sig)
        assert isinstance(coherence, float)
        assert 0.0 <= coherence <= 1.0

    def test_biquad_filter_processes_samples(self) -> None:
        """Check step response, recovery after NaN and invalid pole parameters."""
        bq = BiometricsAnalyzer.biquad_filter("lowpass", 256.0, 40.0)
        out = bq.process_sample(1.0)
        assert isinstance(out, float)
        # A lowpass settles a step input towards a finite value without NaN.
        for _ in range(50):
            out = bq.process_sample(1.0)
        assert math.isfinite(out)
        # Non-finite input resets state cleanly instead of poisoning subsequent samples.
        assert bq.process_sample(math.nan) == 0.0
        assert math.isfinite(bq.process_sample(1.0))
        # Invalid pole parameters fail closed with ValueError.
        with pytest.raises(ValueError, match="freq"):
            BiometricsAnalyzer.biquad_filter("lowpass", 256.0, 128.0, 0.707)
        with pytest.raises(ValueError, match="q"):
            BiometricsAnalyzer.biquad_filter("lowpass", 256.0, 40.0, -0.5)


class TestClosedLoopLifecycle:
    """Session-state transitions beyond start/stop."""

    def test_pause_and_resume(self) -> None:
        """A paused running session resumes in the running state."""
        eng = ClosedLoopController(calibration_s=0.0, cooldown_s=0.0)
        eng.start()
        eng.tick(1.0)
        assert eng.session_state == "running"
        eng.pause()
        assert eng.session_state == "paused"
        eng.resume()
        assert eng.session_state == "running"

    def test_adaptation_cycle(self) -> None:
        """Completing an adaptation returns the controller to running."""
        eng = ClosedLoopController(calibration_s=0.0, cooldown_s=0.0)
        eng.start()
        eng.tick(1.0)
        eng.begin_adaptation()
        assert eng.session_state == "adapting"
        eng.finish_adaptation()
        assert eng.session_state == "running"

    def test_reset_returns_to_idle(self) -> None:
        """Resetting a running session returns to idle."""
        eng = ClosedLoopController(calibration_s=0.0, cooldown_s=0.0)
        eng.start()
        eng.tick(1.0)
        eng.reset()
        assert eng.session_state == "idle"


class TestBiometricsPerformance:
    """HRV ingest and EEG band powers run on the streaming biometrics path."""

    def test_hrv_ingest_and_eeg_budget(self) -> None:
        """Measure 5,000 accepted intervals and 200 spectral calculations together."""
        eng = BiometricsAnalyzer(eeg_sample_rate=256.0, eeg_window=256)
        signal = [math.sin(2.0 * math.pi * 10.0 * i / 256.0) for i in range(256)]
        start = time.thread_time()
        for i in range(5_000):
            eng.add_rr_interval(800.0 + (i % 50))
        for _ in range(200):
            eng.eeg_band_powers(signal)
        elapsed = time.thread_time() - start
        assert elapsed < perf_budget(6.0), f"hrv+eeg too slow: {elapsed:.3f}s"
