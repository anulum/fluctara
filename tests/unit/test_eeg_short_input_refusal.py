# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Short EEG Signal Refusal Tests
"""Verify that short EEG signals raise ValueError rather than a Rust PanicException."""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import pytest

from fluctara.biometrics.processing import (
    MAX_RATE_PROCESSORS,
    BiometricsAnalyzer,
    band_power_window,
)


def _alpha_sine(rate: float, n: int) -> list[float]:
    return [20.0 * math.sin(2.0 * math.pi * 10.0 * i / rate) for i in range(n)]


@pytest.mark.parametrize("length", [0, 1, 64, 255])
def test_eeg_band_powers_refuses_short_signal_at_default_rate(length: int) -> None:
    """Short input at the configured 256 Hz raises ValueError, never PanicException."""
    analyzer = BiometricsAnalyzer()
    signal = _alpha_sine(256.0, length)
    with pytest.raises(ValueError, match=rf"{length}.*256-sample window at 256 Hz"):
        analyzer.eeg_band_powers(signal)
    with pytest.raises(ValueError, match=rf"{length}.*256-sample window at 256 Hz"):
        analyzer.eeg_band_powers(signal, sample_rate=256.0)
    assert analyzer.eeg_rate_processor_count == 0


@pytest.mark.parametrize("rate", [64, 100, 125, 200, 250, 256, 500, 1000, 1024, 2048, 4096])
def test_eeg_band_powers_refuses_one_sample_short_at_every_rate(rate: int) -> None:
    """Every accepted rate refuses window - 1 with ValueError and accepts window samples."""
    analyzer = BiometricsAnalyzer()
    window = band_power_window(float(rate))

    with pytest.raises(ValueError, match=rf"{window - 1}.*{window}-sample window at {rate} Hz"):
        analyzer.eeg_band_powers(_alpha_sine(float(rate), window - 1), sample_rate=rate)

    # A refused short call must not populate the rate-processor cache.
    assert analyzer.eeg_rate_processor_count == 0

    powers = analyzer.eeg_band_powers(_alpha_sine(float(rate), window), sample_rate=rate)
    assert powers["dominant"] == "Alpha"


def test_eeg_band_powers_custom_configured_window_is_enforced() -> None:
    """Configured eeg_window governs default/matching rate; overrides use band_power_window."""
    analyzer_500 = BiometricsAnalyzer(eeg_sample_rate=500.0, eeg_window=512)
    with pytest.raises(ValueError, match=r"511.*512-sample window at 500 Hz"):
        analyzer_500.eeg_band_powers(_alpha_sine(500.0, 511))
    with pytest.raises(ValueError, match=r"511.*512-sample window at 500 Hz"):
        analyzer_500.eeg_band_powers(_alpha_sine(500.0, 511), sample_rate=500.0)
    assert analyzer_500.eeg_band_powers(_alpha_sine(500.0, 512))["dominant"] == "Alpha"
    assert analyzer_500.eeg_rate_processor_count == 0

    analyzer_128 = BiometricsAnalyzer(eeg_sample_rate=256.0, eeg_window=128)
    with pytest.raises(ValueError, match=r"127.*128-sample window at 256 Hz"):
        analyzer_128.eeg_band_powers(_alpha_sine(256.0, 127))
    assert analyzer_128.eeg_band_powers(_alpha_sine(256.0, 128))["dominant"] == "Alpha"
    with pytest.raises(ValueError, match=r"511.*512-sample window at 500 Hz"):
        analyzer_128.eeg_band_powers(_alpha_sine(500.0, 511), sample_rate=500.0)
    assert analyzer_128.eeg_rate_processor_count == 0


def test_eeg_band_powers_numpy_integer_rate_short_signal_refused() -> None:
    """NumPy integer sample rates receive the same ValueError refusal on short signals."""
    analyzer = BiometricsAnalyzer()
    with pytest.raises(ValueError, match=r"511.*512-sample window at 500 Hz"):
        analyzer.eeg_band_powers(_alpha_sine(500.0, 511), sample_rate=np.int64(500))
    assert analyzer.eeg_rate_processor_count == 0


@pytest.mark.parametrize("bad_rate", [0.0, -5.0, math.nan, math.inf, 63.9, 4096.1, True], ids=repr)
def test_invalid_sample_rate_still_checked_before_signal_length(bad_rate: Any) -> None:
    """An invalid sample_rate raises the rate ValueError even when signal is empty."""
    analyzer = BiometricsAnalyzer()
    with pytest.raises(ValueError, match="EEG sample rate"):
        analyzer.eeg_band_powers([], sample_rate=bad_rate)
    with pytest.raises(ValueError, match="EEG sample rate"):
        analyzer.eeg_peak_frequency([], sample_rate=bad_rate)


def test_short_signal_refusal_does_not_evict_cached_rate_processors() -> None:
    """Refusing short inputs at new rates leaves existing LRU rate processors intact."""
    analyzer = BiometricsAnalyzer()
    warm_rates = [200.0 + float(k) for k in range(MAX_RATE_PROCESSORS)]
    for rate in warm_rates:
        analyzer.eeg_band_powers(_alpha_sine(rate, band_power_window(rate)), sample_rate=rate)
    assert analyzer.eeg_rate_processor_count == MAX_RATE_PROCESSORS
    before_keys = list(analyzer._rate_processors.keys())

    for offset in range(1, 5):
        cold_rate = 500.0 + float(offset)
        with pytest.raises(ValueError, match=r"10.*512-sample window"):
            analyzer.eeg_band_powers([0.0] * 10, sample_rate=cold_rate)
        with pytest.raises(ValueError, match=r"10.*512-sample window"):
            analyzer.eeg_peak_frequency([0.0] * 10, sample_rate=cold_rate)

    assert list(analyzer._rate_processors.keys()) == before_keys


@pytest.mark.parametrize("length", [0, 1, 64, 255])
def test_eeg_peak_frequency_refuses_short_signal_at_default_window(length: int) -> None:
    """Short input to eeg_peak_frequency raises ValueError rather than PanicException."""
    analyzer = BiometricsAnalyzer()
    signal = _alpha_sine(256.0, length)
    with pytest.raises(ValueError, match=rf"{length}.*256-sample window at 256 Hz"):
        analyzer.eeg_peak_frequency(signal)
    with pytest.raises(ValueError, match=rf"{length}.*256-sample window at 256 Hz"):
        analyzer.eeg_peak_frequency(signal, sample_rate=256.0)
    assert analyzer.eeg_rate_processor_count == 0


@pytest.mark.parametrize("rate", [64, 100, 125, 200, 250, 256, 500, 1000, 1024, 2048, 4096])
def test_eeg_peak_frequency_refuses_one_sample_short_at_every_rate(rate: int) -> None:
    """Every accepted rate refuses window - 1 on eeg_peak_frequency without caching."""
    analyzer = BiometricsAnalyzer()
    window = band_power_window(float(rate))

    with pytest.raises(ValueError, match=rf"{window - 1}.*{window}-sample window at {rate} Hz"):
        analyzer.eeg_peak_frequency(_alpha_sine(float(rate), window - 1), sample_rate=rate)

    assert analyzer.eeg_rate_processor_count == 0

    peak = analyzer.eeg_peak_frequency(_alpha_sine(float(rate), window), sample_rate=rate)
    assert peak == pytest.approx(10.0, abs=1.0)


def test_eeg_peak_frequency_accepts_exact_window_and_custom_window() -> None:
    """Exact configured window succeeds on both default and custom BiometricsAnalyzer."""
    default_analyzer = BiometricsAnalyzer()
    peak = default_analyzer.eeg_peak_frequency(_alpha_sine(256.0, 256))
    assert peak == pytest.approx(10.0, abs=1.0)

    custom_analyzer = BiometricsAnalyzer(eeg_sample_rate=500.0, eeg_window=512)
    with pytest.raises(ValueError, match=r"511.*512-sample window at 500 Hz"):
        custom_analyzer.eeg_peak_frequency(_alpha_sine(500.0, 511))
    custom_peak = custom_analyzer.eeg_peak_frequency(_alpha_sine(500.0, 512))
    assert custom_peak == pytest.approx(10.0, abs=1.0)
    assert custom_analyzer.eeg_rate_processor_count == 0
