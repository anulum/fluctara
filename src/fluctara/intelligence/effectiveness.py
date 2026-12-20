# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Effectiveness
"""Objective effectiveness scoring — composite 0–100 session score.

Rust path: score_session → py_score_effectiveness (287ns), _hrv_improvement → py_hrv_improvement,
_stress_reduction → py_stress_reduction, neural_efficiency → py_neural_efficiency.

Six metrics weighted by session goal. HRV improvement follows
Task Force of ESC/NASPE 1996 standards (RMSSD, SDNN).
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field, fields
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from fluctara_engine import (
        py_hrv_improvement as _rust_hrv,
    )
    from fluctara_engine import (
        py_neural_efficiency as _rust_nei,
    )
    from fluctara_engine import (
        py_score_effectiveness as _rust_score,
    )
    from fluctara_engine import (
        py_stress_reduction as _rust_stress,
    )
else:
    try:
        from fluctara_engine import (
            py_hrv_improvement as _rust_hrv,
        )
        from fluctara_engine import (
            py_neural_efficiency as _rust_nei,
        )
        from fluctara_engine import (
            py_score_effectiveness as _rust_score,
        )
        from fluctara_engine import (
            py_stress_reduction as _rust_stress,
        )
    except ImportError:
        _rust_hrv = None
        _rust_nei = None
        _rust_score = None
        _rust_stress = None

_HAS_RUST = _rust_hrv is not None


@dataclass
class BiometricBaseline:
    """Pre-session biometric values the session is compared with."""

    hrv_rmssd: float = 0.0
    hrv_sdnn: float = 0.0
    stress_index: float = 0.5
    coherence_ratio: float = 0.0
    alpha_power: float = 0.0
    theta_power: float = 0.0
    entrainment_ratio: float = 0.0


@dataclass
class SessionMeasurements:
    """Biometric averages, peaks and engagement measured during the session."""

    hrv_rmssd_avg: float = 0.0
    hrv_sdnn_avg: float = 0.0
    stress_index_avg: float = 0.5
    coherence_ratio_avg: float = 0.0
    coherence_peak: float = 0.0
    alpha_power_avg: float = 0.0
    theta_power_avg: float = 0.0
    entrainment_ratio_avg: float = 0.0
    entrained_pct: float = 0.0
    completion_pct: float = 1.0
    pause_count: int = 0
    duration_s: float = 0.0
    target_duration_s: float = 0.0


LEVELS = [
    (90, "exceptional"),
    (80, "excellent"),
    (70, "good"),
    (50, "moderate"),
    (25, "minimal"),
    (0, "none"),
]

DEFAULT_WEIGHTS = {
    "hrv_improvement": 0.20,
    "stress_reduction": 0.20,
    "coherence_increase": 0.15,
    "entrainment_quality": 0.20,
    "relaxation_depth": 0.15,
    "session_engagement": 0.10,
}

GOAL_WEIGHTS: dict[str, dict[str, float]] = {
    "relaxation": {
        "hrv_improvement": 0.25,
        "stress_reduction": 0.25,
        "coherence_increase": 0.15,
        "entrainment_quality": 0.10,
        "relaxation_depth": 0.15,
        "session_engagement": 0.10,
    },
    "focus": {
        "hrv_improvement": 0.10,
        "stress_reduction": 0.10,
        "coherence_increase": 0.15,
        "entrainment_quality": 0.30,
        "relaxation_depth": 0.10,
        "session_engagement": 0.25,
    },
    "sleep": {
        "hrv_improvement": 0.20,
        "stress_reduction": 0.25,
        "coherence_increase": 0.10,
        "entrainment_quality": 0.15,
        "relaxation_depth": 0.25,
        "session_engagement": 0.05,
    },
    "meditation": {
        "hrv_improvement": 0.15,
        "stress_reduction": 0.15,
        "coherence_increase": 0.25,
        "entrainment_quality": 0.15,
        "relaxation_depth": 0.20,
        "session_engagement": 0.10,
    },
}


@dataclass
class EffectivenessScore:
    """A session's 0–100 score, its level name, the six metric scores and recommendations."""

    total: float
    level: str
    metrics: dict[str, float]
    recommendations: list[str] = field(default_factory=list)


def _require_finite(label: str, record: BiometricBaseline | SessionMeasurements) -> None:
    """Refuse a record with a non-finite value.

    Python's ``min`` and ``max`` let a ``nan`` through or drop it depending on argument
    order, so an unrefused ``nan`` measurement used to score 100 on the Python floor
    and ``nan`` on the native one.
    """
    for item in fields(record):
        if not math.isfinite(getattr(record, item.name)):
            raise ValueError(f"effectiveness: {label}.{item.name} must be finite")


def score_session(
    baseline: BiometricBaseline, measurements: SessionMeasurements, goal: str | None = None
) -> EffectivenessScore:
    """Score one session from a baseline and its measurements.

    Parameters
    ----------
    baseline : BiometricBaseline
        Reference measurements for scoring the session.
    measurements : SessionMeasurements
        Session observations evaluated against the baseline.
    goal : str | None
        Session objective used to select or evaluate a protocol.

    Returns
    -------
    EffectivenessScore
        Effectiveness relative to the baseline for this goal.

    Notes
    -----
    ``ValueError`` — If any baseline or measurement value is not finite.
    """
    _require_finite("baseline", baseline)
    _require_finite("measurements", measurements)
    metrics = {
        "hrv_improvement": _hrv_improvement(baseline, measurements),
        "stress_reduction": _stress_reduction(baseline, measurements),
        "coherence_increase": _coherence_increase(baseline, measurements),
        "entrainment_quality": _entrainment_quality(measurements),
        "relaxation_depth": _relaxation_depth(baseline, measurements),
        "session_engagement": _engagement(measurements),
    }
    weights = GOAL_WEIGHTS.get(goal, DEFAULT_WEIGHTS) if goal else DEFAULT_WEIGHTS
    metric_order = [
        "hrv_improvement",
        "stress_reduction",
        "coherence_increase",
        "entrainment_quality",
        "relaxation_depth",
        "session_engagement",
    ]
    if _HAS_RUST:
        total = float(
            _rust_score(
                [metrics[k] for k in metric_order],
                [weights.get(k, 0.0) for k in metric_order],
            )
        )
    else:
        total = sum(metrics[k] * weights.get(k, 0) for k in metrics)
        total = round(max(0, min(100, total)), 1)

    level = next((name for threshold, name in LEVELS if total >= threshold), "none")

    recs = []
    if metrics["hrv_improvement"] < 40:
        recs.append("Try longer sessions for HRV improvement")
    if metrics["entrainment_quality"] < 50:
        recs.append("Ensure quiet environment for better entrainment")
    if metrics["session_engagement"] < 60:
        recs.append("Complete full sessions for best results")

    return EffectivenessScore(total, level, {k: round(v, 1) for k, v in metrics.items()}, recs)


def _hrv_improvement(b: BiometricBaseline, m: SessionMeasurements) -> float:
    if _HAS_RUST:
        return float(_rust_hrv(b.hrv_rmssd, m.hrv_rmssd_avg))
    if b.hrv_rmssd <= 0:
        return 50.0
    change = (m.hrv_rmssd_avg - b.hrv_rmssd) / b.hrv_rmssd
    return max(0, min(100, 50 + change * 250))


def _stress_reduction(b: BiometricBaseline, m: SessionMeasurements) -> float:
    if _HAS_RUST:
        return float(_rust_stress(b.stress_index, m.stress_index_avg))
    if b.stress_index <= 0:
        return 50.0
    change = (b.stress_index - m.stress_index_avg) / b.stress_index
    return max(0, min(100, 50 + change * 167))


def _coherence_increase(b: BiometricBaseline, m: SessionMeasurements) -> float:
    score = m.coherence_ratio_avg * 100
    if m.coherence_peak >= 0.8:
        score += 10
    return max(0, min(100, score))


def _entrainment_quality(m: SessionMeasurements) -> float:
    return max(0, min(100, m.entrainment_ratio_avg * 50 + m.entrained_pct * 0.5))


def _relaxation_depth(b: BiometricBaseline, m: SessionMeasurements) -> float:
    alpha_change = 0.0
    if b.alpha_power > 0:
        alpha_change = (m.alpha_power_avg - b.alpha_power) / b.alpha_power * 100
    return max(0, min(100, 50 + alpha_change / 2))


def _engagement(m: SessionMeasurements) -> float:
    score = m.completion_pct * 100
    score -= m.pause_count * 5
    if m.target_duration_s > 0 and m.duration_s < m.target_duration_s * 0.8:
        score -= 15
    return max(0, min(100, score))


def neural_efficiency(evs_score: float, audio_power_rms: float, duration_s: float) -> float:
    """Neural efficiency index: entrainment effect per unit audio power.

    NEI = EVS / (power × duration_min) × 10, clamped to 0–100,
    where duration_min = duration_s / 60. A near-zero denominator
    (power × duration below 1e-10) yields 0.0.

    Higher = user needs less stimulus for the same effect. Should
    improve with entrainment practice.

    Returns value typically in range 0–100 (unitless, normalised).

    Raises ``ValueError`` when an argument is not finite.
    """
    if not all(math.isfinite(value) for value in (evs_score, audio_power_rms, duration_s)):
        raise ValueError("neural efficiency: arguments must be finite")
    if _HAS_RUST:
        return float(_rust_nei(evs_score, audio_power_rms, duration_s))
    denominator = audio_power_rms * (duration_s / 60.0)
    if denominator < 1e-10:
        return 0.0
    return min(100.0, evs_score / denominator * 10.0)
