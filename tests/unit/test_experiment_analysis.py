# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Descriptive N-of-1 analysis tests
"""Verify missingness, adherence, exact inference, and type-I calibration."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from fluctara.contracts.self_tracking_results import PeriodObservation
from fluctara.contracts.self_tracking_study import (
    FrozenOutcomeRegistry,
    FrozenProgramme,
    PeriodPlan,
    StudyProtocol,
)
from fluctara.experiments.analysis import analyse_study, calibrate_type_i_error
from fluctara.experiments.assignment import build_protocol
from tests.unit.test_experiment_assignment import NOW, _request


def _protocol(cycles: int = 3) -> StudyProtocol:
    return build_protocol(
        study_id=f"study-analysis-{cycles}",
        request=_request(cycles=cycles),
        programme_a=FrozenProgramme(
            programme_id="programme.a",
            version="1.0.0",
            name="Programme A",
            content_sha256="a" * 64,
            qualification_id="qualification.a",
            qualification_version=1,
            qualification_sha256="c" * 64,
        ),
        programme_b=FrozenProgramme(
            programme_id="programme.b",
            version="1.0.0",
            name="Programme B",
            content_sha256="b" * 64,
            qualification_id="qualification.b",
            qualification_version=1,
            qualification_sha256="d" * 64,
        ),
        outcome_registry=FrozenOutcomeRegistry(
            registry_id="registry.personal",
            revision=1,
            registry_sha256="e" * 64,
            primary_outcome_id="outcome.focus",
            primary_outcome_label="Focus",
            unit="{score}",
            direction="higher_better",
        ),
        created_at=NOW,
    )


def _observation(
    protocol_sha256: str,
    index: int,
    value: float | None,
    adherence: float = 1.0,
) -> PeriodObservation:
    return PeriodObservation(
        protocol_sha256=protocol_sha256,
        period_index=index,
        adherence=adherence,
        outcome_value=value,
        missing_reason=None if value is not None else "Not recorded",
        recorded_at=datetime(2026, 8, 27, 17, index, tzinfo=UTC),
    )


def _condition_value(period: PeriodPlan) -> str:
    assert period.condition is not None
    return period.condition.value


def test_analysis_uses_only_complete_adherent_prespecified_cycles() -> None:
    protocol = _protocol()
    interventions = [
        item
        for item in protocol.schedule
        if item.cycle_index is not None and item.condition is not None
    ]
    values = {0: {"A": 3.0, "B": 5.0}, 1: {"A": 4.0, "B": 7.0}, 2: {"A": 8.0, "B": 2.0}}
    observations = [
        _observation(
            protocol.protocol_sha256,
            item.period_index,
            values[item.cycle_index or 0][_condition_value(item)],
            0.4 if item.cycle_index == 2 and _condition_value(item) == "B" else 1.0,
        )
        for item in interventions
    ]
    missing_a = next(
        index
        for index, item in enumerate(interventions)
        if item.cycle_index == 1 and _condition_value(item) == "A"
    )
    observations[missing_a] = _observation(
        protocol.protocol_sha256,
        interventions[missing_a].period_index,
        None,
    )

    result = analyse_study(protocol, observations)

    assert result.status == "descriptive_complete"
    assert result.analyzable_cycles == 1
    assert result.mean_difference_b_minus_a == 2.0
    assert result.exact_randomization_p_value is None
    assert result.condition_a.observed_periods == 2
    assert result.condition_a.missing_periods == 1
    assert result.condition_b.low_adherence_periods == 1
    assert "does not establish causality" in " ".join(result.limitations)


def test_exact_randomisation_test_and_insufficient_result_are_explicit() -> None:
    protocol = _protocol(2)
    interventions = [
        item
        for item in protocol.schedule
        if item.cycle_index is not None and item.condition is not None
    ]
    complete = [
        _observation(
            protocol.protocol_sha256,
            item.period_index,
            1.0 if _condition_value(item) == "A" else 4.0,
        )
        for item in interventions
    ]
    result = analyse_study(protocol, complete)
    empty = analyse_study(protocol, ())

    assert result.exact_randomization_p_value == 0.5
    assert result.mean_difference_b_minus_a == 3.0
    assert empty.status == "insufficient_data"
    assert empty.mean_difference_b_minus_a is None
    assert empty.condition_a.missing_periods == 2


def test_type_i_calibration_is_deterministic_and_conservative() -> None:
    result = calibrate_type_i_error(6, null_series=8)
    assert result.passes is True
    assert result.assignments_per_series == 64
    assert result.empirical_rejection_rate <= 0.05 + 1 / 64
    assert calibrate_type_i_error(6, null_series=8) == result


@pytest.mark.parametrize(
    ("cycles", "alpha", "series", "message"),
    [
        (1, 0.05, 1, "cycles"),
        (9, 0.05, 1, "cycles"),
        (2, 0.0, 1, "alpha"),
        (2, 1.0, 1, "alpha"),
        (2, 0.05, 0, "null_series"),
    ],
)
def test_type_i_calibration_rejects_invalid_bounds(
    cycles: int, alpha: float, series: int, message: str
) -> None:
    with pytest.raises(ValueError, match=message):
        calibrate_type_i_error(cycles, alpha=alpha, null_series=series)
