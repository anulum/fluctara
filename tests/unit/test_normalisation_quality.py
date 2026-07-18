# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Signal-Quality Index
"""Exercise the per-channel signal-quality index over each electrode failure mode."""

from __future__ import annotations

import numpy as np
import pytest

from fluctara.normalisation.quality import channel_quality

_FS = 256.0


def _sine(freq: float, amp: float = 30.0, seconds: float = 4.0, rate: float = _FS) -> np.ndarray:
    time = np.arange(int(seconds * rate)) / rate
    return amp * np.sin(2 * np.pi * freq * time)


def test_clean_signal_scores_high() -> None:
    quality = channel_quality(_sine(10.0), _FS)
    assert quality.flatline_fraction == 0.0
    assert quality.line_noise_ratio < 0.01
    assert quality.weight > 0.9


def test_dead_channel_scores_zero() -> None:
    quality = channel_quality(np.zeros(int(4 * _FS)), _FS)
    assert quality.flatline_fraction == 1.0
    assert quality.weight == 0.0


def test_constant_nonzero_channel_is_flatline_not_saturation() -> None:
    quality = channel_quality(np.full(int(4 * _FS), 7.0), _FS)
    assert quality.flatline_fraction == 1.0
    assert quality.saturation_fraction == 0.0  # span below floor → not "at rail"
    assert quality.weight == 0.0


def test_clipped_channel_flags_saturation() -> None:
    quality = channel_quality(np.clip(_sine(10.0, amp=60.0), -20.0, 20.0), _FS)
    assert quality.saturation_fraction > 0.5
    assert quality.weight < 0.5


def test_mains_hummed_channel_flags_line_noise() -> None:
    signal = _sine(10.0) + _sine(50.0, amp=40.0)
    quality = channel_quality(signal, _FS, mains_hz=50.0)
    assert quality.line_noise_ratio > 0.3
    assert quality.weight < 0.7


def test_partial_flatline_between_zero_and_one() -> None:
    # First half live, second half dead → roughly half the windows flat.
    live = _sine(10.0, seconds=2.0)
    dead = np.zeros(int(2 * _FS))
    quality = channel_quality(np.concatenate([live, dead]), _FS)
    assert 0.0 < quality.flatline_fraction < 1.0


def test_piecewise_constant_is_fully_flatline() -> None:
    # Each window is internally flat (only DC steps between windows) → no live window,
    # yet peak-to-peak is non-trivial: the live-reference guard still calls it flat.
    window = int(_FS)
    signal = np.concatenate([np.full(window * 9, 0.0), np.full(window, 10.0)])
    quality = channel_quality(signal, _FS, window_seconds=1.0)
    assert quality.flatline_fraction == 1.0
    assert quality.weight == 0.0


def test_short_signal_uses_whole_as_one_window() -> None:
    # Fewer samples than one window → single-window flatline path, no crash.
    quality = channel_quality(_sine(10.0, seconds=0.1), _FS, window_seconds=1.0)
    assert 0.0 <= quality.weight <= 1.0


def test_line_noise_zero_when_mains_at_or_above_nyquist() -> None:
    # rate = 80 Hz, mains = 50 Hz → mains ≥ Nyquist, not observable.
    quality = channel_quality(_sine(10.0, rate=80.0), 80.0, mains_hz=50.0)
    assert quality.line_noise_ratio == 0.0


def test_empty_signal_raises() -> None:
    with pytest.raises(ValueError, match="empty"):
        channel_quality(np.array([]), _FS)


def test_non_positive_rate_raises() -> None:
    with pytest.raises(ValueError, match="positive"):
        channel_quality(_sine(10.0), 0.0)
