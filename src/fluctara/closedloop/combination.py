# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — One relative EEG band estimate per adaptation tick from concurrent headsets
"""Combine concurrent EEG streams into one relative band estimate per adaptation tick.

Each stream's latest full window is read per channel at the stream's own rate. A channel's
band powers become relative powers over 0.5–30 Hz (delta, theta, alpha and beta), a range
every accepted rate (64 Hz and up, Nyquist at least 32 Hz) observes in full, so streams at
different rates and gains are comparable. The usable channels of every contributing stream
are pooled with equal weight, so a stream's weight is its share of usable channels
(rule ``pooled_channel_relative_v1``). Gamma joins the combination only when every
contributor samples at 200 Hz or more.

A stream contributes when its window is recent (``STALE_S``), overlaps the newest window by at
least ``MIN_OVERLAP`` of the shorter one, and its timing uncertainty is at most
``MAX_UNCERTAINTY_FRACTION`` of its window. References: alpha and theta band power as indices
of cognitive state (Klimesch 1999, doi:10.1016/S0165-0173(98)00056-3); reporting channels and
how they were pooled (Keil et al. 2014, doi:10.1111/psyp.12147).
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

#: Identifier of the combination rule, recorded with every combined estimate.
RULE_ID = "pooled_channel_relative_v1"

#: Rule evaluations happen at most once per this much session (data) time, in seconds.
TICK_S = 1.0

#: A stream whose latest window ended more than this long before the tick is stale (s).
STALE_S = 1.5

#: Minimum overlap with the newest contributing window, as a fraction of the shorter window.
MIN_OVERLAP = 0.5

#: Maximum timing uncertainty, as a fraction of the stream's window length.
MAX_UNCERTAINTY_FRACTION = 0.25

#: Consecutive good ticks an excluded stream needs before it contributes again.
REJOIN_WINDOWS = 2

#: Regulariser of the relative focus ratio, in relative-power units.
FOCUS_EPS = 0.01

#: Bands whose sum is the relative-power denominator (0.5–30 Hz).
DENOMINATOR_BANDS = ("delta", "theta", "alpha", "beta")

#: Bands reported as relative powers (SMR overlaps alpha and beta and is not in the total).
RELATIVE_BANDS = ("delta", "theta", "alpha", "beta", "smr")

#: Gamma (30–100 Hz) is observable in full only from this rate up.
GAMMA_MIN_RATE_HZ = 200.0

#: A channel whose window varies less than this (µV²) is flat and unusable.
MIN_CHANNEL_VARIANCE = 1e-6

#: Denominator band of the relative powers, in hertz, recorded with every estimate.
DENOMINATOR_HZ = (0.5, 30.0)


@dataclass(frozen=True)
class StreamWindows:
    """One stream's latest full window per channel and where it sits on the session clock."""

    stream: str
    source_kind: str | None
    rate_hz: float
    channel_ids: tuple[str, ...]
    windows: tuple[tuple[float, ...], ...]
    window_end_s: float
    uncertainty_s: float

    @property
    def window_s(self) -> float:
        """Return the window length in seconds."""
        return len(self.windows[0]) / self.rate_hz if self.windows else 0.0


@dataclass(frozen=True)
class StreamProfile:
    """A stream's relative band powers, pooled over its usable channels."""

    stream: str
    rate_hz: float
    usable_channels: tuple[str, ...]
    sums: dict[str, float]
    gamma_sum: float | None

    @property
    def n_usable(self) -> int:
        """Return how many channels contributed."""
        return len(self.usable_channels)

    def mean(self) -> dict[str, float]:
        """Return the stream's own relative profile (mean over its usable channels)."""
        n = self.n_usable
        profile = {band: value / n for band, value in self.sums.items()}
        if self.gamma_sum is not None:
            profile["gamma"] = self.gamma_sum / n
        return profile


def _finite(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) else None


def channel_relative_powers(
    analyzer: Any, window: Sequence[float], rate_hz: float
) -> dict[str, float] | None:
    """Return one channel's relative band powers, or ``None`` when the channel is unusable.

    A channel is unusable when its window holds a non-finite value (a dropout), is flat (a
    disconnected or saturated electrode), or yields no positive 0.5–30 Hz power. Amplitude
    artefacts are not judged here: real EEG windows routinely exceed the analyser's 150 µV
    peak-to-peak heuristic (eyes-closed alpha does), so that check would discard the signal
    itself. Blinks and movement are rejected upstream by an attached artefact pipeline, whose
    vetoed blocks never reach the windows.
    """
    if not window or not all(math.isfinite(v) for v in window):
        return None
    mean = sum(window) / len(window)
    if sum((v - mean) ** 2 for v in window) / len(window) < MIN_CHANNEL_VARIANCE:
        return None
    powers = analyzer.eeg_band_powers(list(window), sample_rate=rate_hz)
    values = {band: _finite(powers.get(band)) for band in (*RELATIVE_BANDS, "gamma")}
    denominator_parts = [values[band] for band in DENOMINATOR_BANDS]
    if any(part is None for part in denominator_parts):
        return None
    total = sum(part for part in denominator_parts if part is not None)
    if total <= 0.0:
        return None
    relative: dict[str, float] = {}
    for band in RELATIVE_BANDS:
        value = values[band]
        if value is None:
            return None
        relative[band] = value / total
    gamma = values["gamma"]
    if rate_hz >= GAMMA_MIN_RATE_HZ and gamma is not None:
        relative["gamma"] = gamma / total
    return relative


def stream_profile(analyzer: Any, windows: StreamWindows) -> StreamProfile | None:
    """Pool a stream's usable channels into sums of relative powers; ``None`` if none is usable."""
    sums = dict.fromkeys(RELATIVE_BANDS, 0.0)
    gamma_sum: float | None = 0.0 if windows.rate_hz >= GAMMA_MIN_RATE_HZ else None
    usable: list[str] = []
    for channel_id, window in zip(windows.channel_ids, windows.windows, strict=True):
        relative = channel_relative_powers(analyzer, window, windows.rate_hz)
        if relative is None:
            continue
        usable.append(channel_id)
        for band in RELATIVE_BANDS:
            sums[band] += relative[band]
        if gamma_sum is not None:
            if "gamma" in relative:
                gamma_sum += relative["gamma"]
            else:
                gamma_sum = None
    if not usable:
        return None
    return StreamProfile(
        stream=windows.stream,
        rate_hz=windows.rate_hz,
        usable_channels=tuple(usable),
        sums=sums,
        gamma_sum=gamma_sum,
    )


def timing_exclusion(windows: StreamWindows, clock_s: float, newest_end_s: float) -> str | None:
    """Return why a stream's window cannot be combined at ``clock_s``, or ``None`` if it can.

    ``stale`` when the window ended more than :data:`STALE_S` before the tick,
    ``clock_uncertain`` when its timing uncertainty exceeds :data:`MAX_UNCERTAINTY_FRACTION`
    of the window, and ``unaligned`` when it overlaps the newest window by less than
    :data:`MIN_OVERLAP` of the shorter of the two.
    """
    if clock_s - windows.window_end_s > STALE_S:
        return "stale"
    if windows.uncertainty_s > MAX_UNCERTAINTY_FRACTION * windows.window_s:
        return "clock_uncertain"
    shorter = min(windows.window_s, 1.0 if newest_end_s <= 0 else windows.window_s)
    start = windows.window_end_s - windows.window_s
    overlap = min(windows.window_end_s, newest_end_s) - max(start, newest_end_s - shorter)
    if overlap < MIN_OVERLAP * shorter:
        return "unaligned"
    return None


def pool(profiles: Sequence[StreamProfile]) -> tuple[dict[str, float], dict[str, float]]:
    """Return the pooled relative profile and each stream's weight (its share of channels).

    Gamma is pooled only when every profile observed it.
    """
    total = sum(profile.n_usable for profile in profiles)
    combined = {
        band: sum(profile.sums[band] for profile in profiles) / total for band in RELATIVE_BANDS
    }
    gamma_sums = [profile.gamma_sum for profile in profiles]
    if gamma_sums and all(value is not None for value in gamma_sums):
        combined["gamma"] = sum(value for value in gamma_sums if value is not None) / total
    weights = {profile.stream: profile.n_usable / total for profile in profiles}
    return combined, weights


def focus_from_relative(alpha: float, theta: float) -> float:
    """Focus from relative band powers: ``alpha / (theta + FOCUS_EPS)``, capped at 1."""
    return min(1.0, alpha / (theta + FOCUS_EPS))
