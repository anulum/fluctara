# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ECG QRS Detection
"""Extract R-R intervals from a raw ECG trace (offline dev tooling).

In live use FLUCTARA receives R-R intervals from the sensor (e.g. a Polar H10
streams beat-to-beat intervals directly), so QRS detection is *not* a production
hot path. For device-free validation, though, recorded ECG (e.g. the MIT-BIH
Atrial Fibrillation Database, WFDB) carries only the raw waveform, so this module
recovers the beats via a Pan-Tompkins-style pipeline — band-pass 5–15 Hz →
derivative → squaring → moving-window integration → refractory peak picking — and
returns the R-R series (ms) the HRV analyser consumes.

This is a plausibility-grade detector for validation, not a clinical arrhythmia
annotator.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt

_BANDPASS_ORDER = 2


def detect_rr_intervals(
    ecg: npt.NDArray[np.float64],
    sample_rate: float,
    *,
    low_hz: float = 5.0,
    high_hz: float = 15.0,
    refractory_s: float = 0.2,
    integration_s: float = 0.15,
    threshold_k: float = 0.5,
) -> npt.NDArray[np.float64]:
    """Detect R-peaks in ``ecg`` and return the R-R intervals in milliseconds.

    Parameters
    ----------
    ecg : npt.NDArray[np.float64]
        Raw ECG samples in physical units.
    sample_rate : float
        Sampling rate in hertz.
    low_hz : float
        Band-pass corners isolating the QRS energy.
    high_hz : float
        Band-pass corners isolating the QRS energy.
    refractory_s : float
        Minimum spacing between beats (physiological refractory period).
    integration_s : float
        Moving-window integration width.
    threshold_k : float
        Peak height threshold as ``mean + threshold_k · std`` of the integrated signal.

    Returns
    -------
    npt.NDArray[np.float64]
        R-R intervals in milliseconds; empty if fewer than two beats are found.
    """
    from scipy.signal import butter, filtfilt, find_peaks

    window = max(1, int(integration_s * sample_rate))
    if ecg.size <= window:
        return np.empty(0, dtype=np.float64)

    nyquist = sample_rate / 2.0
    coefficients = butter(_BANDPASS_ORDER, [low_hz / nyquist, high_hz / nyquist], btype="band")
    # The default output="ba" returns the numerator and denominator pair.
    assert isinstance(coefficients, tuple) and len(coefficients) == 2
    coeff_b, coeff_a = coefficients
    filtered = filtfilt(coeff_b, coeff_a, ecg)
    derivative = np.diff(filtered, prepend=filtered[0])
    squared = derivative * derivative
    integrated = np.convolve(squared, np.ones(window) / window, mode="same")

    distance = max(1, int(refractory_s * sample_rate))
    height = float(np.mean(integrated) + threshold_k * np.std(integrated))
    peaks, _ = find_peaks(integrated, distance=distance, height=height)
    if peaks.size < 2:
        return np.empty(0, dtype=np.float64)
    rr: npt.NDArray[np.float64] = np.diff(peaks).astype(np.float64) / sample_rate * 1000.0
    return rr
