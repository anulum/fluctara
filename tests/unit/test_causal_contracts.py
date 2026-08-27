# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Causal contract tests
"""Validation contracts for offline causal protocols and results."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from fluctara.causal import (
    AnalysisGate,
    AssociationSummary,
    CalibrationDesign,
    CausalProtocolDesign,
    EffectConclusion,
    EffectEstimate,
    MissingnessSensitivity,
    PredictionSummary,
    ResultKind,
)


def _design() -> dict[str, object]:
    return {
        "protocol_id": "bounded-policy",
        "version": 1,
        "assignment_seed_sha256": "1" * 64,
        "outcome_id": "response",
        "outcome_unit": "points",
        "higher_is_better": True,
        "outcome_lower": -5.0,
        "outcome_upper": 5.0,
        "feature_names": ("context",),
        "feature_bound": 1.0,
        "coefficient_bound": 2.0,
        "learning_rate": 0.1,
        "baseline_probability": 0.5,
        "minimum_probability": 0.2,
        "maximum_probability": 0.8,
        "adaptation_strength": 0.2,
        "maximum_burden": 32,
        "analysis_looks": (8, 16),
    }


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"outcome_lower": 5.0}, "outcome_upper must exceed"),
        ({"feature_names": ("context", "context")}, "feature_names must be unique"),
        ({"baseline_probability": 0.1}, "baseline_probability must lie"),
        ({"minimum_probability": 0.9}, "minimum_probability must be below"),
        ({"analysis_looks": (16, 8)}, "analysis_looks must be strictly increasing"),
        ({"analysis_looks": (4, 8)}, "first analysis look requires"),
        ({"maximum_burden": 8}, "maximum_burden must reach"),
    ],
)
def test_protocol_design_rejects_incoherent_prespecification(
    changes: dict[str, object], message: str
) -> None:
    values = _design() | changes
    with pytest.raises(ValidationError, match=message):
        CausalProtocolDesign.model_validate(values)


def test_protocol_contract_is_closed_and_immutable() -> None:
    design = CausalProtocolDesign.model_validate(_design())
    assert design.authority == "offline_causal_calibration"
    assert design.schema_id == "fluctara.causal-protocol.v1"
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        CausalProtocolDesign.model_validate(_design() | {"live_fielding": True})
    with pytest.raises(ValidationError, match="frozen"):
        design.__setattr__("version", 2)


def test_calibration_design_requires_prespecified_null_and_ordered_alternatives() -> None:
    valid = CalibrationDesign(
        trials=64,
        decisions_per_trial=16,
        effect_sizes=(0.0, 1.0, 2.0),
        noise_standard_deviation=1.0,
        autoregression=0.4,
        simulation_seed=7,
    )
    assert valid.effect_sizes == (0.0, 1.0, 2.0)
    with pytest.raises(ValidationError, match="must begin with the null"):
        CalibrationDesign.model_validate({**valid.model_dump(), "effect_sizes": (0.5, 1.0)})
    with pytest.raises(ValidationError, match="strictly increasing"):
        CalibrationDesign.model_validate({**valid.model_dump(), "effect_sizes": (0.0, 2.0, 1.0)})


def test_result_labels_keep_causal_and_noncausal_evidence_distinct() -> None:
    prediction = PredictionSummary(
        protocol_sha256="1" * 64,
        prediction_id="next-response",
        predicted_value=1.25,
    )
    association = AssociationSummary(
        protocol_sha256="1" * 64,
        association_id="exposure-response",
        estimate=0.4,
    )
    assert prediction.result_kind is ResultKind.PREDICTION
    assert prediction.claim_boundary == "prediction_only"
    assert association.result_kind is ResultKind.ASSOCIATION
    assert association.claim_boundary == "association_only"
    with pytest.raises(ValidationError, match="prediction"):
        PredictionSummary.model_validate(
            {**prediction.model_dump(), "result_kind": ResultKind.ASSOCIATION}
        )
    with pytest.raises(ValidationError, match="association"):
        AssociationSummary.model_validate(
            {**association.model_dump(), "result_kind": ResultKind.PREDICTION}
        )


def _causal_result() -> dict[str, object]:
    return {
        "protocol_sha256": "1" * 64,
        "result_kind": ResultKind.ESTIMATED_CAUSAL_EXCURSION_EFFECT,
        "conclusion": EffectConclusion.BENEFIT,
        "analysis_look": 8,
        "eligible_randomised_decisions": 8,
        "complete_outcomes": 8,
        "missing_outcomes": 0,
        "low_adherence_decisions": 0,
        "estimate": 1.0,
        "standard_error": 0.2,
        "confidence_lower": 0.6,
        "confidence_upper": 1.4,
        "allocated_alpha": 0.025,
        "minimum_propensity": 0.2,
        "maximum_propensity": 0.8,
        "maximum_observed_weight": 2.0,
        "missingness_sensitivity": MissingnessSensitivity(
            missing_decisions=0,
            lower_effect=1.0,
            upper_effect=1.0,
            sign_stable=True,
        ),
        "failed_gates": (),
    }


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        (
            {"result_kind": ResultKind.UNAVAILABLE},
            "unavailable results require an unavailable conclusion",
        ),
        (
            {
                "result_kind": ResultKind.UNAVAILABLE,
                "conclusion": EffectConclusion.UNAVAILABLE,
            },
            "cannot carry causal estimates",
        ),
        (
            {
                "result_kind": ResultKind.UNAVAILABLE,
                "conclusion": EffectConclusion.UNAVAILABLE,
                "estimate": None,
                "standard_error": None,
                "confidence_lower": None,
                "confidence_upper": None,
                "allocated_alpha": None,
                "minimum_propensity": None,
                "maximum_propensity": None,
                "maximum_observed_weight": None,
                "missingness_sensitivity": None,
            },
            "require at least one failed gate",
        ),
        (
            {"conclusion": EffectConclusion.UNAVAILABLE},
            "require an interpretable conclusion",
        ),
        ({"standard_error": None}, "require complete estimate diagnostics"),
        ({"failed_gates": (AnalysisGate.EXCESSIVE_WEIGHT,)}, "cannot retain failed gates"),
    ],
)
def test_causal_result_contract_rejects_mixed_or_incomplete_states(
    changes: dict[str, object], message: str
) -> None:
    with pytest.raises(ValidationError, match=message):
        EffectEstimate.model_validate(_causal_result() | changes)


def test_causal_result_contract_accepts_complete_causal_and_unavailable_states() -> None:
    causal = EffectEstimate.model_validate(_causal_result())
    assert causal.result_kind is ResultKind.ESTIMATED_CAUSAL_EXCURSION_EFFECT
    unavailable = EffectEstimate.model_validate(
        {
            **_causal_result(),
            "result_kind": ResultKind.UNAVAILABLE,
            "conclusion": EffectConclusion.UNAVAILABLE,
            "estimate": None,
            "standard_error": None,
            "confidence_lower": None,
            "confidence_upper": None,
            "allocated_alpha": None,
            "minimum_propensity": None,
            "maximum_propensity": None,
            "maximum_observed_weight": None,
            "missingness_sensitivity": None,
            "failed_gates": (AnalysisGate.UNSCHEDULED_LOOK,),
        }
    )
    assert unavailable.result_kind is ResultKind.UNAVAILABLE
