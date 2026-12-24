# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Signal-Quality Index
"""Score a channel's usability so the entrainment loop can trust it, or down-weight it.

Any device stream — a clean Muse temporal lead, a saturated dry OpenBCI electrode, a
mains-hummed reference — must map into one control space where a coherence weight
means the same thing. This computes a transparent per-channel quality in ``[0, 1]``
from three independent degradations, each a real electrode failure mode:

* **flatline** — a dead / disconnected electrode reads near-constant;
* **saturation** — a railed ADC clips at its extremes;
* **line noise** — mains interference dominates the physiological band.

The overall weight is the product of the three complements, so any single strong
degradation pulls the channel down without one masking another. Nothing here claims
clinical signal validity — it is a usability weight for the fusion step, not a
diagnosis.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

_SCALE_FLOOR = 1e-9  # a spread below this is numerically a dead channel
_LIVE_PERCENTILE = 90.0  # a "live" window's spread, robust to many dead windows


@dataclass(frozen=True)
class ChannelQuality:
    """One channel's quality breakdown and the fused usability weight in ``[0, 1]``."""

    flatline_fraction: float
    saturation_fraction: float
    line_noise_ratio: float
    weight: float


def _flatline_fraction(signal: npt.NDArray[np.float64], window: int, flat_ratio: float) -> float:
    """Fraction of windows whose spread collapses relative to a live window.

    The reference is a high percentile of the per-window spreads rather than the
    channel's overall scale, so a partly-dead channel is measured against what a
    healthy window looks like — the median/MAD would break down once half the
    channel is flat and misread a half-live channel as fully dead.
    """
    if float(np.max(signal) - np.min(signal)) < _SCALE_FLOOR:
        return 1.0
    n_windows = max(1, signal.size // window)
    trimmed = signal[: n_windows * window] if signal.size >= window else signal
    spreads = np.array([float(np.std(block)) for block in np.array_split(trimmed, n_windows)])
    reference = float(np.percentile(spreads, _LIVE_PERCENTILE))
    if reference < _SCALE_FLOOR:
        return 1.0
    flat = int(np.count_nonzero(spreads < flat_ratio * reference))
    return flat / n_windows


def _saturation_fraction(signal: npt.NDArray[np.float64], rail_eps: float) -> float:
    """Fraction of samples pinned within ``rail_eps`` of the observed rails (clipping)."""
    low = float(np.min(signal))
    high = float(np.max(signal))
    span = high - low
    if span < _SCALE_FLOOR:
        return 0.0  # a constant channel is flatline, not saturation
    margin = rail_eps * span
    at_rail = np.count_nonzero((signal <= low + margin) | (signal >= high - margin))
    return float(at_rail) / signal.size


def _line_noise_ratio(
    signal: npt.NDArray[np.float64], sample_rate: float, mains_hz: float, band_hz: float
) -> float:
    """Power within ``±band_hz`` of the mains line as a fraction of total power."""
    from scipy.signal import welch

    if sample_rate <= 2.0 * mains_hz:
        return 0.0  # mains line is at/above Nyquist — not observable
    nperseg = int(min(signal.size, max(64, sample_rate)))
    freqs, power = welch(signal, fs=sample_rate, nperseg=nperseg)
    total = float(np.sum(power))
    if total < _SCALE_FLOOR:
        return 0.0
    in_band = np.abs(freqs - mains_hz) <= band_hz
    return float(np.sum(power[in_band]) / total)


def channel_quality(
    signal: npt.NDArray[np.float64],
    sample_rate: float,
    *,
    mains_hz: float = 50.0,
    window_seconds: float = 1.0,
    flat_ratio: float = 0.05,
    rail_eps: float = 1e-3,
    line_band_hz: float = 1.0,
) -> ChannelQuality:
    """Score one channel's usability from its flatline, saturation and line-noise load.

    Parameters
    ----------
    signal : npt.NDArray[np.float64]
        One channel's samples.
    sample_rate : float
        Sampling rate in hertz.
    mains_hz : float
        Mains frequency to probe (50 in the EU, 60 in the Americas).
    window_seconds : float
        Window over which flatline spread is measured.
    flat_ratio : float
        A window counts as flat when its spread falls below this fraction of a live
        window's spread (a high percentile of the per-window spreads).
    rail_eps : float
        Fraction of the observed range treated as "at the rail" for clipping.
    line_band_hz : float
        Half-width of the mains band.

    Returns
    -------
    ChannelQuality

    Raises
    ------
    ValueError
        If ``signal`` is empty or ``sample_rate`` is not positive.
    """
    if signal.size == 0:
        raise ValueError("signal is empty")
    if sample_rate <= 0.0:
        raise ValueError("sample_rate must be positive")

    values = np.asarray(signal, dtype=np.float64)
    window = max(1, int(window_seconds * sample_rate))

    flatline = _flatline_fraction(values, window, flat_ratio)
    saturation = _saturation_fraction(values, rail_eps)
    line_noise = _line_noise_ratio(values, sample_rate, mains_hz, line_band_hz)

    weight = (1.0 - flatline) * (1.0 - saturation) * (1.0 - min(line_noise, 1.0))
    return ChannelQuality(
        flatline_fraction=flatline,
        saturation_fraction=saturation,
        line_noise_ratio=line_noise,
        weight=weight,
    )
