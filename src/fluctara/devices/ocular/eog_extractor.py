# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Periocular Electrooculography (EOG) Blink & Saccade Extractor
"""Periocular VEOG/HEOG blink, blink-masked saccade, and 1-second activity fraction detector.

Masks ``±200 ms`` (400 ms total by default) around each detected vertical blink
peak before scoring saccadic velocity bursts so closing and reopening blink
flanks are not double-counted as saccades.

Notes
-----
``saccade_active_bin_fraction`` measures the fraction of 1-second bins
containing at least one rapid saccadic deflection on arbitrary waking or
un-staged EOG waveforms. Clinical polysomnographic REM density requires
REM-stage sleep epoch scoring, which this module does not perform.

References
----------
- Spontaneous human eye-blink duration (~200–300 ms alert, up to ~400 ms
  drowsy, motivating the ``±200 ms`` blink mask): P. P. Caffier, U. Erdmann,
  and P. Ullsperger, *European Journal of Applied Physiology* 89:319–325
  (2003).
- Periocular EOG corneo-retinal potential sensitivity (~16–20 µV/deg) and
  spontaneous VEOG blink amplitudes (~150–400 µV, motivating the 100 µV peak
  threshold): O. G. Lins et al., *Brain Topography* 6(1):51–63 (1993).
- Saccadic eye-movement velocity criterion (~30 deg/s, corresponding to
  ~480–600 µV/s at typical EOG sensitivity): A. T. Bahill, M. R. Clark, and
  L. Stark, *Mathematical Biosciences* 24:191–204 (1975).
- Clinical polysomnographic REM scoring scope: R. B. Berry et al., *The AASM
  Manual for the Scoring of Sleep and Associated Events*, v2.6 (2020).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from scipy.signal import find_peaks

DEFAULT_BLINK_THRESHOLD_UV = 100.0
"""Default demeaned vertical EOG blink peak amplitude threshold in µV (Lins et al., 1993)."""

DEFAULT_SACCADE_VELOCITY_UV_S = 600.0
"""Default EOG saccadic velocity threshold in µV/s (Bahill et al., 1975; Lins et al., 1993)."""

DEFAULT_BLINK_MASK_HALF_WINDOW_S = 0.20
"""Default half-window (±200 ms) masked around each VEOG blink peak (Caffier et al., 2003)."""


@dataclass(frozen=True)
class EogSummary:
    """Detected blink, blink-masked saccade, and 1-second saccade activity metrics.

    Attributes
    ----------
    blink_count : int
        Count of detected vertical EOG blink peaks.
    blink_rate_per_min : float
        Blink rate normalised to blinks per minute over the analysed window.
    saccade_count : int
        Count of rapid saccadic velocity bursts outside blink-mask windows.
    saccade_rate_per_min : float
        Saccade rate normalised to saccades per minute over the analysed window.
    saccade_active_bin_fraction : float
        Fraction of 1-second bins containing at least one rapid saccadic
        deflection in ``[0.0, 1.0]`` (general un-staged EOG activity fraction;
        not polysomnographically staged REM density).
    blink_peak_times_s : tuple[float, ...]
        Timestamps in seconds of each detected blink peak.
    """

    blink_count: int
    blink_rate_per_min: float
    saccade_count: int
    saccade_rate_per_min: float
    saccade_active_bin_fraction: float
    blink_peak_times_s: tuple[float, ...]


def extract_eog_events(
    veog_uv: Sequence[float],
    heog_uv: Sequence[float] | None = None,
    *,
    sampling_rate_hz: float,
    blink_threshold_uv: float = DEFAULT_BLINK_THRESHOLD_UV,
    saccade_velocity_uv_s: float = DEFAULT_SACCADE_VELOCITY_UV_S,
    blink_mask_half_window_s: float = DEFAULT_BLINK_MASK_HALF_WINDOW_S,
) -> EogSummary:
    """Extract blink, blink-masked saccade, and 1-second activity fraction from periocular EOG.

    Parameters
    ----------
    veog_uv : Sequence[float]
        Vertical periocular EOG waveform in microvolts (length ``>= 8``).
    heog_uv : Sequence[float] | None
        Optional horizontal periocular EOG waveform matching ``veog_uv`` length.
        When omitted, blink-masked ``veog_uv`` velocity is used for saccade detection.
    sampling_rate_hz : float
        Positive finite sampling frequency in hertz.
    blink_threshold_uv : float
        Positive finite vertical blink peak threshold in microvolts.
    saccade_velocity_uv_s : float
        Positive finite saccade velocity threshold in microvolts per second.
    blink_mask_half_window_s : float
        Positive finite half-window in seconds masked around each detected VEOG
        blink peak before scoring saccades (default ``0.20`` s = ``±200 ms``).

    Returns
    -------
    EogSummary
        Blink count/rate, blink-masked saccade count/rate, and 1-second
        saccade-active bin fraction.

    Raises
    ------
    ValueError
        When inputs have fewer than 8 samples, mismatched lengths, non-finite
        values, or non-positive rate, mask, or threshold parameters.
    """
    n = len(veog_uv)
    if n < 8:
        raise ValueError("veog_uv waveform must contain at least 8 samples.")
    if not math.isfinite(sampling_rate_hz) or sampling_rate_hz <= 0.0:
        raise ValueError("sampling_rate_hz must be positive and finite.")
    if not math.isfinite(blink_threshold_uv) or blink_threshold_uv <= 0.0:
        raise ValueError("blink_threshold_uv must be positive and finite.")
    if not math.isfinite(saccade_velocity_uv_s) or saccade_velocity_uv_s <= 0.0:
        raise ValueError("saccade_velocity_uv_s must be positive and finite.")
    if not math.isfinite(blink_mask_half_window_s) or blink_mask_half_window_s <= 0.0:
        raise ValueError("blink_mask_half_window_s must be positive and finite.")

    v_arr = np.asarray(veog_uv, dtype=np.float64)
    if not np.all(np.isfinite(v_arr)):
        raise ValueError("veog_uv samples must be finite numbers.")
    v_zero = v_arr - float(np.mean(v_arr))

    if heog_uv is not None:
        if len(heog_uv) != n:
            raise ValueError("heog_uv must match veog_uv length when supplied.")
        h_arr = np.asarray(heog_uv, dtype=np.float64)
        if not np.all(np.isfinite(h_arr)):
            raise ValueError("heog_uv samples must be finite numbers.")
        sacc_zero = h_arr - float(np.mean(h_arr))
    else:
        sacc_zero = v_zero

    blink_dist = max(1, int(round(0.2 * sampling_rate_hz)))
    blink_peaks, _ = find_peaks(np.abs(v_zero), height=blink_threshold_uv, distance=blink_dist)
    blink_times = tuple(float(idx) / sampling_rate_hz for idx in blink_peaks)

    blink_mask = np.zeros(n, dtype=bool)
    half_win = max(1, int(round(blink_mask_half_window_s * sampling_rate_hz)))
    for pk in blink_peaks:
        lo = max(0, int(pk) - half_win)
        hi = min(n, int(pk) + half_win + 1)
        blink_mask[lo:hi] = True

    velocity = np.abs(np.diff(sacc_zero)) * sampling_rate_hz
    masked_pairs = blink_mask[:-1] | blink_mask[1:]
    velocity[masked_pairs] = 0.0

    sacc_dist = max(1, int(round(0.1 * sampling_rate_hz)))
    saccade_peaks, _ = find_peaks(velocity, height=saccade_velocity_uv_s, distance=sacc_dist)

    duration_s = n / sampling_rate_hz
    duration_min = duration_s / 60.0
    n_bins = max(1, int(math.ceil(duration_s)))
    active_bins = {min(n_bins - 1, int(int(idx) / sampling_rate_hz)) for idx in saccade_peaks}

    return EogSummary(
        blink_count=int(len(blink_peaks)),
        blink_rate_per_min=float(len(blink_peaks)) / duration_min,
        saccade_count=int(len(saccade_peaks)),
        saccade_rate_per_min=float(len(saccade_peaks)) / duration_min,
        saccade_active_bin_fraction=len(active_bins) / n_bins,
        blink_peak_times_s=blink_times,
    )
