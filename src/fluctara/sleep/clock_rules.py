# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Explicit clock-only tone suggestions
"""Unvalidated editorial tone choices from caller-declared clock preferences.

These rules infer no hormones, sleep stage, alertness, optimal timing or benefit.
All inputs use the caller's chosen civil clock without a timezone conversion.
"""

from __future__ import annotations

from typing import Any

from fluctara.sleep.observations import clock_minutes


def clock_suggestion(profile: dict[str, Any] | None, current_hour: int) -> dict[str, Any]:
    """Return a source-labelled, minute-aware circular clock rule result.

    Parameters
    ----------
    profile : dict[str, Any] | None
        Reported clock preferences or ``None`` for ephemeral 07:00/23:00 defaults.
    current_hour : int
        Caller's civil clock hour, 0–23; zero remains explicit midnight.

    Returns
    -------
    dict[str, Any]
        A declared tone in Hz and transparent rule inputs. ``protocol`` is null:
        the old invented identifiers did not name an executable protocol.

    Raises
    ------
    ValueError
        If the hour or stored clock inputs are invalid.
    """
    if not 0 <= current_hour <= 23:
        raise ValueError("Clock hour must be within 0–23")
    selected = profile if profile is not None else {"wake_time": "07:00", "sleep_time": "23:00"}
    wake = clock_minutes(selected["wake_time"])
    sleep = clock_minutes(selected["sleep_time"])
    awake_span = (sleep - wake) % 1440
    if awake_span == 0:
        raise ValueError("Wake and sleep clock preferences must differ")
    elapsed = (current_hour * 60 - wake) % 1440
    if elapsed >= awake_span:
        phase, frequency = "night", 2.0
    elif elapsed < min(180, awake_span / 3):
        phase, frequency = "morning", 18.0
    elif elapsed < awake_span / 2:
        phase, frequency = "midday", 14.0
    elif elapsed < awake_span - min(120, awake_span / 3):
        phase, frequency = "afternoon", 10.0
    else:
        phase, frequency = "evening", 4.0
    return {
        "phase": phase,
        "hour": current_hour,
        "frequency": frequency,
        "protocol": None,
        "description": (
            "Editorial tone choice from declared clock preferences; effects are unqualified"
        ),
        "frequency_source": "editorial_catalogue",
        "rule_id": "reported_clock_segments_v1",
        "wake_time": selected["wake_time"],
        "sleep_time": selected["sleep_time"],
        "elapsed_since_wake_min": elapsed,
        "declared_awake_span_min": awake_span,
        "profile_source": selected.get("measurement_source", "legacy_unknown")
        if profile is not None
        else "editorial_default",
    }
