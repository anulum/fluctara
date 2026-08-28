# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Exposure Projection Advisor Tests
"""Every advisory preserves observed-versus-prior evidence boundaries."""

from __future__ import annotations

from fluctara.intelligence.dose_response import DoseResponseModel
from fluctara.intelligence.dose_response_advisor import (
    Advisory,
    AdvisoryBasis,
    AdvisoryKind,
    AdvisorySeverity,
    DoseResponseAdvisor,
)


def _model(
    responses: list[float],
    *,
    duration_min: float = 20.0,
    e_max: float = 85.0,
    ed50: float = 500.0,
    decay_rate: float = 0.015,
) -> DoseResponseModel:
    model = DoseResponseModel(e_max=e_max, ed50=ed50, decay_rate=decay_rate)
    for response in responses:
        model.add_session(response, duration_min)
    return model


def _kinds(advisories: list[Advisory]) -> set[AdvisoryKind]:
    return {advisory.kind for advisory in advisories}


def test_no_observations_exposes_no_personal_estimate() -> None:
    advisory = DoseResponseAdvisor().advise(DoseResponseModel())[0]

    assert advisory.kind is AdvisoryKind.INSUFFICIENT_DATA
    assert advisory.basis is AdvisoryBasis.OBSERVED_UNCONTROLLED_PATTERN
    assert advisory.severity is AdvisorySeverity.INFO
    assert "uncalibrated population priors" in advisory.message
    assert "No personal parameter" in advisory.claim_boundary


def test_reduced_response_is_observed_not_causal_tolerance() -> None:
    advisories = DoseResponseAdvisor().advise(_model([80.0, 80.0, 50.0, 50.0]))
    kinds = _kinds(advisories)

    assert AdvisoryKind.OBSERVED_RESPONSE_CHANGE in kinds
    assert AdvisoryKind.POPULATION_PRIOR_INTERVAL in kinds
    observed = next(
        item for item in advisories if item.kind is AdvisoryKind.OBSERVED_RESPONSE_CHANGE
    )
    assert observed.severity is AdvisorySeverity.WARNING
    assert observed.basis is AdvisoryBasis.OBSERVED_UNCONTROLLED_PATTERN
    assert "not a fitted tolerance effect" in observed.message
    assert dict(observed.evidence)["observed_retention_fraction"] == 0.625
    assert dict(observed.evidence)["confounders_controlled"] is False

    interval = next(
        item for item in advisories if item.kind is AdvisoryKind.POPULATION_PRIOR_INTERVAL
    )
    assert interval.basis is AdvisoryBasis.UNCALIBRATED_POPULATION_PRIOR
    assert "not your half-life" in interval.message
    assert dict(interval.evidence)["prior_uncertainty"] == "unquantified"


def test_mild_observed_reduction_is_a_notice() -> None:
    advisories = DoseResponseAdvisor().advise(_model([80.0, 80.0, 64.0, 64.0]))
    observed = next(
        item for item in advisories if item.kind is AdvisoryKind.OBSERVED_RESPONSE_CHANGE
    )
    assert observed.severity is AdvisorySeverity.NOTICE


def test_stable_or_short_history_never_creates_a_change_claim() -> None:
    stable = DoseResponseAdvisor().advise(_model([70.0, 72.0, 71.0, 73.0]))
    short = DoseResponseAdvisor().advise(_model([70.0, 40.0]))
    zero = DoseResponseAdvisor().advise(_model([0.0, 0.0, 50.0, 50.0]))

    assert AdvisoryKind.OBSERVED_RESPONSE_CHANGE not in _kinds(stable)
    assert AdvisoryKind.OBSERVED_RESPONSE_CHANGE not in _kinds(short)
    assert AdvisoryKind.OBSERVED_RESPONSE_CHANGE not in _kinds(zero)


def test_near_ceiling_is_only_a_prior_projection() -> None:
    advisories = DoseResponseAdvisor().advise(
        _model([100.0, 100.0, 100.0], duration_min=60.0, ed50=50.0)
    )
    projection = next(
        item for item in advisories if item.kind is AdvisoryKind.POPULATION_PRIOR_PROJECTION
    )

    assert projection.basis is AdvisoryBasis.UNCALIBRATED_POPULATION_PRIOR
    assert "not a personal ceiling or evidence of benefit" in projection.message
    evidence = dict(projection.evidence)
    assert evidence["personal_parameter_fit_available"] is False
    assert "population_prior_response_ceiling" in evidence
    assert "population_prior_effect_ceiling" not in evidence


def test_below_ceiling_interval_is_not_an_optimised_recommendation() -> None:
    projection = DoseResponseAdvisor().advise(_model([70.0]))[-1]
    assert "not an optimised personal recommendation" in projection.message
    assert dict(projection.evidence)["population_prior_next_interval_h"] is not None


def test_zero_decay_emits_no_timing_hypothesis() -> None:
    advisories = DoseResponseAdvisor().advise(_model([80.0, 80.0, 50.0, 50.0], decay_rate=0.0))
    interval = next(
        item for item in advisories if item.kind is AdvisoryKind.POPULATION_PRIOR_INTERVAL
    )
    projection = next(
        item for item in advisories if item.kind is AdvisoryKind.POPULATION_PRIOR_PROJECTION
    )

    assert "undefined" in interval.message
    assert dict(interval.evidence)["population_prior_decay_half_life_h"] is None
    assert "no timing hypothesis" in projection.message


def test_zero_ceiling_is_still_labelled_as_a_prior_projection() -> None:
    projection = DoseResponseAdvisor().advise(_model([50.0], e_max=0.0))[-1]
    assert projection.kind is AdvisoryKind.POPULATION_PRIOR_PROJECTION
    assert "configured 0 ceiling" in projection.message
