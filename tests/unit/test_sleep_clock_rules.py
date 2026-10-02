# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Editorial civil-clock rule behaviour
"""Verify minute/day-wrap semantics and explicitly unqualified rule provenance."""

from __future__ import annotations

import pytest

from fluctara.sleep.clock_rules import clock_suggestion


@pytest.mark.parametrize(
    ("hour", "phase", "frequency"),
    [
        (0, "night", 2.0),
        (7, "morning", 18.0),
        (12, "midday", 14.0),
        (16, "afternoon", 10.0),
        (21, "evening", 4.0),
        (23, "night", 2.0),
    ],
)
def test_default_rules_are_ephemeral_editorial_inputs(
    hour: int, phase: str, frequency: float
) -> None:
    """Exact declared tones carry rule/source inputs and no executable protocol."""
    result = clock_suggestion(None, hour)
    assert (result["phase"], result["frequency"]) == (phase, frequency)
    assert result["profile_source"] == "editorial_default"
    assert result["frequency_source"] == "editorial_catalogue"
    assert result["protocol"] is None and result["hour"] == hour
    assert result["rule_id"] == "reported_clock_segments_v1"


def test_shift_across_midnight_keeps_clock_minutes_and_source() -> None:
    """07:15 preference closes an overnight window at07:15, rather than07:00."""
    profile = {"wake_time": "22:30", "sleep_time": "07:15", "measurement_source": "user_report"}
    at_midnight = clock_suggestion(profile, 0)
    assert at_midnight["elapsed_since_wake_min"] == 90
    assert at_midnight["declared_awake_span_min"] == 525
    assert at_midnight["phase"] == "morning"
    assert clock_suggestion(profile, 7)["phase"] == "evening"
    assert clock_suggestion(profile, 8)["phase"] == "night"
    assert at_midnight["profile_source"] == "user_report"
    assert profile["sleep_time"] == "07:15"


@pytest.mark.parametrize("hour", [-1, 24])
def test_invalid_hour_is_rejected(hour: int) -> None:
    """Invalid civil-clock input never becomes a fabricated night suggestion."""
    with pytest.raises(ValueError, match="hour"):
        clock_suggestion(None, hour)


def test_invalid_or_ambiguous_stored_clock_is_not_a_default() -> None:
    """Corrupt/equal legacy clocks propagate an error instead of personal guidance."""
    with pytest.raises(ValueError, match="HH:MM"):
        clock_suggestion({"wake_time": "broken", "sleep_time": "23:00"}, 12)
    with pytest.raises(ValueError, match="differ"):
        clock_suggestion({"wake_time": "07:00", "sleep_time": "07:00"}, 12)
    assert (
        clock_suggestion({"wake_time": "07:00", "sleep_time": "23:00"}, 12)["profile_source"]
        == "legacy_unknown"
    )
