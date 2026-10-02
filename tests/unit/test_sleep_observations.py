# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sleep observation public input and projection contracts
"""Validate direct-library boundaries and independent provenance projections."""

from __future__ import annotations

from copy import deepcopy
from typing import Any

import pytest

from fluctara.sleep.observations import (
    SleepRecordConflict,
    append_stage,
    clock_minutes,
    project_record,
    validate_limit,
    validate_profile,
    validate_report,
    validate_stage,
)


@pytest.mark.parametrize("duration", [-1.0, 1440.01, float("inf"), float("nan")])
def test_invalid_direct_minutes_do_not_change_a_record(duration: float) -> None:
    """Direct callers get the same finite/minute bounds as HTTP clients."""
    record: dict[str, Any] = {"stages_history": [], "current_stage": "awake"}
    before = deepcopy(record)
    with pytest.raises(ValueError):
        append_stage(record, "n3", duration, "reported-now")
    assert record == before


@pytest.mark.parametrize("clock", ["7:00", "24:00", "07:60", "-1:00", "07:00:00"])
def test_invalid_clock_is_not_normalised_into_a_preference(clock: str) -> None:
    """Strict HH:MM rejection prevents partial hour parsing."""
    with pytest.raises(ValueError):
        clock_minutes(clock)


def test_direct_input_limits_and_valid_clock_edges() -> None:
    """Public validation accepts explicit zero/bounds and rejects unsupported labels."""
    assert clock_minutes("00:00") == 0 and clock_minutes("23:59") == 1439
    validate_stage("awake", 0)
    validate_stage("n1", 1440)
    validate_profile("morning", "07:00", "23:00")
    validate_report("a" * 8000)
    validate_limit(1)
    validate_limit(100)
    with pytest.raises(ValueError):
        validate_stage("invented")
    with pytest.raises(ValueError, match="chronotype"):
        validate_profile("invented", "07:00", "23:00")
    with pytest.raises(ValueError, match="differ"):
        validate_profile("early", "07:00", "07:00")
    with pytest.raises(ValueError, match="8000"):
        validate_report("a" * 8001)
    for limit in [0, 101]:
        with pytest.raises(ValueError):
            validate_limit(limit)


def test_historical_projection_is_independent_and_keeps_unknown_origin() -> None:
    """Old invented scores never reach a public measurement or overwrite raw fields."""
    raw: dict[str, Any] = {
        "sleep_score": 100,
        "stages_history": [{"stage": "n3"}],
        "opaque": {"v": [1]},
    }
    before = deepcopy(raw)
    view = project_record(raw, "sleep_session")
    assert view["sleep_score"] is None and view["measurement_source"] == "legacy_unknown"
    view["opaque"]["v"].append(2)
    view["stages_history"].clear()
    assert raw == before
    with pytest.raises(ValueError, match="kind"):
        project_record(raw, "unrecognised")


def test_completed_or_full_document_rejects_an_append_without_contamination() -> None:
    """A lifecycle/resource refusal leaves both history and tally unchanged."""
    records: list[dict[str, Any]] = [
        {"ended_at": "frozen", "stages_history": []},
        {"stages_history": [{"stage": "n1"}] * 1024},
    ]
    for record in records:
        before = deepcopy(record)
        with pytest.raises(SleepRecordConflict):
            append_stage(record, "n3", 1, "later")
        assert record == before
