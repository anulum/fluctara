# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Causal calibration runtime tests
"""Deterministic end-to-end calibration through the public causal facade."""

from __future__ import annotations

import pytest

from fluctara.causal import (
    CalibrationDesign,
    calibrate_protocol,
    kernel_backend,
    verify_calibration_report,
)
from tests.causal_support import protocol


def _design(*, decisions: int, noise: float = 1.0) -> CalibrationDesign:
    return CalibrationDesign(
        trials=64,
        decisions_per_trial=decisions,
        effect_sizes=(0.0, 1.0, 2.0),
        noise_standard_deviation=noise,
        autoregression=0.4,
        missing_fraction=0.1,
        simulation_seed=17,
    )


def test_calibration_measures_type_i_power_regret_and_missingness() -> None:
    causal_protocol = protocol(
        analysis_looks=(32, 64),
        maximum_burden=64,
    )
    report = calibrate_protocol(causal_protocol, _design(decisions=64))
    assert verify_calibration_report(report)
    assert report.backend == kernel_backend()
    assert report.empirical_familywise_type_i_error == 0.0625
    assert report.type_i_within_tolerance
    assert tuple(point.rejection_fraction for point in report.power) == (
        0.0625,
        0.90625,
        1.0,
    )
    assert report.power_monotonic
    assert report.mean_regret_vs_oracle >= 0.0
    assert report.mean_regret_vs_baseline <= 0.0
    assert tuple(item.mechanism for item in report.missingness) == (
        "completely_at_random",
        "action_dependent",
        "outcome_dependent",
        "worst_case_bounded",
    )
    assert all(0.0 <= item.stable_conclusion_fraction <= 1.0 for item in report.missingness)
    assert not verify_calibration_report(report.model_copy(update={"mean_regret_vs_oracle": 0.0}))


def test_small_asymptotic_schedule_can_fail_calibration_without_fielding() -> None:
    causal_protocol = protocol()
    report = calibrate_protocol(
        causal_protocol,
        CalibrationDesign(
            trials=64,
            decisions_per_trial=16,
            effect_sizes=(0.0, 2.0, 4.0),
            noise_standard_deviation=0.5,
            autoregression=0.4,
            missing_fraction=0.1,
            simulation_seed=17,
        ),
    )
    assert report.empirical_familywise_type_i_error == 0.15625
    assert not report.type_i_within_tolerance
    assert report.power_monotonic

    lower_is_better = protocol(higher_is_better=False)
    lower_report = calibrate_protocol(
        lower_is_better,
        CalibrationDesign(
            trials=64,
            decisions_per_trial=16,
            effect_sizes=(0.0, 2.0),
            noise_standard_deviation=0.5,
            autoregression=0.4,
            missing_fraction=0.1,
            simulation_seed=23,
        ),
    )
    assert verify_calibration_report(lower_report)


def test_calibration_refuses_tampered_or_mismatched_protocols() -> None:
    causal_protocol = protocol()
    with pytest.raises(ValueError, match="protocol digest mismatch"):
        calibrate_protocol(
            causal_protocol.model_copy(update={"version": 2}),
            _design(decisions=16),
        )
    with pytest.raises(ValueError, match="must equal the final analysis look"):
        calibrate_protocol(causal_protocol, _design(decisions=32))
