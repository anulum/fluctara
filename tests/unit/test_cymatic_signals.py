# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cymatics exact signal tests
"""Public sampled-tone and spectrum behaviour, including explicit silence."""

from __future__ import annotations

import math

import numpy as np
import pytest

from fluctara.cymatics.contracts import OscilloscopeRequest, SpectrumRequest
from fluctara.cymatics.signals import oscilloscope, spectrum


def test_trace_has_exact_clock_default_weights_peak_and_rms() -> None:
    """A bin-centred tone uses excluded endpoints and equal default tone weights."""
    result = oscilloscope(
        OscilloscopeRequest(frequencies=[4.0], sample_rate=16, duration_ms=1000.0)
    )
    expected = [math.sin(2 * math.pi * 4 * i / 16) for i in range(16)]
    np.testing.assert_allclose(result["data"], expected, atol=1e-15)
    assert result["samples"] == 16
    assert result["peak"] == 1.0
    assert result["rms"] == pytest.approx(math.sqrt(0.5))
    assert result["source"] == "generated_tones"
    mixture = oscilloscope(
        OscilloscopeRequest(frequencies=[2.0, 4.0], sample_rate=16, duration_ms=1000.0)
    )
    expected_mix = [
        0.5 * (math.sin(math.pi * i / 4) + math.sin(math.pi * i / 2)) for i in range(16)
    ]
    np.testing.assert_allclose(mixture["data"], expected_mix, atol=1e-15)


def test_signed_trace_weights_and_zero_amplitude_remain_real() -> None:
    """Negative weights invert actual samples and zero weight produces exact silence."""
    req = OscilloscopeRequest(
        frequencies=[4.0], amplitudes=[-0.5], sample_rate=16, duration_ms=1000.0
    )
    result = oscilloscope(req)
    assert result["data"][1] == -0.5
    assert result["peak"] == 0.5
    quiet = oscilloscope(OscilloscopeRequest(frequencies=[4.0], amplitudes=[0.0]))
    assert quiet["peak"] == quiet["rms"] == 0.0
    assert set(quiet["data"]) == {0.0}


def test_spectrum_generated_tones_are_deterministic_bin_centred_and_finite() -> None:
    """An explicit one-second example has its true 4 Hz FFT peak and finite floor."""
    req = SpectrumRequest(frequencies=[4.0], sample_rate=16)
    result = spectrum(req)
    assert result == spectrum(req)
    assert result["frequency_bins"] == [float(i) for i in range(9)]
    assert result["peak_frequency"] == 4.0
    assert result["peak_magnitude_db"] == 0.0
    assert all(math.isfinite(v) and -240 <= v <= 0 for v in result["magnitude_db"])
    assert result["source"] == "generated_tones"


def test_spectrum_supplied_signal_and_zero_signal_have_truthful_sources() -> None:
    """Silence has no peak, while supplied PCM retains its actual known FFT peak."""
    quiet = spectrum(SpectrumRequest(signal=[0.0] * 16, sample_rate=16))
    assert quiet["magnitude_db"] == [-240.0] * 9
    assert quiet["peak_frequency"] is None
    assert quiet["peak_magnitude_db"] == -240.0
    assert quiet["source"] == "supplied_signal"
    signal = [math.sin(math.pi * i / 2) for i in range(16)]
    measured = spectrum(SpectrumRequest(signal=signal, sample_rate=16))
    assert measured["peak_frequency"] == 4.0
    assert measured["source"] == "supplied_signal"
    assert max(spectrum(SpectrumRequest(frequencies=[1000.0]))["frequency_bins"]) <= 20000.0
