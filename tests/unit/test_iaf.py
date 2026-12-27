# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test IAF
"""Tests for the Individual Alpha Frequency estimator.

Covers age-banded IAF estimation (Klimesch 1999, Grandy et al. 2013 age
decline), trait adjustments with clamping to 7.5–13.0 Hz, IAF-relative band
boundaries, EEG peak detection over the Rust path and the forced NumPy FFT
fallback including the no-alpha-bin guard, the cognitive-state entrainment
recommendation with its minimum clamp and rationale string, and an
estimate_iaf timing budget.

Rust path: py_detect_iaf.
"""

from __future__ import annotations

import math
import sys
import time

import numpy as np
import pytest

from fluctara.protocols import iaf as iaf_module
from fluctara.protocols.iaf import (
    CognitiveState,
    EntrainmentTarget,
    IAFProfile,
    detect_iaf_from_eeg,
    estimate_iaf,
    recommend,
)
from tests.unit._module_copy import fresh_copy
from tests.unit._perf_budget import perf_budget


class TestIAF:
    """Age-banded IAF estimation, EEG peak detection, and entrainment targets."""

    def test_estimate_iaf_child(self) -> None:
        """Young children receive the 8.0 Hz baseline estimate with 0.5 confidence."""
        p = estimate_iaf(4)
        assert p.iaf_hz == 8.0
        assert p.confidence == 0.5
        assert p.source == "estimated"
        assert p.age == 4

    def test_estimate_iaf_teenager(self) -> None:
        """Adolescents interpolate linearly towards the adult IAF peak."""
        p = estimate_iaf(14)
        assert p.iaf_hz == 9.2

    def test_estimate_iaf_adult(self) -> None:
        """Adults follow the gradual post-20 age decline."""
        p = estimate_iaf(40)
        assert p.iaf_hz == 9.7

    def test_estimate_iaf_elderly(self) -> None:
        """Older adults continue declining at 0.015 Hz per year."""
        p = estimate_iaf(80)
        assert p.iaf_hz == 9.1

    def test_estimate_iaf_with_traits(self) -> None:
        """Positive trait offsets raise the estimate and confidence."""
        p = estimate_iaf(30, traits=["meditation_experienced", "athlete"])
        assert p.iaf_hz == 10.35
        assert p.confidence == 0.6

    def test_estimate_iaf_with_negative_traits(self) -> None:
        """Negative trait offsets lower the estimated IAF."""
        p = estimate_iaf(30, traits=["adhd", "anxiety_prone"])
        assert p.iaf_hz == 9.05

    def test_estimate_iaf_clamps(self) -> None:
        """Extreme ages and traits stay clamped to 7.5–13.0 Hz."""
        p = estimate_iaf(200, traits=["adhd", "anxiety_prone"])
        assert p.iaf_hz >= 7.5
        p2 = estimate_iaf(5, traits=["high_cognitive", "meditation_experienced", "athlete"])
        assert p2.iaf_hz <= 13.0

    def test_estimate_iaf_unknown_trait(self) -> None:
        """Unrecognised traits leave the frequency unchanged while keeping trait confidence."""
        p = estimate_iaf(30, traits=["unknown_trait"])
        assert p.confidence == 0.6

    def test_estimate_iaf_age_6(self) -> None:
        """Age six sits at the lower boundary of the childhood plateau."""
        p = estimate_iaf(6)
        assert p.iaf_hz == 8.0

    def test_estimate_iaf_age_20(self) -> None:
        """Age twenty enters the adult decline branch at exactly 10.0 Hz."""
        p = estimate_iaf(20)
        # age >= 20 takes the else branch: 10.0 - 0.015*(20-20) = 10.0
        assert p.iaf_hz == 10.0

    def test_iaf_profile_bands(self) -> None:
        """Band boundaries scale relative to the profile's IAF."""
        p = IAFProfile(iaf_hz=10.0, confidence=0.9, source="eeg")
        bands = p.bands
        assert "theta" in bands
        assert "lower_alpha" in bands
        assert "upper_alpha" in bands
        assert "beta" in bands
        assert bands["theta"] == (4.0, 8.0)
        assert bands["lower_alpha"] == (8.0, 10.0)
        assert bands["upper_alpha"] == (10.0, 12.0)

    def test_detect_iaf_from_eeg(self) -> None:
        """A clean 10 Hz sine wave yields a measured EEG alpha peak near 10 Hz."""
        rng = np.random.default_rng(42)
        sr = 256.0
        t = np.arange(0, 2, 1 / sr)
        signal = np.sin(2 * np.pi * 10 * t) + 0.1 * rng.normal(size=len(t))
        p = detect_iaf_from_eeg(signal, sample_rate=sr)
        assert abs(p.iaf_hz - 10.0) < 1.0
        assert p.source == "eeg_measured"
        assert p.confidence > 0.5

    def test_detect_iaf_from_eeg_no_alpha(self) -> None:
        """Short silent EEG input still returns a valid IAFProfile."""
        signal = np.zeros(10)
        p = detect_iaf_from_eeg(signal, sample_rate=256.0)
        assert isinstance(p, IAFProfile)

    def test_recommend_relaxation(self) -> None:
        """Relaxation targets the user's IAF on a 200 Hz carrier for 20 minutes."""
        p = IAFProfile(iaf_hz=10.0, confidence=0.9, source="eeg")
        target = recommend(p, CognitiveState.RELAXATION)
        assert isinstance(target, EntrainmentTarget)
        assert target.frequency_hz == 10.0
        assert target.carrier_hz == 200
        assert target.duration_min == 20

    def test_recommend_sleep(self) -> None:
        """Sleep targets IAF minus 7 Hz on a 100 Hz carrier for 30 minutes."""
        p = IAFProfile(iaf_hz=10.0, confidence=0.9, source="eeg")
        target = recommend(p, CognitiveState.SLEEP)
        assert target.frequency_hz == 3.0
        assert target.duration_min == 30
        assert target.carrier_hz == 100

    def test_recommend_focus(self) -> None:
        """Focus targets IAF plus 2 Hz."""
        p = IAFProfile(iaf_hz=10.0, confidence=0.9, source="eeg")
        target = recommend(p, CognitiveState.FOCUS)
        assert target.frequency_hz == 12.0

    def test_recommend_meditation(self) -> None:
        """Meditation targets IAF minus 2 Hz."""
        p = IAFProfile(iaf_hz=10.0, confidence=0.9, source="eeg")
        target = recommend(p, CognitiveState.MEDITATION)
        assert target.frequency_hz == 8.0

    def test_recommend_creativity(self) -> None:
        """Creativity targets IAF minus 1 Hz."""
        p = IAFProfile(iaf_hz=10.0, confidence=0.9, source="eeg")
        target = recommend(p, CognitiveState.CREATIVITY)
        assert target.frequency_hz == 9.0

    def test_recommend_memory(self) -> None:
        """Memory targets IAF plus 1 Hz."""
        p = IAFProfile(iaf_hz=10.0, confidence=0.9, source="eeg")
        target = recommend(p, CognitiveState.MEMORY)
        assert target.frequency_hz == 11.0

    def test_recommend_min_clamp(self) -> None:
        """Negative IAF offsets clamp at the 0.5 Hz minimum frequency."""
        p = IAFProfile(iaf_hz=7.5, confidence=0.9, source="eeg")
        target = recommend(p, CognitiveState.SLEEP)
        assert target.frequency_hz == 0.5

    def test_rationale_string(self) -> None:
        """Positive offsets appear with a leading plus sign in the rationale."""
        p = IAFProfile(iaf_hz=10.0, confidence=0.9, source="eeg")
        target = recommend(p, CognitiveState.FOCUS)
        assert "IAF 10.0 Hz" in target.rationale
        assert "+2.0" in target.rationale

    def test_rationale_negative_offset(self) -> None:
        """Negative offsets appear with a leading minus sign in the rationale."""
        p = IAFProfile(iaf_hz=10.0, confidence=0.9, source="eeg")
        target = recommend(p, CognitiveState.SLEEP)
        assert "-7.0" in target.rationale


class TestNumpyDetectFallback:
    """Force the NumPy FFT peak detector (Rust disabled) and its no-alpha guard."""

    def test_numpy_detects_alpha_peak(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Absent compiled engine falls back to NumPy and detects a 10 Hz alpha peak."""
        without = fresh_copy(iaf_module, monkeypatch, modules={"fluctara_engine": None})
        assert without._HAS_RUST is False
        monkeypatch.setattr(iaf_module, "_HAS_RUST", False)
        rng = np.random.default_rng(7)
        sr = 256.0
        t = np.arange(0, 2, 1 / sr)
        signal = np.sin(2 * np.pi * 10 * t) + 0.1 * rng.normal(size=len(t))
        p = detect_iaf_from_eeg(signal, sample_rate=sr)
        assert abs(p.iaf_hz - 10.0) < 1.0
        assert p.source == "eeg_measured"
        assert 0.5 <= p.confidence <= 0.95

    def test_numpy_no_alpha_bin_returns_default(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Signals with no FFT bin inside 7–13 Hz return the default 10.0 Hz profile."""
        monkeypatch.setattr(iaf_module, "_HAS_RUST", False)
        # 4 samples at 256 Hz → rfft bins at 0/64/128 Hz, none inside 7–13 Hz.
        p = detect_iaf_from_eeg(np.zeros(4), sample_rate=256.0)
        assert p.source == "default"
        assert p.iaf_hz == 10.0
        assert p.confidence == 0.3

    def test_rust_numpy_peak_parity(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Compiled engine and NumPy fallback find the same alpha peak within 1 Hz."""
        rng = np.random.default_rng(11)
        sr = 256.0
        t = np.arange(0, 2, 1 / sr)
        signal = np.sin(2 * np.pi * 10 * t) + 0.05 * rng.normal(size=len(t))
        rust_p = detect_iaf_from_eeg(signal, sample_rate=sr)
        monkeypatch.setattr(iaf_module, "_HAS_RUST", False)
        numpy_p = detect_iaf_from_eeg(signal, sample_rate=sr)
        assert abs(rust_p.iaf_hz - numpy_p.iaf_hz) < 1.0

    def test_numpy_aperiodic_noise_rarely_shows_alpha(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """8 s of white, pink and brown noise: the uncorrected detector found alpha in ~all."""
        monkeypatch.setattr(iaf_module, "_HAS_RUST", False)
        rng = np.random.default_rng(2026)
        detected = [
            detect_iaf_from_eeg(_colored_noise(rng, exponent), sample_rate=256.0).source
            for exponent in (0.0, 1.0, 2.0)
            for _ in range(30)
        ].count("eeg_measured")
        assert detected <= 4

    def test_numpy_finds_alpha_on_a_pink_background(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Aperiodic-corrected NumPy detection locates narrowband peaks above pink noise."""
        monkeypatch.setattr(iaf_module, "_HAS_RUST", False)
        rng = np.random.default_rng(5)
        t = np.arange(2048) / 256.0
        for hz in (9.3, 10.4, 11.6):
            signal = _colored_noise(rng, 1.0) + 1.5 * np.sin(2 * np.pi * hz * t)
            p = detect_iaf_from_eeg(signal, sample_rate=256.0)
            assert p.source == "eeg_measured"
            assert abs(p.iaf_hz - hz) < 0.15

    def test_numpy_non_finite_samples_are_not_detected(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """NaN samples abort peak detection and return the default profile."""
        monkeypatch.setattr(iaf_module, "_HAS_RUST", False)
        signal = np.sin(2 * np.pi * 10 * np.arange(512) / 256.0)
        signal[100] = np.nan
        assert detect_iaf_from_eeg(signal, sample_rate=256.0).source == "default"

    def test_numpy_without_background_bins_falls_back(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Fewer than four aperiodic background bins fall back to the default profile."""
        monkeypatch.setattr(iaf_module, "_HAS_RUST", False)
        # 16 samples at 30 Hz: three alpha bins but only three background bins.
        signal = np.sin(2 * np.pi * 10 * np.arange(16) / 30.0)
        assert detect_iaf_from_eeg(signal, sample_rate=30.0).source == "default"

    def test_numpy_silent_alpha_band_falls_back(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """All-zero EEG frames return the default profile instead of dividing by zero."""
        monkeypatch.setattr(iaf_module, "_HAS_RUST", False)
        assert detect_iaf_from_eeg(np.zeros(512), sample_rate=256.0).source == "default"

    @pytest.mark.skipif(not iaf_module._HAS_RUST, reason="requires the Rust extension")
    def test_rust_and_numpy_agree_exactly(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Compiled engine and NumPy fallback agree identically across coloured noise and sines."""
        rng = np.random.default_rng(99)
        t = np.arange(2048) / 256.0
        signals = [_colored_noise(rng, exponent) for exponent in (0.0, 1.0, 2.0) for _ in range(5)]
        signals += [_colored_noise(rng, 1.0) + a * np.sin(2 * np.pi * 10.3 * t) for a in (0.5, 1.5)]
        signals += [np.sin(2 * np.pi * 10 * np.arange(256) / 256.0)]
        compiled = [detect_iaf_from_eeg(s, sample_rate=256.0) for s in signals]
        monkeypatch.setattr(iaf_module, "_HAS_RUST", False)
        python = [detect_iaf_from_eeg(s, sample_rate=256.0) for s in signals]
        assert [(p.iaf_hz, p.confidence, p.source) for p in python] == [
            (p.iaf_hz, p.confidence, p.source) for p in compiled
        ]

    @pytest.mark.parametrize("bad_sr", [0.0, -256.0, float("nan"), float("inf"), float("-inf")])
    def test_numpy_non_positive_and_non_finite_sample_rates_fall_back(
        self, monkeypatch: pytest.MonkeyPatch, bad_sr: float
    ) -> None:
        """Non-positive or non-finite sample rates return the default fallback without crashing."""
        monkeypatch.setattr(iaf_module, "_HAS_RUST", False)
        signal = np.sin(2 * np.pi * 10 * np.arange(512) / 256.0)
        p = detect_iaf_from_eeg(signal, sample_rate=bad_sr)
        assert (p.iaf_hz, p.confidence, p.source) == (10.0, 0.3, "default")

    @pytest.mark.parametrize(
        "extreme_sr",
        [1e20, 1e308, 1e-308, sys.float_info.min, math.nextafter(0.0, 1.0)],
    )
    def test_numpy_extreme_sample_rates_do_not_overflow(
        self, monkeypatch: pytest.MonkeyPatch, extreme_sr: float
    ) -> None:
        """Huge or subnormal sample rates fall back cleanly instead of overflowing Welch sizes."""
        monkeypatch.setattr(iaf_module, "_HAS_RUST", False)
        signal = np.sin(2 * np.pi * 10 * np.arange(512) / 256.0)
        p = detect_iaf_from_eeg(signal, sample_rate=extreme_sr)
        assert (p.iaf_hz, p.confidence, p.source) == (10.0, 0.3, "default")

    @pytest.mark.skipif(not iaf_module._HAS_RUST, reason="requires the Rust extension")
    @pytest.mark.parametrize(
        "edge_sr",
        [0.0, -256.0, float("nan"), float("inf"), 1e20, 1e308, 1e-308],
    )
    def test_rust_and_numpy_agree_on_invalid_and_extreme_sample_rates(
        self, monkeypatch: pytest.MonkeyPatch, edge_sr: float
    ) -> None:
        """Compiled Rust and NumPy fallback return the same default fallback on edge rates."""
        signal = np.sin(2 * np.pi * 10 * np.arange(512) / 256.0)
        compiled = detect_iaf_from_eeg(signal, sample_rate=edge_sr)
        monkeypatch.setattr(iaf_module, "_HAS_RUST", False)
        python = detect_iaf_from_eeg(signal, sample_rate=edge_sr)
        assert (compiled.iaf_hz, compiled.confidence, compiled.source) == (10.0, 0.3, "default")
        assert (python.iaf_hz, python.confidence, python.source) == (10.0, 0.3, "default")


def _colored_noise(rng: np.random.Generator, exponent: float, n: int = 2048) -> np.ndarray:
    """Gaussian noise of 8 s at 256 Hz shaped to power ∝ 1/f^exponent."""
    spectrum = np.fft.rfft(rng.standard_normal(n))
    freqs = np.fft.rfftfreq(n, d=1 / 256.0)
    freqs[0] = freqs[1]
    return 10.0 * np.fft.irfft(spectrum / freqs ** (exponent / 2), n)


class TestIAFPerformance:
    """Age/trait estimation is a hot personalisation call; keep it cheap."""

    def test_estimate_iaf_budget(self) -> None:
        """9,900 IAF estimates complete well inside the processor-time budget."""
        start = time.thread_time()
        for age in range(1, 100):
            for _ in range(100):
                estimate_iaf(age, traits=["athlete", "adhd"])
        elapsed = time.thread_time() - start
        assert elapsed < perf_budget(3.0), f"estimate_iaf too slow: {elapsed:.3f}s for 9900 calls"
