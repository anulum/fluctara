# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Rate Normalisation
"""Exercise polyphase resampling across device-rate ratios and its guards."""

from __future__ import annotations

import numpy as np
import pytest

from fluctara.normalisation.resample import resample_to


def _sine(rate: float, freq: float = 10.0, seconds: float = 4.0) -> np.ndarray:
    time = np.arange(int(seconds * rate)) / rate
    return 30.0 * np.sin(2 * np.pi * freq * time)


def test_equal_rates_pass_through_as_float64() -> None:
    signal = _sine(256.0).astype(np.float32)
    out = resample_to(signal, 256.0, 256.0)
    assert out.dtype == np.float64
    assert out.shape == signal.shape


def test_upsample_lengthens_by_ratio() -> None:
    signal = _sine(250.0)
    out = resample_to(signal, 250.0, 256.0)
    assert out.shape[0] == round(signal.shape[0] * 256 / 250)


def test_downsample_shortens_by_ratio() -> None:
    signal = _sine(256.0)
    out = resample_to(signal, 256.0, 128.0)
    assert out.shape[0] == signal.shape[0] // 2


def test_resampled_signal_preserves_dominant_frequency() -> None:
    signal = _sine(250.0, freq=10.0)
    out = resample_to(signal, 250.0, 256.0)
    freqs = np.fft.rfftfreq(out.shape[0], 1.0 / 256.0)
    peak = freqs[int(np.argmax(np.abs(np.fft.rfft(out))))]
    assert abs(peak - 10.0) < 0.5


def test_non_positive_rate_raises() -> None:
    with pytest.raises(ValueError, match="positive"):
        resample_to(_sine(256.0), 256.0, 0.0)


def test_non_integer_rate_raises() -> None:
    with pytest.raises(ValueError, match="integer"):
        resample_to(_sine(256.0), 256.5, 256.0)
