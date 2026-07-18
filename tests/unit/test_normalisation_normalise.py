# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Device-Stream Normalisation
"""Exercise the orchestrator that maps a device stream into the control space."""

from __future__ import annotations

import numpy as np
import pytest

from fluctara.normalisation.normalise import normalise_stream

_FS = 256.0


def _sine(freq: float, amp: float = 30.0, seconds: float = 4.0, rate: float = _FS) -> np.ndarray:
    time = np.arange(int(seconds * rate)) / rate
    return amp * np.sin(2 * np.pi * freq * time)


def test_maps_to_target_rate_and_common_scale() -> None:
    stream = normalise_stream([_sine(10.0), _sine(12.0)], _FS, target_rate=128.0)
    assert stream.rate_hz == 128.0
    assert stream.signals.shape == (2, int(4 * 128.0))
    # Robust standardisation puts both channels on a comparable amplitude scale.
    assert np.median(np.abs(stream.signals)) < 5.0


def test_gain_invariance_via_robust_scaling() -> None:
    # Two identical shapes at wildly different gains normalise to near-identical space.
    low_gain = _sine(10.0, amp=5.0)
    high_gain = _sine(10.0, amp=5000.0)
    stream = normalise_stream([low_gain, high_gain], _FS, target_rate=256.0)
    assert np.allclose(stream.signals[0], stream.signals[1], atol=1e-6)


def test_quality_weights_track_channel_health() -> None:
    good = _sine(10.0)
    dead = np.zeros(int(4 * _FS))
    hummed = _sine(10.0) + _sine(50.0, amp=40.0)
    stream = normalise_stream([good, dead, hummed], _FS, target_rate=128.0)
    weights = stream.quality_weights
    assert len(weights) == 3
    assert weights[0] > weights[2] > weights[1]
    assert weights[1] == 0.0  # dead channel earns no vote


def test_dead_channel_standardises_to_zeros() -> None:
    stream = normalise_stream([np.zeros(int(4 * _FS)), _sine(10.0)], _FS, target_rate=256.0)
    assert np.all(stream.signals[0] == 0.0)


def test_channels_of_differing_length_are_trimmed_to_common() -> None:
    long_channel = _sine(10.0, seconds=4.0)
    short_channel = _sine(10.0, seconds=3.0)
    stream = normalise_stream([long_channel, short_channel], _FS, target_rate=128.0)
    assert stream.signals.shape[0] == 2
    assert stream.signals.shape[1] == int(3 * 128.0)


def test_no_channels_raises() -> None:
    with pytest.raises(ValueError, match="no channels"):
        normalise_stream([], _FS, target_rate=128.0)


def test_empty_channel_raises() -> None:
    with pytest.raises(ValueError, match="channel is empty"):
        normalise_stream([_sine(10.0), np.array([])], _FS, target_rate=128.0)
