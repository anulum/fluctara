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
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from fluctara.closedloop.state_metrics import finite_measurement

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

#: Scalp regions of the 10-10 and 10-5 electrode labels (Oostenveld & Praamstra 2001,
#: doi:10.1016/S1388-2457(00)00527-7), in reporting order.
REGIONS = ("frontal", "central", "temporal", "parietal", "occipital")

#: Label letters to region. Two-letter prefixes are listed separately, so FC is central and FT
#: temporal, not frontal; CP is parietal and TP temporal; PO is occipital.
_REGION_OF_LETTERS = {
    "FP": "frontal",
    "AF": "frontal",
    "F": "frontal",
    "FC": "central",
    "C": "central",
    "FT": "temporal",
    "T": "temporal",
    "TP": "temporal",
    "CP": "parietal",
    "P": "parietal",
    "PO": "occipital",
    "O": "occipital",
    "I": "occipital",
}

#: A 10-10 label: one or two letters, then ``z`` (midline) or an electrode number.
_ELECTRODE_LABEL = re.compile(r"^([A-Za-z]{1,2})(z|Z|[0-9]{1,2})$")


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
    #: Each channel's electrode label (a 10-10 site), or ``None`` when its position is unknown.
    channel_sites: tuple[str | None, ...] = ()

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
    #: Each usable channel's relative powers, in the order of :attr:`usable_channels`.
    channel_profiles: tuple[dict[str, float], ...] = ()
    #: Each usable channel's electrode label, or ``None``, in the same order.
    usable_sites: tuple[str | None, ...] = ()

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
    return relative_band_powers(powers, rate_hz)


def relative_band_powers(powers: Mapping[str, object], rate_hz: float) -> dict[str, float] | None:
    """Normalise a measured spectrum by its total power from delta through beta.

    Parameters
    ----------
    powers : Mapping[str, object]
        Absolute band powers of one EEG channel, as returned by the analyser.
    rate_hz : float
        Sampling rate in hertz. Only rates of 200 Hz or more can report gamma.

    Returns
    -------
    dict[str, float] | None
        Relative powers, or None for an incomplete required band or a nonpositive
        total. Gamma is optional and never contributes to the denominator.
    """
    values = {band: finite_measurement(powers.get(band)) for band in (*RELATIVE_BANDS, "gamma")}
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
    sums: dict[str, float] = dict.fromkeys(RELATIVE_BANDS, 0.0)
    gamma_sum: float | None = 0.0
    usable: list[str] = []
    channel_profiles: list[dict[str, float]] = []
    usable_sites: list[str | None] = []
    sites = windows.channel_sites or (None,) * len(windows.channel_ids)
    for channel_id, window, site in zip(windows.channel_ids, windows.windows, sites, strict=True):
        relative = channel_relative_powers(analyzer, window, windows.rate_hz)
        if relative is None:
            continue
        usable.append(channel_id)
        channel_profiles.append(relative)
        usable_sites.append(site)
        for band in RELATIVE_BANDS:
            sums[band] += relative[band]
        if gamma_sum is not None:
            # A single missing gamma measurement excludes it for the whole stream.
            gamma = relative.get("gamma")
            gamma_sum = None if gamma is None else gamma_sum + gamma
    if not usable:
        return None
    return StreamProfile(
        stream=windows.stream,
        rate_hz=windows.rate_hz,
        usable_channels=tuple(usable),
        sums=sums,
        gamma_sum=gamma_sum,
        channel_profiles=tuple(channel_profiles),
        usable_sites=tuple(usable_sites),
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


def electrode_label(name: str | None) -> str | None:
    """Return the 10-10 electrode label a site or channel name holds, else ``None``.

    Trailing dots (EDF pads labels, e.g. ``"Fp1."``) and a dotted prefix (``"eeg.Fp1"``) are
    removed. A row number such as ``"eeg.channel.3"`` is not a label.
    """
    if not name:
        return None
    label = name.strip().rstrip(".").strip().rsplit(".", 1)[-1]
    return label if _ELECTRODE_LABEL.match(label) else None


def region_of(label: str | None) -> str | None:
    """Return the scalp region of a 10-10 label, or ``None`` (reference, ear or unknown site)."""
    match = _ELECTRODE_LABEL.match(label or "")
    if match is None:
        return None
    return _REGION_OF_LETTERS.get(match.group(1).upper())


def pool_regions(profiles: Sequence[StreamProfile]) -> dict[str, dict[str, Any]]:
    """Pool the usable channels of each scalp region into a regional relative profile.

    Telemetry only: no adaptation rule reads it. A region is reported only when at least one
    usable channel lies in it. Channels without a recognised site stay in the global estimate
    and are counted under ``unknown``, without a profile.
    """
    by_region: dict[str, list[dict[str, float]]] = {region: [] for region in REGIONS}
    streams: dict[str, set[str]] = {region: set() for region in (*REGIONS, "unknown")}
    unknown = 0
    for profile in profiles:
        for relative, site in zip(profile.channel_profiles, profile.usable_sites, strict=True):
            region = region_of(site)
            if region is None:
                unknown += 1
                streams["unknown"].add(profile.stream)
                continue
            by_region[region].append(relative)
            streams[region].add(profile.stream)
    result: dict[str, dict[str, Any]] = {}
    for region in REGIONS:
        channels = by_region[region]
        if not channels:
            continue
        result[region] = {
            "n_channels": len(channels),
            "streams": sorted(streams[region]),
            "profile": {
                band: round(sum(c[band] for c in channels) / len(channels), 6)
                for band in RELATIVE_BANDS
            },
        }
    if unknown:
        result["unknown"] = {"n_channels": unknown, "streams": sorted(streams["unknown"])}
    return result
