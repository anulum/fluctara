# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Chronotype
"""Chronotype optimizer — circadian rhythm model and session timing.

Two-process model: Process S (homeostatic sleep pressure, τ=18.2h) +
Process C (circadian sinusoid, τ~24.2h). MEQ scoring per Horne & Östberg 1976.
Phase-specific frequency recommendations.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import StrEnum
from typing import Any


class Chronotype(StrEnum):
    """Chronotype classes of the Morningness–Eveningness Questionnaire (MEQ) score bands."""

    DEFINITE_MORNING = "definite_morning"
    MODERATE_MORNING = "moderate_morning"
    NEITHER = "neither"
    MODERATE_EVENING = "moderate_evening"
    DEFINITE_EVENING = "definite_evening"


class CircadianPhase(StrEnum):
    """Circadian phases of the model; ``REM_DOMINANT`` has frequencies but is never classified."""

    WAKE_TRANSITION = "wake_transition"
    WAKE_MAINTENANCE = "wake_maintenance"
    POST_LUNCH_DIP = "post_lunch_dip"
    EVENING_PEAK = "evening_peak"
    SLEEP_PRESSURE = "sleep_pressure"
    SLEEP_ONSET = "sleep_onset"
    DEEP_SLEEP = "deep_sleep"
    REM_DOMINANT = "rem_dominant"


class SessionGoal(StrEnum):
    """What a recommended session is for; selects the intensity rule and the duration."""

    MORNING_ACTIVATION = "morning_activation"
    FOCUS_WORK = "focus_work"
    CREATIVITY = "creativity"
    AFTERNOON_RECOVERY = "afternoon_recovery"
    EVENING_WIND_DOWN = "evening_wind_down"
    SLEEP_PREPARATION = "sleep_preparation"
    SLEEP_INDUCTION = "sleep_induction"


# Phase → (primary_hz, carrier_hz, additional_hz)
PHASE_FREQUENCIES: dict[CircadianPhase, tuple[float, float, list[float]]] = {
    CircadianPhase.WAKE_TRANSITION: (14.0, 200, []),
    CircadianPhase.WAKE_MAINTENANCE: (15.0, 220, [12.0, 40.0]),
    CircadianPhase.POST_LUNCH_DIP: (10.0, 180, []),
    CircadianPhase.EVENING_PEAK: (12.0, 200, []),
    CircadianPhase.SLEEP_PRESSURE: (8.0, 150, [6.0, 4.0]),
    CircadianPhase.SLEEP_ONSET: (4.0, 100, [2.0, 6.0]),
    CircadianPhase.DEEP_SLEEP: (2.0, 80, [0.5, 1.0]),
    CircadianPhase.REM_DOMINANT: (6.0, 120, [4.0, 8.0]),
}

MEQ_RANGES = [
    (70, 86, Chronotype.DEFINITE_MORNING),
    (59, 69, Chronotype.MODERATE_MORNING),
    (42, 58, Chronotype.NEITHER),
    (31, 41, Chronotype.MODERATE_EVENING),
    (16, 30, Chronotype.DEFINITE_EVENING),
]

# Wake time offsets from base (7:00) per chronotype
WAKE_OFFSETS = {
    Chronotype.DEFINITE_MORNING: -1.5,
    Chronotype.MODERATE_MORNING: -0.5,
    Chronotype.NEITHER: 0.0,
    Chronotype.MODERATE_EVENING: 1.0,
    Chronotype.DEFINITE_EVENING: 2.0,
}


@dataclass
class ChronotypeProfile:
    """An MEQ score, its chronotype and the usual wake and sleep hours (fractional, 0–24)."""

    meq_score: float
    chronotype: Chronotype
    wake_hour: float
    sleep_hour: float
    tau: float = 24.2


@dataclass
class CircadianState:
    """State at one hour: phase, drive (−0.5–0.5), alertness, pressure and hormones (0–1)."""

    phase: CircadianPhase
    alertness: float
    sleep_pressure: float
    circadian_drive: float
    melatonin: float
    cortisol: float


def classify_meq(score: float) -> Chronotype:
    """Return the chronotype of an MEQ score; a score outside 16–86 counts as ``NEITHER``."""
    for lo, hi, ct in MEQ_RANGES:
        if lo <= score <= hi:
            return ct
    return Chronotype.NEITHER


def profile_from_meq(score: float) -> ChronotypeProfile:
    """Build a profile from an MEQ score: wake 07:00 shifted by chronotype, sleep 16 h later."""
    ct = classify_meq(score)
    wake = 7.0 + WAKE_OFFSETS[ct]
    sleep = wake + 16.0
    return ChronotypeProfile(score, ct, wake, sleep % 24)


def circular_mean_hour(hours: list[float]) -> float:
    """Mean of clock hours on the 24-hour circle, in [0, 24).

    Clock hours wrap at midnight, so they are averaged as angles: 23:30 and 00:30 average to
    00:00, not 12:00 (Fisher, *Statistical Analysis of Circular Data*, 1993, §2.2).

    Parameters
    ----------
    hours : list[float]
        Clock hours to average on a 24-hour circle.

    Returns
    -------
    float
        Mean clock hour accounting for wraparound at midnight.

    Raises
    ------
    ValueError
        If ``hours`` is empty, holds a non-finite value, or its hours cancel out (no defined
        mean, e.g. 00:00 and 12:00).
    """
    if not hours:
        raise ValueError("at least one clock hour is needed")
    if not all(math.isfinite(h) for h in hours):
        raise ValueError("clock hours must be finite")
    sin_sum = sum(math.sin(2.0 * math.pi * h / 24.0) for h in hours)
    cos_sum = sum(math.cos(2.0 * math.pi * h / 24.0) for h in hours)
    if math.hypot(sin_sum, cos_sum) < 1e-9 * len(hours):
        raise ValueError("the clock hours cancel out and have no defined mean")
    hour = (math.atan2(sin_sum, cos_sum) * 24.0 / (2.0 * math.pi)) % 24.0
    # A mean just below midnight can round up to exactly 24.0; that is 00:00.
    return 0.0 if hour >= 24.0 else hour


def _signed_hours_from(reference: float, hour: float) -> float:
    """Hours from ``hour`` to ``reference`` on the clock circle, in [-12, 12)."""
    return (reference - hour + 12.0) % 24.0 - 12.0


def profile_from_sleep_logs(wake_times: list[float], sleep_times: list[float]) -> ChronotypeProfile:
    """MCTQ-style mid-sleep → MEQ-equivalent. Times in fractional hours.

    Mid-sleeps are averaged on the clock circle (:func:`circular_mean_hour`), and the distance
    from the neutral 04:00 is taken the short way round the clock.

    Parameters
    ----------
    wake_times : list[float]
        Recorded wake times paired with sleep onset times.
    sleep_times : list[float]
        Recorded sleep onset times.

    Returns
    -------
    ChronotypeProfile
        Estimated chronotype from paired sleep and wake times.

    Notes
    -----
    ``ValueError`` — If there are no logs, or the mid-sleeps cancel out.
    """
    mid_sleeps = []
    for w, s in zip(wake_times, sleep_times, strict=False):
        if w < s:
            w += 24
        mid_sleeps.append((s + (w - s) / 2) % 24)
    avg_mid = circular_mean_hour(mid_sleeps)
    # Mid-sleep 4h = neutral (MEQ~51); each hour earlier +10 MEQ
    meq = max(16, min(86, 51 + _signed_hours_from(4.0, avg_mid) * 10))
    return profile_from_meq(meq)


def estimate_state(
    profile: ChronotypeProfile, current_hour: float, sleep_debt_h: float = 0.0
) -> CircadianState:
    """Two-process circadian state estimation."""
    hours_awake = (current_hour - profile.wake_hour) % 24
    # Process S: exponential rise, τ=18.2h — Borbély 1982
    sleep_pressure = 1.0 - math.exp(-hours_awake / 18.2) + 0.05 * sleep_debt_h
    sleep_pressure = min(1.0, max(0.0, sleep_pressure))
    # Process C: circadian sinusoid, peak ~2–3h after wake
    phase_angle = 2 * math.pi * (current_hour - profile.wake_hour - 2.5) / profile.tau
    circadian_drive = 0.5 * math.sin(phase_angle)
    alertness = max(0, min(1, 0.5 + circadian_drive - 0.3 * sleep_pressure))

    # Melatonin: peak ~3.5h after sleep onset — Zisapel 2018
    mel_phase = 2 * math.pi * (current_hour - profile.sleep_hour - 3.5) / 24
    melatonin = max(0, 0.5 * (1 + math.cos(mel_phase)))
    # Cortisol: peak ~1h after wake — Fries et al. 2009
    cort_phase = 2 * math.pi * (current_hour - profile.wake_hour - 1.0) / 24
    cortisol = max(0, 0.5 * (1 + math.cos(cort_phase)))

    phase = _determine_phase(hours_awake, alertness, sleep_pressure)
    return CircadianState(
        phase,
        round(alertness, 3),
        round(sleep_pressure, 3),
        round(circadian_drive, 3),
        round(melatonin, 3),
        round(cortisol, 3),
    )


def _determine_phase(hours_awake: float, alertness: float, sleep_pressure: float) -> CircadianPhase:
    """Classify the circadian phase from hours awake, alertness, and sleep pressure."""
    if hours_awake < 0.5:
        return CircadianPhase.WAKE_TRANSITION
    if sleep_pressure > 0.8:
        return CircadianPhase.SLEEP_ONSET
    if alertness < 0.2:
        return CircadianPhase.DEEP_SLEEP
    if 4 < hours_awake < 7 and alertness < 0.5:
        return CircadianPhase.POST_LUNCH_DIP
    if hours_awake < 8:
        return CircadianPhase.WAKE_MAINTENANCE
    if hours_awake > 12 and sleep_pressure > 0.5:
        return CircadianPhase.SLEEP_PRESSURE
    if hours_awake > 10:
        return CircadianPhase.EVENING_PEAK
    return CircadianPhase.WAKE_MAINTENANCE


def get_frequencies(phase: CircadianPhase) -> dict[str, Any]:
    """Return the primary, carrier and additional frequencies in Hz for a circadian phase."""
    primary, carrier, additional = PHASE_FREQUENCIES[phase]
    return {"primary_hz": primary, "carrier_hz": carrier, "additional_hz": additional}


def recommend_session(
    profile: ChronotypeProfile, goal: SessionGoal, current_hour: float
) -> dict[str, Any]:
    """Recommend a session for ``goal`` now: phase frequencies, intensity (0.5–1.5) and duration."""
    state = estimate_state(profile, current_hour)
    freqs = get_frequencies(state.phase)
    intensity = max(0.5, min(1.5, alertness_to_intensity(state.alertness, goal)))
    return {
        "goal": goal.value,
        "circadian_phase": state.phase.value,
        "alertness": state.alertness,
        "frequencies": freqs,
        "intensity_modifier": round(intensity, 2),
        "recommended_duration_min": _duration_for_goal(goal),
    }


def alertness_to_intensity(alertness: float, goal: SessionGoal) -> float:
    """Map alertness to an intensity factor: lower when alert for sleep goals, higher for focus."""
    if goal in (SessionGoal.SLEEP_PREPARATION, SessionGoal.SLEEP_INDUCTION):
        return 0.5 + 0.5 * (1 - alertness)
    if goal in (SessionGoal.FOCUS_WORK, SessionGoal.MORNING_ACTIVATION):
        return 0.7 + 0.6 * alertness
    return 0.8 + 0.2 * alertness


def _duration_for_goal(goal: SessionGoal) -> int:
    durations = {
        SessionGoal.MORNING_ACTIVATION: 15,
        SessionGoal.FOCUS_WORK: 25,
        SessionGoal.CREATIVITY: 20,
        SessionGoal.AFTERNOON_RECOVERY: 15,
        SessionGoal.EVENING_WIND_DOWN: 20,
        SessionGoal.SLEEP_PREPARATION: 30,
        SessionGoal.SLEEP_INDUCTION: 45,
    }
    return durations.get(goal, 20)
