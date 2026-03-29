# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Pre-session context model — all factors affecting entrainment response.

Collects physiological, temporal, environmental, and behavioural context
before session start. Feeds into prediction models and post-hoc
correlation analysis. No entrainment product captures this breadth
of pre-session context.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class SessionContext:
    """Complete pre-session state snapshot."""

    # Temporal
    timestamp: datetime = field(default_factory=datetime.now)
    hour_of_day: int = 12
    day_of_week: int = 0  # 0=Mon
    days_since_last_session: float = 7.0
    sessions_last_7_days: int = 0

    # Physiological baseline
    pre_hrv_rmssd: float = 0.0
    pre_hrv_sdnn: float = 0.0
    pre_heart_rate: float = 0.0
    estimated_stress: float = 0.5  # 0=calm, 1=maximal stress

    # Sleep (previous night)
    prior_sleep_hours: float = 0.0
    prior_sleep_quality: float = 0.0  # 0–100
    prior_deep_sleep_min: float = 0.0
    prior_rem_min: float = 0.0

    # Circadian
    estimated_circadian_phase: float = 0.0  # 0–2π
    hours_since_wake: float = 0.0
    chronotype_alignment: float = 1.0  # 1.0 = optimal time for chronotype

    # Cumulative
    total_session_count: int = 0
    protocol_session_count: int = 0
    avg_recent_evs: float = 50.0
    current_sleep_debt: float = 0.0

    # Environmental
    ambient_noise_level: float = 0.0  # dB estimate if available


def compute_readiness_score(ctx: SessionContext) -> float:
    """Compute pre-session readiness score (0–100).

    Higher = better conditions for entrainment.
    Weights based on expected effect sizes from literature:
    - Sleep quality: 25% (strong predictor)
    - HRV baseline: 20% (vagal tone gating)
    - Circadian alignment: 20% (chronotype matching)
    - Stress level: 15% (inverse relationship)
    - Session spacing: 10% (habituation prevention)
    - Experience: 10% (learning curve)
    """
    # Clamp inputs to valid ranges
    sleep_q = max(0.0, min(100.0, ctx.prior_sleep_quality))
    hrv = max(0.0, min(200.0, ctx.pre_hrv_rmssd))
    chrono = max(0.0, min(1.0, ctx.chronotype_alignment))
    stress = max(0.0, min(1.0, ctx.estimated_stress))

    scores = []

    # Sleep quality (0–100 → 0–25)
    sleep_score = sleep_q * 0.25 if sleep_q > 0 else 12.5
    scores.append(sleep_score)

    # HRV baseline (RMSSD 0–200 ms → 0–20, capped)
    hrv_score = min(20.0, hrv * 0.4) if hrv > 0 else 10.0
    scores.append(hrv_score)

    # Circadian alignment (0–1 → 0–20)
    scores.append(chrono * 20.0)

    # Stress (inverse: 0=calm=15, 1=stressed=0)
    scores.append((1.0 - stress) * 15.0)

    # Spacing (2–48h optimal → 10, too close or too far → reduced)
    if ctx.days_since_last_session > 0:
        hours = ctx.days_since_last_session * 24
        spacing = 10.0 * math.exp(-((hours - 36) ** 2) / (2 * 24**2))
    else:
        spacing = 5.0
    scores.append(spacing)

    # Experience (log curve, plateaus at ~50 sessions)
    exp_score = 10.0 * min(1.0, math.log1p(ctx.total_session_count) / math.log(51))
    scores.append(exp_score)

    return min(100.0, sum(scores))


def readiness_recommendation(score: float) -> str:
    """Actionable recommendation based on readiness score."""
    if score >= 80:
        return "Excellent conditions — proceed with full-intensity protocol"
    if score >= 60:
        return "Good conditions — standard protocol recommended"
    if score >= 40:
        return "Suboptimal — consider lower intensity or shorter duration"
    if score >= 20:
        return "Poor conditions — prioritise rest; light protocol only"
    return "Not recommended — significant fatigue or stress detected"
