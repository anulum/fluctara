# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sensor Fusion
"""Signature aggregator: multi-sensor biometric fusion.

Combines readings from multiple devices (Apple Watch, Polar, Muse, etc.)
into a single reliable biometric state using confidence-weighted averaging
and outlier rejection.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fluctara_engine import py_fuse_weighted as _rust_fuse
else:
    try:
        from fluctara_engine import py_fuse_weighted as _rust_fuse
    except ImportError:
        _rust_fuse = None

_HAS_RUST = _rust_fuse is not None

# Device reliability priors (0-1), based on peer-reviewed validation studies
_DEVICE_CONFIDENCE: dict[str, float] = {
    "polar": 0.95,  # Gilgen-Ammann et al. 2019 — gold-standard HRV
    "garmin": 0.80,  # Plews et al. 2017
    "apple_watch": 0.85,  # Hernando et al. 2018
    "oura": 0.82,  # de Zambotti et al. 2019
    "whoop": 0.80,  # Miller et al. 2022
    "fitbit": 0.70,  # Benedetto et al. 2018
    "samsung": 0.70,
    "emotiv": 0.75,  # EEG consumer grade
    "muse": 0.72,  # Krigolson et al. 2017
    "brainflow": 0.80,  # varies by backend device
    "heartmath": 0.88,  # McCraty et al. 2009
    "emotibit": 0.78,
    "generic": 0.50,
}


@dataclass
class SensorReading:
    """One device's reading of one metric."""

    device: str
    metric: str  # e.g. "heart_rate", "hrv_rmssd", "eeg_alpha"
    value: float
    timestamp: float = 0.0  # unix epoch or monotonic
    confidence: float | None = None  # device-reported confidence, if any


@dataclass
class FusedReading:
    """One metric fused across devices: value, confidence, sources, agreement, outliers."""

    metric: str
    value: float
    confidence: float
    source_count: int
    device_agreement: float  # 0-1, how much devices agree
    outliers_rejected: int


def _weighted_moments(pairs: list[tuple[float, float]]) -> tuple[float, float, float]:
    """Accumulate weight, mean and variance in the native kernel's input order."""
    # Python's sum can move a scaled confidence across a half step.
    total = weighted_sum = 0.0
    for value, weight in pairs:
        total += weight
        weighted_sum += value * weight
    denominator = max(total, 1e-9)
    mean = weighted_sum / denominator
    variance = 0.0
    for value, weight in pairs:
        variance += weight * (value - mean) ** 2
    return total, mean, variance / denominator


def _round_fused(value: float, scale: float) -> float:
    """Match Rust's scaled ``f64::round``, including signed ties and signed zero."""
    # Binary64 values at this magnitude already have no fractional part.
    if abs(value) >= 2.0**52:
        return value
    fraction, whole = math.modf(value * scale)
    if abs(fraction) >= 0.5:
        whole += math.copysign(1.0, fraction)
    return whole / scale


class SignatureAggregator:
    """Fuses readings from multiple biometric devices into reliable estimates."""

    def __init__(self, outlier_z: float = 2.5):
        """Reject readings more than ``outlier_z`` weighted standard deviations from the mean."""
        self._outlier_z = outlier_z

    def fuse(self, readings: list[SensorReading]) -> list[FusedReading]:
        """Fuse readings grouped by metric."""
        by_metric: dict[str, list[SensorReading]] = {}
        for r in readings:
            by_metric.setdefault(r.metric, []).append(r)

        results: list[FusedReading] = []
        for metric, group in sorted(by_metric.items()):
            results.append(self._fuse_group(metric, group))
        return results

    def fuse_single(self, metric: str, readings: list[SensorReading]) -> FusedReading:
        """Fuse readings for a single metric."""
        return self._fuse_group(metric, readings)

    def device_confidence(self, device: str) -> float:
        """Get reliability prior for a device."""
        return _DEVICE_CONFIDENCE.get(device.lower(), _DEVICE_CONFIDENCE["generic"])

    def _fuse_group(self, metric: str, group: list[SensorReading]) -> FusedReading:
        """Fuse a group of readings for one metric.

        Delegates the weighted fusion math to Rust when available.
        """
        if not group:
            return FusedReading(metric, 0.0, 0.0, 0, 0.0, 0)

        if len(group) == 1:
            r = group[0]
            conf = r.confidence if r.confidence is not None else self.device_confidence(r.device)
            return FusedReading(metric, r.value, conf, 1, 1.0, 0)

        # Build weighted pairs: (value, device_conf × reading_conf)
        weighted: list[tuple[float, float]] = []
        for r in group:
            dev_conf = self.device_confidence(r.device)
            read_conf = r.confidence if r.confidence is not None else 1.0
            weighted.append((r.value, dev_conf * read_conf))

        if _HAS_RUST:
            val, conf, count, agree, rej = _rust_fuse(weighted, self._outlier_z)
            return FusedReading(metric, val, conf, count, agree, rej)

        total_w, fused_val, variance = _weighted_moments(weighted)
        w_std = math.sqrt(variance) if variance > 0 else 0.0

        kept: list[tuple[float, float]] = []
        rejected = 0
        for v, w in weighted:
            if w_std > 0 and abs(v - fused_val) > self._outlier_z * w_std:
                rejected += 1
            else:
                kept.append((v, w))

        if not kept:
            kept = weighted
            rejected = 0

        if rejected:
            total_w, fused_val, variance = _weighted_moments(kept)
        spread = math.sqrt(variance)
        cv = spread / abs(fused_val) if abs(fused_val) > 1e-6 else 0.0
        agreement = max(0.0, min(1.0, 1.0 - cv))

        mean_conf = total_w / len(kept)
        multi_device_bonus = min(0.1, 0.03 * (len(kept) - 1))
        confidence = min(0.99, mean_conf + multi_device_bonus)

        return FusedReading(
            metric=metric,
            value=_round_fused(fused_val, 10_000.0),
            confidence=_round_fused(confidence, 1_000.0),
            source_count=len(kept),
            device_agreement=_round_fused(agreement, 1_000.0),
            outliers_rejected=rejected,
        )
