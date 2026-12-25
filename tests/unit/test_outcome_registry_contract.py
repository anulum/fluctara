# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Outcome Registry Contract Tests
"""Outcome vocabulary, inference ceilings and canonical revision tests."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

import pytest
from jsonschema import Draft202012Validator
from pydantic import ValidationError

from fluctara.contracts.outcome_registry import (
    AggregationMethod,
    AnalysisContract,
    AnalysisEndpoint,
    ClaimCeiling,
    EndpointPurpose,
    MeaningfulChange,
    MeaningfulChangeBasis,
    MissingDataPlan,
    MissingDataStrategy,
    MultiplicityMethod,
    MultiplicityPlan,
    ObservationWindow,
    OutcomeDefinition,
    OutcomeRegistryCreate,
    OutcomeRegistryRevision,
    RegistryContent,
    ResponsivenessEvidence,
    ResponsivenessState,
    SurrogateStatus,
    build_outcome_registry_revision,
    canonical_outcome_registry_json,
    outcome_registry_digest,
    parse_outcome_registry,
)

FIXTURE = Path("tests/fixtures/outcome_registry_v1_examples.json")
SCHEMA = Path("schemas/fluctara.outcome-registry.v1.schema.json")
NOW = datetime(2026, 8, 27, 13, 33, 36, tzinfo=UTC)


def _examples() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE.read_text()))


def _payload() -> dict[str, Any]:
    payload: dict[str, Any] = deepcopy(_examples()["self_regulation"])
    return payload


def _content(payload: dict[str, Any] | None = None) -> RegistryContent:
    source = payload or _payload()
    return RegistryContent.model_validate(
        {
            key: value
            for key, value in source.items()
            if key in {"context_of_use", "outcomes", "analyses", "provenance_refs"}
        }
    )


def _revision(payload: dict[str, Any] | None = None) -> OutcomeRegistryRevision:
    source = payload or _payload()
    return build_outcome_registry_revision(
        registry_id=source["registry_id"],
        revision=1,
        operator_id="operator.research",
        created_at=NOW,
        previous_revision_sha256=None,
        content=_content(source),
    )


def test_representative_nonclinical_and_synthetic_contracts_are_valid() -> None:
    examples = _examples()
    self_regulation = OutcomeRegistryCreate.model_validate(examples["self_regulation"])
    synthetic = OutcomeRegistryCreate.model_validate(examples["synthetic_research_contract"])
    assert {item.role.value for item in self_regulation.outcomes} == {
        "subjective_goal",
        "proximal_signal",
        "digital_measure",
        "harm",
        "adherence",
        "context",
        "operational",
    }
    assert synthetic.outcomes[0].role.value == "validated_outcome"
    assert synthetic.outcomes[0].claim_ceiling is ClaimCeiling.MEASUREMENT_DESCRIPTION


def test_published_schema_is_valid_and_accepts_canonical_revision() -> None:
    schema = json.loads(SCHEMA.read_text())
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(
        schema,
        format_checker=Draft202012Validator.FORMAT_CHECKER,
    ).validate(json.loads(canonical_outcome_registry_json(_revision())))


def test_revision_round_trip_preserves_canonical_digest() -> None:
    revision = _revision()
    encoded = canonical_outcome_registry_json(revision)
    reparsed = parse_outcome_registry(encoded)
    assert reparsed == revision
    assert outcome_registry_digest(reparsed) == revision.registry_sha256


def test_revision_parser_accepts_bytes_and_mappings() -> None:
    revision = _revision()
    encoded = canonical_outcome_registry_json(revision)
    assert parse_outcome_registry(encoded.encode()) == revision
    assert parse_outcome_registry(json.loads(encoded)) == revision


def test_observation_window_rejects_empty_interval() -> None:
    with pytest.raises(ValidationError, match="end must follow"):
        ObservationWindow(
            start_offset_s=1.0,
            end_offset_s=1.0,
            aggregation=AggregationMethod.MEAN,
        )


def test_evaluated_responsiveness_requires_context_and_evidence() -> None:
    with pytest.raises(ValidationError, match="requires context and evidence"):
        ResponsivenessEvidence(
            state=ResponsivenessState.HYPOTHESES_SUPPORTED,
            context="Synthetic context",
        )


def test_unevaluated_responsiveness_rejects_evidence() -> None:
    with pytest.raises(ValidationError, match="requires context and evidence"):
        ResponsivenessEvidence(
            state=ResponsivenessState.NOT_EVALUATED,
            context="Unexpected context",
            hypothesis_refs=("urn:fluctara:test:unexpected",),
        )


def test_unestablished_meaningful_change_rejects_threshold() -> None:
    with pytest.raises(ValidationError, match="cannot carry a threshold"):
        MeaningfulChange(
            basis=MeaningfulChangeBasis.NOT_ESTABLISHED,
            threshold=1.0,
            unit="{score}",
            population_context="Synthetic context",
            evidence_refs=("urn:fluctara:test:threshold",),
        )


def test_established_meaningful_change_requires_complete_provenance() -> None:
    with pytest.raises(ValidationError, match="requires threshold, unit, context and evidence"):
        MeaningfulChange(
            basis=MeaningfulChangeBasis.ANCHOR_SUPPORTED,
            threshold=1.0,
            unit="{score}",
        )


def test_instrument_manual_meaningful_change_is_explicitly_grounded() -> None:
    value = MeaningfulChange(
        basis=MeaningfulChangeBasis.INSTRUMENT_MANUAL,
        threshold=2.0,
        unit="{score}",
        population_context="Synthetic manual context",
        evidence_refs=("urn:fluctara:test:manual",),
    )
    assert value.threshold == 2.0


def test_validated_outcome_requires_validation_evidence() -> None:
    value = _examples()["synthetic_research_contract"]["outcomes"][0]
    value["validation_evidence_refs"] = []
    with pytest.raises(ValidationError, match="requires validation evidence"):
        OutcomeDefinition.model_validate(value)


def test_validated_outcome_requires_evaluated_responsiveness() -> None:
    value = _examples()["synthetic_research_contract"]["outcomes"][0]
    value["responsiveness"] = {
        "state": "not_evaluated",
        "context": None,
        "hypothesis_refs": [],
    }
    with pytest.raises(ValidationError, match="requires evaluated responsiveness"):
        OutcomeDefinition.model_validate(value)


def test_nonvalidated_role_rejects_validation_evidence() -> None:
    value = _payload()["outcomes"][1]
    value["validation_evidence_refs"] = ["urn:fluctara:test:invalid-validation"]
    with pytest.raises(ValidationError, match="reserved for validated outcomes"):
        OutcomeDefinition.model_validate(value)


def test_context_metric_rejects_meaningful_change_threshold() -> None:
    value = _payload()["outcomes"][5]
    value["meaningful_change"] = {
        "basis": "anchor_supported",
        "threshold": 1.0,
        "unit": "{category}",
        "population_context": "Synthetic context",
        "evidence_refs": ["urn:fluctara:test:context-threshold"],
    }
    with pytest.raises(ValidationError, match="cannot assert meaningful change"):
        OutcomeDefinition.model_validate(value)


def test_nonreport_source_rejects_self_report_claim() -> None:
    value = _payload()["outcomes"][2]
    value["claim_ceiling"] = "nonclinical_self_report"
    with pytest.raises(ValidationError, match="non-report sources"):
        OutcomeDefinition.model_validate(value)


def test_subjective_goal_requires_user_report_source() -> None:
    value = _payload()["outcomes"][0]
    value["source"] = "system"
    with pytest.raises(ValidationError, match="subjective goals require"):
        OutcomeDefinition.model_validate(value)


def test_candidate_surrogate_requires_evidence() -> None:
    with pytest.raises(ValidationError, match="candidate surrogate requires"):
        AnalysisEndpoint(
            outcome_id="signal.hrv_rmssd",
            purpose=EndpointPurpose.EXPLORATORY,
            surrogate_status=SurrogateStatus.CANDIDATE_NOT_VALIDATED,
        )


def test_nonsurrogate_rejects_surrogate_evidence() -> None:
    with pytest.raises(ValidationError, match="candidate surrogate requires"):
        AnalysisEndpoint(
            outcome_id="signal.hrv_rmssd",
            purpose=EndpointPurpose.EXPLORATORY,
            surrogate_status=SurrogateStatus.NOT_SURROGATE,
            surrogate_evidence_refs=("urn:fluctara:test:unexpected",),
        )


def test_descriptive_missingness_rejects_sensitivity_tests() -> None:
    with pytest.raises(ValidationError, match="descriptive missingness"):
        MissingDataPlan(
            strategy=MissingDataStrategy.DESCRIPTIVE_ONLY,
            assumptions=("Missing remains missing",),
            sensitivity_analyses=("Unexpected model",),
        )


def test_inferential_missingness_requires_assumptions_and_sensitivity() -> None:
    with pytest.raises(ValidationError, match="requires assumptions"):
        MissingDataPlan(strategy=MissingDataStrategy.MULTIPLE_IMPUTATION)


def test_inferential_missingness_accepts_prespecified_sensitivity() -> None:
    plan = MissingDataPlan(
        strategy=MissingDataStrategy.MULTIPLE_IMPUTATION,
        assumptions=("Missing at random conditional on observed context",),
        sensitivity_analyses=("Pattern-mixture departure",),
    )
    assert plan.strategy.value == "multiple_imputation"


def test_inferential_multiplicity_requires_familywise_alpha() -> None:
    with pytest.raises(ValidationError, match="requires familywise alpha"):
        MultiplicityPlan(family_id="family.primary", method=MultiplicityMethod.HOLM)


def test_descriptive_multiplicity_rejects_familywise_alpha() -> None:
    with pytest.raises(ValidationError, match="requires familywise alpha"):
        MultiplicityPlan(
            family_id="family.primary",
            method=MultiplicityMethod.DESCRIPTIVE_ONLY,
            familywise_alpha=0.05,
        )


def test_analysis_rejects_duplicate_endpoint_ids() -> None:
    value = _payload()["analyses"][0]
    value["endpoints"].append(deepcopy(value["endpoints"][0]))
    with pytest.raises(ValidationError, match="endpoint ids must be unique"):
        AnalysisContract.model_validate(value)


def test_analysis_requires_primary_endpoint() -> None:
    value = _payload()["analyses"][0]
    value["endpoints"][0]["purpose"] = "secondary"
    with pytest.raises(ValidationError, match="requires at least one primary"):
        AnalysisContract.model_validate(value)


def test_multiple_primary_endpoints_require_multiplicity_strategy() -> None:
    value = _payload()["analyses"][0]
    value["endpoints"][1]["purpose"] = "primary"
    value["endpoints"][1]["surrogate_status"] = "not_surrogate"
    value["endpoints"][1]["surrogate_evidence_refs"] = []
    with pytest.raises(ValidationError, match="require a multiplicity strategy"):
        AnalysisContract.model_validate(value)


def test_candidate_surrogate_caps_analysis_at_association() -> None:
    value = _payload()["analyses"][0]
    value["claim_ceiling"] = "nonclinical_self_report"
    with pytest.raises(ValidationError, match="cannot support an outcome-benefit claim"):
        AnalysisContract.model_validate(value)


def test_registry_rejects_duplicate_outcome_ids() -> None:
    value = _payload()
    value["outcomes"].append(deepcopy(value["outcomes"][0]))
    with pytest.raises(ValidationError, match="outcome ids must be unique"):
        OutcomeRegistryCreate.model_validate(value)


def test_registry_rejects_duplicate_analysis_ids() -> None:
    value = _payload()
    value["analyses"].append(deepcopy(value["analyses"][0]))
    with pytest.raises(ValidationError, match="analysis ids must be unique"):
        OutcomeRegistryCreate.model_validate(value)


def test_registry_rejects_unknown_endpoint_reference() -> None:
    value = _payload()
    value["analyses"][0]["endpoints"][0]["outcome_id"] = "measure.unknown"
    with pytest.raises(ValidationError, match="references unknown outcome"):
        OutcomeRegistryCreate.model_validate(value)


def test_registry_rejects_endpoint_purpose_role_mismatch() -> None:
    value = _payload()
    value["analyses"][0]["endpoints"][2]["purpose"] = "adherence"
    with pytest.raises(ValidationError, match="requires role adherence"):
        OutcomeRegistryCreate.model_validate(value)


def test_registry_rejects_nonmeasurement_primary_endpoint() -> None:
    value = _payload()
    value["analyses"][0]["endpoints"][0]["outcome_id"] = "goal.relaxation"
    with pytest.raises(ValidationError, match="primary endpoint must be"):
        OutcomeRegistryCreate.model_validate(value)


def test_registry_rejects_analysis_claim_above_endpoint_ceiling() -> None:
    value = _payload()
    value["analyses"][0]["endpoints"][1]["surrogate_status"] = "not_surrogate"
    value["analyses"][0]["endpoints"][1]["surrogate_evidence_refs"] = []
    value["outcomes"][2]["claim_ceiling"] = "measurement_description"
    with pytest.raises(ValidationError, match="exceeds an endpoint claim ceiling"):
        OutcomeRegistryCreate.model_validate(value)


def test_revision_rejects_naive_timestamp() -> None:
    revision = _revision().model_dump(mode="python", by_alias=True)
    revision["created_at"] = NOW.replace(tzinfo=None)
    with pytest.raises(ValidationError, match="must include a UTC offset"):
        OutcomeRegistryRevision.model_validate(revision)


def test_revision_one_rejects_predecessor_digest() -> None:
    revision = _revision().model_dump(mode="python", by_alias=True)
    revision["previous_revision_sha256"] = "1" * 64
    with pytest.raises(ValidationError, match="only revision one"):
        OutcomeRegistryRevision.model_validate(revision)


def test_successor_revision_requires_predecessor_digest() -> None:
    revision = _revision().model_dump(mode="python", by_alias=True)
    revision["revision"] = 2
    with pytest.raises(ValidationError, match="only revision one"):
        OutcomeRegistryRevision.model_validate(revision)


def test_revision_rejects_digest_mismatch() -> None:
    revision = _revision().model_dump(mode="python", by_alias=True)
    revision["registry_sha256"] = "f" * 64
    with pytest.raises(ValidationError, match="digest does not match"):
        OutcomeRegistryRevision.model_validate(revision)
