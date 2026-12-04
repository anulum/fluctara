# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Pyo3 Wave2 Bindings
"""Tests for Wave 2+3 PyO3 bindings — requires Rust extension built."""

from __future__ import annotations

import math

import pytest

try:
    import fluctara_engine

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False

pytestmark = pytest.mark.skipif(not _HAS_RUST, reason="Rust extension not built")


class TestPyO3PermutationEntropy:
    def test_constant_signal(self) -> None:
        pe = fluctara_engine.py_permutation_entropy([5.0] * 50, 3, 1)
        assert pe < 0.01

    def test_monotonic(self) -> None:
        pe = fluctara_engine.py_permutation_entropy(list(range(50)), 3, 1)
        assert pe < 0.01

    def test_sine_bounded(self) -> None:
        signal = [math.sin(0.3 * i) for i in range(100)]
        pe = fluctara_engine.py_permutation_entropy(signal, 3, 1)
        assert 0 <= pe <= 1.0

    def test_order_4(self) -> None:
        signal = [math.sin(0.37 * i) for i in range(200)]
        pe = fluctara_engine.py_permutation_entropy(signal, 4, 1)
        assert 0 <= pe <= 1.0


class TestPyO3PhaseLockingValue:
    def test_perfect_sync(self) -> None:
        phase = [0.1 * i for i in range(100)]
        plv = fluctara_engine.py_phase_locking_value(phase, phase)
        assert abs(plv - 1.0) < 1e-6

    def test_constant_offset(self) -> None:
        a = [0.1 * i for i in range(100)]
        b = [0.1 * i + 0.5 for i in range(100)]
        plv = fluctara_engine.py_phase_locking_value(a, b)
        assert abs(plv - 1.0) < 1e-6

    def test_bounded(self) -> None:
        a = [float(i) for i in range(50)]
        b = [float(-i) for i in range(50)]
        plv = fluctara_engine.py_phase_locking_value(a, b)
        assert 0 <= plv <= 1.0


class TestPyO3HeartBrainCoherence:
    def test_correlated_signals(self) -> None:
        rr = [800 + 50 * math.sin(0.2 * i) for i in range(60)]
        alpha = [10 + 3 * math.sin(0.2 * i + 0.1) for i in range(60)]
        hbc = fluctara_engine.py_heart_brain_coherence(rr, alpha)
        assert hbc > 0.5

    def test_insufficient_data(self) -> None:
        hbc = fluctara_engine.py_heart_brain_coherence([800] * 5, [10] * 5)
        assert hbc == 0.0

    def test_bounded(self) -> None:
        rr = [900 + i for i in range(30)]
        alpha = [5 - 0.1 * i for i in range(30)]
        hbc = fluctara_engine.py_heart_brain_coherence(rr, alpha)
        assert 0 <= hbc <= 1.0


class TestPyO3ClassifyArtifact:
    def test_clean(self) -> None:
        signal = [5 * math.sin(2 * math.pi * 10 * i / 256) for i in range(256)]
        result = fluctara_engine.py_classify_artifact(signal, 256.0)
        assert result == "Clean"

    def test_movement(self) -> None:
        signal = [0.0] * 64
        signal[31] = 300.0
        result = fluctara_engine.py_classify_artifact(signal, 256.0)
        assert result == "Movement"

    def test_clean_alpha_at_physiological_amplitude_is_not_movement(self) -> None:
        """A clean 10 Hz alpha of 50 µV peaks at about 3,100 µV/s, over the old 500 µV/s rule."""
        for rate in (256.0, 500.0):
            signal = [50 * math.sin(2 * math.pi * 10 * i / rate) for i in range(512)]
            assert fluctara_engine.py_classify_artifact(signal, rate) == "Clean"

    def test_step_on_alpha_is_movement(self) -> None:
        """A 300 µV step on the same alpha is an outlier among the window's own steps."""
        signal = [50 * math.sin(2 * math.pi * 10 * i / 256) for i in range(512)]
        signal[300:] = [value + 300.0 for value in signal[300:]]
        assert fluctara_engine.py_classify_artifact(signal, 256.0) == "Movement"

    def test_non_power_of_two_window_runs_spectral_classification(self) -> None:
        """500-sample (2 s @ 250 Hz) epochs are zero-padded rather than falling back to Clean."""
        muscle = [45.0 * math.sin(2 * math.pi * 50.0 * i / 250.0) for i in range(500)]
        blink = [65.0 * math.sin(2 * math.pi * 2.0 * i / 250.0) for i in range(500)]
        assert fluctara_engine.py_classify_artifact(muscle, 250.0) == "Muscle"
        assert fluctara_engine.py_classify_artifact(blink, 250.0) == "Blink"


class TestPyO3WelchPSD:
    def test_basic_peak(self) -> None:
        sr = 256.0
        signal = [math.sin(2 * math.pi * 10 * i / sr) for i in range(1024)]
        freqs, psd = fluctara_engine.py_welch_psd(signal, sr, 256, 0.5)
        assert len(freqs) == 129
        assert len(psd) == 129
        # Find peak
        peak_idx = max(range(1, len(psd)), key=lambda i: psd[i])
        assert abs(freqs[peak_idx] - 10.0) < 2.0

    def test_all_nonnegative(self) -> None:
        signal = [math.sin(2 * math.pi * 15 * i / 256) for i in range(1024)]
        _, psd = fluctara_engine.py_welch_psd(signal, 256.0, 256, 0.5)
        assert all(p >= 0 for p in psd)

    def test_rejects_degenerate_segment_len_rate_and_overlap(self) -> None:
        """py_welch_psd raises ValueError for segment_len < 4, bad rate, short input, or overlap."""
        sig = [1.0, 2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0]
        for bad_seg in (0, 1, 2, 3, 6):
            with pytest.raises(ValueError, match="segment_len"):
                fluctara_engine.py_welch_psd(sig, 256.0, bad_seg, 0.5)
        with pytest.raises(ValueError, match="sample_rate"):
            fluctara_engine.py_welch_psd(sig, 0.0, 4, 0.5)
        with pytest.raises(ValueError, match="sample_rate"):
            fluctara_engine.py_welch_psd(sig, float("nan"), 4, 0.5)
        with pytest.raises(ValueError, match="shorter"):
            fluctara_engine.py_welch_psd([1.0, 2.0], 256.0, 4, 0.5)
        with pytest.raises(ValueError, match="overlap"):
            fluctara_engine.py_welch_psd(sig, 256.0, 4, 1.0)


class TestPyO3EEGProcessorExtended:
    def test_spectral_entropy(self) -> None:
        proc = fluctara_engine.RustEEGProcessor(256.0, 256)
        signal = [math.sin(2 * math.pi * 10 * i / 256) for i in range(256)]
        se = proc.spectral_entropy(signal)
        assert se >= 0

    def test_spectral_slope(self) -> None:
        proc = fluctara_engine.RustEEGProcessor(256.0, 256)
        signal = [
            math.sin(2 * math.pi * 5 * i / 256) * 4
            + math.sin(2 * math.pi * 10 * i / 256) * 1
            + math.sin(2 * math.pi * 20 * i / 256) * 0.5
            for i in range(256)
        ]
        slope = proc.spectral_slope(signal)
        assert slope < 0  # pink-like → negative slope
