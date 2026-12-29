# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Closed-Loop State Metrics
"""Coarse 0–1 state estimates the closed-loop adaptation rules read.

Both closed loops use these: the native coordinator, which feeds the compiled
``AdaptationRuleEvaluator``, and the standalone-compatible service. They are
uncalibrated heuristics for choosing an entrainment adjustment, not measurements
of a person's stress, focus or arousal.
"""

from __future__ import annotations

import math
from collections.abc import Mapping

#: The order of the metric vector ``AdaptationRuleEvaluator::default_rules`` reads:
#: index 0 stress, 1 coherence, 2 focus, 3 arousal.
RULE_METRICS = ("stress", "coherence", "focus", "arousal")


def stress_from_rmssd(rmssd_ms: float) -> float:
    """Stress estimate from RMSSD: 1 at 0 ms, falling linearly to 0 at 50 ms and above."""
    return max(0.0, min(1.0, 1.0 - rmssd_ms / 50.0))


def arousal_from_heart_rate(heart_rate_bpm: float) -> float:
    """Arousal band from heart rate: 0.3 below 60 bpm, 0.5 below 80, 0.7 below 100, else 0.9."""
    if heart_rate_bpm < 60:
        return 0.3
    if heart_rate_bpm < 80:
        return 0.5
    if heart_rate_bpm < 100:
        return 0.7
    return 0.9


def focus_from_bands(alpha: float, theta: float) -> float:
    """Focus estimate from EEG band powers: ``alpha / (theta + 0.1)``, capped at 1."""
    return min(1.0, alpha / (theta + 0.1))


def finite_measurement(value: object) -> float | None:
    """Return a finite EEG or HRV reading, leaving missing or invalid measurements unavailable."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None


def rule_metrics(
    hrv: Mapping[str, object] | None, *, coherence: float | None, focus: float | None
) -> dict[str, float | None]:
    """Combine the measured inputs to one adaptation tick in rule order.

    Parameters
    ----------
    hrv : Mapping[str, object] | None
        HRV readings, including RMSSD in milliseconds and mean heart rate in bpm,
        or None until the analyser has enough beats.
    coherence : float | None
        Spectral coherence of the rolling RR window, once it spans 25 seconds.
    focus : float | None
        Focus from the contributing EEG channels' pooled relative band powers.

    Returns
    -------
    dict[str, float | None]
        Unitless estimates in the order of ``RULE_METRICS``. Missing estimates
        stay absent from threshold comparisons and appear as null in events.
    """
    rmssd = finite_measurement(hrv.get("rmssd_ms")) if hrv else None
    heart_rate = finite_measurement(hrv.get("mean_hr_bpm")) if hrv else None
    return {
        "stress": None if rmssd is None else stress_from_rmssd(rmssd),
        "coherence": coherence,
        "focus": focus,
        "arousal": None if heart_rate is None else arousal_from_heart_rate(heart_rate),
    }
