# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test ECG QRS Detection
"""Unit tests for R-R interval recovery from a synthetic ECG."""

from __future__ import annotations

import numpy as np

from fluctara.replay.ecg import detect_rr_intervals


def _synthetic_ecg(sample_rate: float, period_samples: int, n_beats: int) -> np.ndarray:
    """A clean ECG-like trace: a narrow biphasic spike every ``period_samples``."""
    n = period_samples * (n_beats + 1)
    signal = np.zeros(n, dtype=np.float64)
    spike = np.array([-0.2, 0.3, 1.0, 0.3, -0.2])
    for beat in range(1, n_beats + 1):
        centre = beat * period_samples
        signal[centre - 2 : centre + 3] += spike
    return signal


def test_detects_regular_rhythm() -> None:
    fs = 250.0
    rr = detect_rr_intervals(_synthetic_ecg(fs, 200, 12), fs)  # 200 samples = 800 ms
    assert rr.size >= 10
    assert np.allclose(np.median(rr), 800.0, atol=20.0)


def test_short_signal_returns_empty() -> None:
    assert detect_rr_intervals(np.zeros(10), 250.0).size == 0


def test_flat_signal_returns_empty() -> None:
    assert detect_rr_intervals(np.zeros(2000), 250.0).size == 0


def test_single_beat_returns_empty() -> None:
    fs = 250.0
    rr = detect_rr_intervals(_synthetic_ecg(fs, 400, 1), fs)
    assert rr.size == 0
