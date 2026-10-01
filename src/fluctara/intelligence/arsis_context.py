# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ARSIS editorial context
"""Select editorial goals from supplied context without imputing observations."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import datetime

from fluctara.intelligence.arsis_catalogue import GOAL_ALIASES


def normalise_goal(goal: object) -> str | None:
    """Resolve an existing goal alias; unknown goal names remain unresolved.

    Parameters
    ----------
    goal : object
        Goal alias/name for normalisation, or canonical goal for editorial bonus selection;
        unknown names do not qualify.

    Returns
    -------
    str | None
        Canonical existing goal, or None for unknown and non-string values.
    """
    return GOAL_ALIASES.get(goal.strip().lower()) if isinstance(goal, str) else None


def time_bucket(now: datetime) -> str:
    """Map the supplied clock hour to an editorial scheduling bucket.

    Parameters
    ----------
    now : datetime
        Supplied datetime whose hour selects a scheduling bucket; no timezone conversion is
        performed.

    Returns
    -------
    str
        early_morning (05–08), morning (08–12), afternoon (12–17), evening (17–21), night
        (21–24) or late_night (00–05), with exclusive upper bounds.
    """
    hour = now.hour
    if 5 <= hour < 8:
        return "early_morning"
    if 8 <= hour < 12:
        return "morning"
    if 12 <= hour < 17:
        return "afternoon"
    if 17 <= hour < 21:
        return "evening"
    if 21 <= hour < 24:
        return "night"
    return "late_night"


def infer_state(biometrics: Mapping[str, float | None]) -> str:
    """Return a heuristic context label using present values, including zero.

    Missing inputs cannot qualify a label. This is an editorial label of
    caller-supplied context, not a physiological or psychiatric diagnosis.

    Parameters
    ----------
    biometrics : Mapping[str, float | None]
        Supplied context: HRV RMSSD/SDNN in ms, heart_rate in BPM and
        stress/recovery/sleep/body_battery on 0–100 scales. Missing values remain unknown;
        these inputs do not establish device provenance.

    Returns
    -------
    str
        First qualifying editorial context label; neutral for other supplied values and
        unknown when all values are absent. It is not a diagnosis.
    """
    stress = biometrics.get("stress_level")
    recovery = biometrics.get("recovery_score")
    battery = biometrics.get("body_battery")
    hrv = biometrics.get("hrv_rmssd")
    heart_rate = biometrics.get("heart_rate")
    if stress is not None and float(stress) >= 70:
        return "stressed"
    if stress is not None and float(stress) >= 50:
        return "anxious"
    if (recovery is not None and float(recovery) < 40) or (
        battery is not None and float(battery) < 30
    ):
        return "fatigued"
    if hrv is not None and float(hrv) >= 50:
        return "calm"
    if heart_rate is not None and float(heart_rate) >= 85:
        return "alert"
    return "neutral" if any(v is not None for v in biometrics.values()) else "unknown"


def select_goal(
    preferred_goals: list[str],
    circadian_preferences: Mapping[str, object],
    biometrics: Mapping[str, float | None],
    requested_goal: str | None,
    now: datetime,
) -> str:
    """Prioritise a requested goal, stored schedule, context and user preference.

    Time-based defaults are editorial choices. An absent biometric observation
    is never treated as stress, fatigue or any other observed state.

    Parameters
    ----------
    preferred_goals : list[str]
        Stored ordered canonical goals; the first is used after requested, schedule and
        context choices.
    circadian_preferences : Mapping[str, object]
        Stored time-bucket goal keys, such as morning_goal; only recognised aliases qualify.
    biometrics : Mapping[str, float | None]
        Supplied context: HRV RMSSD/SDNN in ms, heart_rate in BPM and
        stress/recovery/sleep/body_battery on 0–100 scales. Missing values remain unknown;
        these inputs do not establish device provenance.
    requested_goal : str | None
        Existing goal or alias to prioritise; unknown names fall through to editorial
        selection.
    now : datetime
        Supplied datetime whose hour selects a scheduling bucket; no timezone conversion is
        performed.

    Returns
    -------
    str
        Requested goal, recognised schedule, qualifying context goal, first preference or
        time default, in that order.
    """
    normalised = normalise_goal(requested_goal)
    if normalised:
        return normalised
    bucket = time_bucket(now)
    scheduled = normalise_goal(circadian_preferences.get(f"{bucket}_goal"))
    if scheduled:
        return scheduled
    state = infer_state(biometrics)
    if state in {"stressed", "anxious"}:
        return "stress_relief"
    if state == "fatigued":
        return "sleep" if bucket in {"night", "late_night"} else "relaxation"
    if state == "alert":
        return "focus"
    if state == "calm" and bucket in {"early_morning", "evening"}:
        return "meditation"
    if preferred_goals:
        return preferred_goals[0]
    return "focus" if bucket in {"morning", "afternoon"} else "relaxation"


def biometric_goal_bonus(goal: str, biometrics: Mapping[str, float | None]) -> float:
    """Return an editorial rank adjustment only for supplied qualifying inputs.

    Parameters
    ----------
    goal : str
        Goal alias/name for normalisation, or canonical goal for editorial bonus selection;
        unknown names do not qualify.
    biometrics : Mapping[str, float | None]
        Supplied context: HRV RMSSD/SDNN in ms, heart_rate in BPM and
        stress/recovery/sleep/body_battery on 0–100 scales. Missing values remain unknown;
        these inputs do not establish device provenance.

    Returns
    -------
    float
        Dimensionless editorial rank adjustment between 0 and 0.10, only when a supplied
        input qualifies.
    """
    stress = biometrics.get("stress_level")
    recovery = biometrics.get("recovery_score")
    battery = biometrics.get("body_battery")
    sleep = biometrics.get("sleep_quality")
    if goal in {"stress_relief", "relaxation"} and stress is not None and float(stress) >= 55:
        return 0.08
    if goal == "sleep" and (
        (sleep is not None and float(sleep) < 45) or (battery is not None and float(battery) < 35)
    ):
        return 0.10
    if (
        goal in {"focus", "cognitive_enhancement"}
        and recovery is not None
        and float(recovery) >= 65
    ):
        return 0.08
    if goal == "energy" and battery is not None and float(battery) < 50:
        return 0.06
    return 0.0
