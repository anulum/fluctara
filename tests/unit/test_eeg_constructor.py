# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EEG constructor validation
"""Exercise both public EEG constructors against the compiled engine."""

from __future__ import annotations

import math

import pytest
from fluctara_engine import RustEEGProcessor

from fluctara.biometrics.processing import BiometricsAnalyzer


@pytest.mark.parametrize("rate", [0.0, -0.0, -1.0, math.inf, -math.inf, math.nan])
def test_invalid_rate(rate: float) -> None:
    """Reject rates that cannot define a positive finite sampling frequency."""
    with pytest.raises(ValueError, match="sample_rate"):
        BiometricsAnalyzer(eeg_sample_rate=rate)
    with pytest.raises(ValueError, match="sample_rate"):
        RustEEGProcessor(sample_rate=rate)


@pytest.mark.parametrize("window", [-1, 0, 3, 255, 1 << 62])
def test_invalid_window(window: int) -> None:
    """Refuse invalid plans before FFT assertions or allocation."""
    with pytest.raises(ValueError, match="window"):
        BiometricsAnalyzer(eeg_window=window)
    with pytest.raises(ValueError, match="window"):
        RustEEGProcessor(window_size=window)


@pytest.mark.parametrize("window", [1, 2])
def test_minimum_windows(window: int) -> None:
    """Keep the two smallest power-of-two plans usable."""
    signal = [0.0] * window
    assert BiometricsAnalyzer(eeg_window=window).eeg_peak_frequency(signal) is None
    assert RustEEGProcessor(window_size=window).peak_frequency(signal) is None


def test_configured_rate() -> None:
    """The live rate override limits do not constrain the configured rate."""
    signal = [math.sin(2 * math.pi * 8 * i / 32) for i in range(32)]
    analyzer = BiometricsAnalyzer(eeg_sample_rate=32.0, eeg_window=32)
    processor = RustEEGProcessor(sample_rate=32.0, window_size=32)
    assert analyzer.eeg_peak_frequency(signal) == processor.peak_frequency(signal) == 8.0
