# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Outcome and Endpoint Registry Contract
"""Versioned outcome definitions and prespecified analysis contracts.

The vocabulary follows the FDA-NIH BEST distinction between measurements,
clinical outcomes and surrogate endpoints. Analysis fields follow ICH E9(R1),
FDA digital-health and multiple-endpoint guidance. Responsiveness and meaningful
change remain separate, consistent with COSMIN measurement-property guidance.
This contract authorises no clinical or therapeutic claim.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

OUTCOME_REGISTRY_SCHEMA_V1 = "fluctara.outcome-registry.v1"

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[a-z0-9][a-z0-9._:-]*$"),
]
Label = Annotated[
    str,
    Field(min_length=1, max_length=256, pattern=r"^[^\x00-\x1f\x7f-\x9f]+$"),
]
EvidenceRef = Annotated[
    str,
    Field(
        min_length=5,
        max_length=512,
        pattern=r"^(?:doi:|sha256:|urn:|url:https://|registry:)[^\x00-\x20\x7f-\x9f]+$",
    ),
]
UnitCode = Annotated[
    str,
    Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9%{}\[\]./_*-]+$"),
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class StrictModel(BaseModel):
    """Closed immutable registry value."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class OutcomeRole(StrEnum):
    """Scientific responsibility of one recorded concept."""

    SUBJECTIVE_GOAL = "subjective_goal"
    PROXIMAL_SIGNAL = "proximal_signal"
    DIGITAL_MEASURE = "digital_measure"
    VALIDATED_OUTCOME = "validated_outcome"
    HARM = "harm"
    ADHERENCE = "adherence"
    CONTEXT = "context"
    OPERATIONAL = "operational"


class OutcomeDirection(StrEnum):
    """Interpretive direction without claiming causality."""

    HIGHER_BETTER = "higher_better"
    LOWER_BETTER = "lower_better"
    HIGHER_WORSE = "higher_worse"
    LOWER_WORSE = "lower_worse"
    CONTEXT_DEPENDENT = "context_dependent"
    NOT_APPLICABLE = "not_applicable"


class MeasurementSource(StrEnum):
    """Origin of one observed or reported value."""

    USER_REPORT = "user_report"
    SENSOR = "sensor"
    DERIVED = "derived"
    OBSERVER = "observer"
    SYSTEM = "system"


class ClaimCeiling(StrEnum):
    """Maximum inference admitted by this non-clinical registry."""

    OPERATIONAL_DESCRIPTION = "operational_description"
    MEASUREMENT_DESCRIPTION = "measurement_description"
    ASSOCIATION_HYPOTHESIS = "association_hypothesis"
    NONCLINICAL_SELF_REPORT = "nonclinical_self_report"


_CLAIM_RANK = {
    ClaimCeiling.OPERATIONAL_DESCRIPTION: 0,
    ClaimCeiling.MEASUREMENT_DESCRIPTION: 1,
    ClaimCeiling.ASSOCIATION_HYPOTHESIS: 2,
    ClaimCeiling.NONCLINICAL_SELF_REPORT: 3,
}


class AggregationMethod(StrEnum):
    """Prespecified reduction over one observation window."""

    SINGLE_OBSERVATION = "single_observation"
    MEAN = "mean"
    MEDIAN = "median"
    MINIMUM = "minimum"
    MAXIMUM = "maximum"
    SUM = "sum"
    PROPORTION = "proportion"
    COUNT = "count"
    AREA_UNDER_CURVE = "area_under_curve"


class MissingDataStrategy(StrEnum):
    """Declared handling of unavailable endpoint observations."""

    NOT_APPLICABLE = "not_applicable"
    DESCRIPTIVE_ONLY = "descriptive_only"
    COMPLETE_CASE = "complete_case"
    MULTIPLE_IMPUTATION = "multiple_imputation"
    MIXED_MODEL = "mixed_model"
    INVERSE_PROBABILITY_WEIGHTING = "inverse_probability_weighting"
    WORST_CASE = "worst_case"


class MultiplicityMethod(StrEnum):
    """Prespecified handling of multiple confirmatory comparisons."""

    NOT_APPLICABLE = "not_applicable"
    DESCRIPTIVE_ONLY = "descriptive_only"
    FIXED_SEQUENCE = "fixed_sequence"
    HOLM = "holm"
    BONFERRONI = "bonferroni"
    GATEKEEPING = "gatekeeping"


class ResponsivenessState(StrEnum):
    """Evidence state for detecting change in the intended construct."""

    NOT_EVALUATED = "not_evaluated"
    HYPOTHESES_SUPPORTED = "hypotheses_supported"
    INCONCLUSIVE = "inconclusive"
    HYPOTHESES_NOT_SUPPORTED = "hypotheses_not_supported"


class MeaningfulChangeBasis(StrEnum):
    """Provenance class for interpreting change magnitude."""

    NOT_ESTABLISHED = "not_established"
    ANCHOR_SUPPORTED = "anchor_supported"
    INSTRUMENT_MANUAL = "instrument_manual"


class EndpointPurpose(StrEnum):
    """Prespecified use of an outcome in one analysis."""

    PRIMARY = "primary"
    SECONDARY = "secondary"
    SAFETY = "safety"
    ADHERENCE = "adherence"
    CONTEXT = "context"
    OPERATIONAL = "operational"
    EXPLORATORY = "exploratory"


class SurrogateStatus(StrEnum):
    """Whether an endpoint substitutes for a benefit of interest."""

    NOT_SURROGATE = "not_surrogate"
    CANDIDATE_NOT_VALIDATED = "candidate_not_validated"


class ObservationWindow(StrictModel):
    """Relative interval and aggregation for one outcome observation."""

    start_offset_s: float = Field(ge=-31_536_000, le=31_536_000)
    end_offset_s: float = Field(ge=-31_536_000, le=31_536_000)
    aggregation: AggregationMethod

    @model_validator(mode="after")
    def validate_interval(self) -> ObservationWindow:
        """Reject empty or reversed observation windows."""
        if self.end_offset_s <= self.start_offset_s:
            raise ValueError("observation window end must follow its start")
        return self


class ResponsivenessEvidence(StrictModel):
    """Context-bound evidence about validity of change scores."""

    state: ResponsivenessState
    context: Label | None = None
    hypothesis_refs: tuple[EvidenceRef, ...] = Field(default_factory=tuple, max_length=16)

    @model_validator(mode="after")
    def validate_evidence(self) -> ResponsivenessEvidence:
        """Require evidence and context for any evaluated state."""
        evaluated = self.state is not ResponsivenessState.NOT_EVALUATED
        if evaluated != bool(self.context and self.hypothesis_refs):
            raise ValueError("evaluated responsiveness requires context and evidence references")
        return self


class MeaningfulChange(StrictModel):
    """Interpretation threshold kept distinct from responsiveness."""

    basis: MeaningfulChangeBasis
    threshold: float | None = None
    unit: UnitCode | None = None
    population_context: Label | None = None
    evidence_refs: tuple[EvidenceRef, ...] = Field(default_factory=tuple, max_length=16)

    @model_validator(mode="after")
    def validate_threshold(self) -> MeaningfulChange:
        """Reject ungrounded or partially specified importance thresholds."""
        values_present = (
            self.threshold is not None
            and self.unit is not None
            and self.population_context is not None
            and bool(self.evidence_refs)
        )
        if self.basis is MeaningfulChangeBasis.NOT_ESTABLISHED:
            if (
                any(
                    value is not None
                    for value in (self.threshold, self.unit, self.population_context)
                )
                or self.evidence_refs
            ):
                raise ValueError("unestablished meaningful change cannot carry a threshold")
        elif not values_present:
            raise ValueError("meaningful change requires threshold, unit, context and evidence")
        return self


class OutcomeDefinition(StrictModel):
    """One versioned goal, measure, outcome, harm or supporting metric."""

    outcome_id: Identifier
    label: Label
    role: OutcomeRole
    concept: Label
    method: Label
    source: MeasurementSource
    unit: UnitCode
    direction: OutcomeDirection
    windows: tuple[ObservationWindow, ...] = Field(min_length=1, max_length=16)
    missingness_rule: Label
    multiplicity_family_id: Identifier | None = None
    responsiveness: ResponsivenessEvidence
    meaningful_change: MeaningfulChange
    provenance_refs: tuple[EvidenceRef, ...] = Field(min_length=1, max_length=32)
    validation_evidence_refs: tuple[EvidenceRef, ...] = Field(default_factory=tuple, max_length=32)
    claim_ceiling: ClaimCeiling

    @model_validator(mode="after")
    def validate_role_contract(self) -> OutcomeDefinition:
        """Bind validation and interpretation claims to compatible roles."""
        if self.role is OutcomeRole.VALIDATED_OUTCOME:
            if not self.validation_evidence_refs:
                raise ValueError("validated outcome requires validation evidence")
            if self.responsiveness.state is ResponsivenessState.NOT_EVALUATED:
                raise ValueError("validated outcome requires evaluated responsiveness")
        elif self.validation_evidence_refs:
            raise ValueError("validation evidence is reserved for validated outcomes")
        if self.role in {OutcomeRole.CONTEXT, OutcomeRole.OPERATIONAL} and (
            self.meaningful_change.basis is not MeaningfulChangeBasis.NOT_ESTABLISHED
        ):
            raise ValueError("context and operational metrics cannot assert meaningful change")
        if (
            self.role is OutcomeRole.SUBJECTIVE_GOAL
            and self.source is not MeasurementSource.USER_REPORT
        ):
            raise ValueError("subjective goals require a user-report source")
        if (
            self.claim_ceiling is ClaimCeiling.NONCLINICAL_SELF_REPORT
            and self.source is not MeasurementSource.USER_REPORT
        ):
            raise ValueError("non-report sources cannot claim a self-reported outcome")
        return self


class AnalysisEndpoint(StrictModel):
    """One outcome's declared analysis purpose and surrogate boundary."""

    outcome_id: Identifier
    purpose: EndpointPurpose
    surrogate_status: SurrogateStatus = SurrogateStatus.NOT_SURROGATE
    surrogate_evidence_refs: tuple[EvidenceRef, ...] = Field(default_factory=tuple, max_length=16)

    @model_validator(mode="after")
    def validate_surrogate(self) -> AnalysisEndpoint:
        """Require evidence for candidate surrogates and reject false validation."""
        candidate = self.surrogate_status is SurrogateStatus.CANDIDATE_NOT_VALIDATED
        if candidate != bool(self.surrogate_evidence_refs):
            raise ValueError("candidate surrogate requires bounded evidence references")
        return self


class EstimandContract(StrictModel):
    """Clinical-question-shaped analysis target without a clinical claim."""

    population: Label
    condition: Label
    variable: Label
    summary_measure: Label
    intercurrent_event_strategy: Label


class MissingDataPlan(StrictModel):
    """Missingness assumptions and sensitivity analyses."""

    strategy: MissingDataStrategy
    assumptions: tuple[Label, ...] = Field(default_factory=tuple, max_length=16)
    sensitivity_analyses: tuple[Label, ...] = Field(default_factory=tuple, max_length=16)

    @model_validator(mode="after")
    def validate_plan(self) -> MissingDataPlan:
        """Require assumptions and sensitivity checks for inferential handling."""
        descriptive = self.strategy in {
            MissingDataStrategy.NOT_APPLICABLE,
            MissingDataStrategy.DESCRIPTIVE_ONLY,
        }
        if descriptive and self.sensitivity_analyses:
            raise ValueError("descriptive missingness cannot declare inferential sensitivity tests")
        if not descriptive and (not self.assumptions or not self.sensitivity_analyses):
            raise ValueError(
                "inferential missingness requires assumptions and sensitivity analyses"
            )
        return self


class MultiplicityPlan(StrictModel):
    """Error-control or descriptive policy for one endpoint family."""

    family_id: Identifier
    method: MultiplicityMethod
    familywise_alpha: float | None = Field(default=None, gt=0.0, lt=1.0)

    @model_validator(mode="after")
    def validate_alpha(self) -> MultiplicityPlan:
        """Bind alpha only to an inferential error-control method."""
        inferential = self.method not in {
            MultiplicityMethod.NOT_APPLICABLE,
            MultiplicityMethod.DESCRIPTIVE_ONLY,
        }
        if inferential != (self.familywise_alpha is not None):
            raise ValueError("inferential multiplicity requires familywise alpha")
        return self


class AnalysisContract(StrictModel):
    """Prespecified endpoint, estimand, missingness and interpretation plan."""

    analysis_id: Identifier
    label: Label
    objective: Label
    endpoints: tuple[AnalysisEndpoint, ...] = Field(min_length=1, max_length=32)
    estimand: EstimandContract
    missing_data: MissingDataPlan
    multiplicity: MultiplicityPlan
    claim_ceiling: ClaimCeiling
    provenance_refs: tuple[EvidenceRef, ...] = Field(min_length=1, max_length=32)

    @model_validator(mode="after")
    def validate_analysis(self) -> AnalysisContract:
        """Require unique endpoints, a primary endpoint and explicit multiplicity."""
        ids = [item.outcome_id for item in self.endpoints]
        if len(ids) != len(set(ids)):
            raise ValueError("analysis endpoint ids must be unique")
        primary_count = sum(item.purpose is EndpointPurpose.PRIMARY for item in self.endpoints)
        if primary_count == 0:
            raise ValueError("analysis requires at least one primary endpoint")
        if primary_count > 1 and self.multiplicity.method is MultiplicityMethod.NOT_APPLICABLE:
            raise ValueError("multiple primary endpoints require a multiplicity strategy")
        if (
            any(
                item.surrogate_status is SurrogateStatus.CANDIDATE_NOT_VALIDATED
                for item in self.endpoints
            )
            and _CLAIM_RANK[self.claim_ceiling] > _CLAIM_RANK[ClaimCeiling.ASSOCIATION_HYPOTHESIS]
        ):
            raise ValueError("candidate surrogate cannot support an outcome-benefit claim")
        return self


class RegistryContent(StrictModel):
    """Complete registry snapshot content shared by create and revision requests."""

    context_of_use: Label
    outcomes: tuple[OutcomeDefinition, ...] = Field(min_length=1, max_length=256)
    analyses: tuple[AnalysisContract, ...] = Field(min_length=1, max_length=128)
    provenance_refs: tuple[EvidenceRef, ...] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def validate_cross_references(self) -> RegistryContent:
        """Resolve endpoint roles and constrain analysis claims to their inputs."""
        outcomes = {item.outcome_id: item for item in self.outcomes}
        if len(outcomes) != len(self.outcomes):
            raise ValueError("outcome ids must be unique")
        analysis_ids = [item.analysis_id for item in self.analyses]
        if len(analysis_ids) != len(set(analysis_ids)):
            raise ValueError("analysis ids must be unique")
        purpose_roles = {
            EndpointPurpose.SAFETY: OutcomeRole.HARM,
            EndpointPurpose.ADHERENCE: OutcomeRole.ADHERENCE,
            EndpointPurpose.CONTEXT: OutcomeRole.CONTEXT,
            EndpointPurpose.OPERATIONAL: OutcomeRole.OPERATIONAL,
        }
        for analysis in self.analyses:
            for endpoint in analysis.endpoints:
                outcome = outcomes.get(endpoint.outcome_id)
                if outcome is None:
                    raise ValueError(f"analysis references unknown outcome: {endpoint.outcome_id}")
                expected_role = purpose_roles.get(endpoint.purpose)
                if expected_role is not None and outcome.role is not expected_role:
                    raise ValueError(
                        "endpoint purpose "
                        f"{endpoint.purpose.value} requires role {expected_role.value}"
                    )
                if endpoint.purpose is EndpointPurpose.PRIMARY and outcome.role in {
                    OutcomeRole.SUBJECTIVE_GOAL,
                    OutcomeRole.ADHERENCE,
                    OutcomeRole.CONTEXT,
                    OutcomeRole.OPERATIONAL,
                }:
                    raise ValueError(
                        "primary endpoint must be an observed signal, measure, outcome or harm"
                    )
                if (
                    endpoint.purpose
                    in {
                        EndpointPurpose.PRIMARY,
                        EndpointPurpose.SECONDARY,
                        EndpointPurpose.EXPLORATORY,
                    }
                    and _CLAIM_RANK[analysis.claim_ceiling] > _CLAIM_RANK[outcome.claim_ceiling]
                ):
                    raise ValueError("analysis claim ceiling exceeds an endpoint claim ceiling")
        return self


class OutcomeRegistryCreate(RegistryContent):
    """Request for the first immutable registry revision."""

    registry_id: Identifier | None = None


class OutcomeRegistryRevisionCreate(RegistryContent):
    """Request for an exact successor registry revision."""

    expected_revision: int = Field(ge=1, le=2**31 - 1)


class OutcomeRegistryRevision(RegistryContent):
    """One immutable, predecessor-linked outcome registry snapshot."""

    schema_id: Literal["fluctara.outcome-registry.v1"] = Field(alias="schema")
    registry_id: Identifier
    revision: int = Field(ge=1, le=2**31 - 1)
    operator_id: Identifier
    created_at: datetime
    previous_revision_sha256: Digest | None = None
    registry_sha256: Digest

    @model_validator(mode="after")
    def validate_revision(self) -> OutcomeRegistryRevision:
        """Require timezone-aware time, predecessor shape and exact digest."""
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("registry revision time must include a UTC offset")
        if (self.revision == 1) != (self.previous_revision_sha256 is None):
            raise ValueError("only revision one may omit its predecessor digest")
        if self.registry_sha256 != outcome_registry_digest(self):
            raise ValueError("registry digest does not match canonical content")
        return self


def _digest_payload(revision: OutcomeRegistryRevision) -> dict[str, object]:
    return revision.model_dump(
        mode="json",
        by_alias=True,
        exclude={"registry_sha256"},
    )


def outcome_registry_digest(revision: OutcomeRegistryRevision) -> str:
    """Return the canonical SHA-256 digest of a registry revision."""
    encoded = json.dumps(
        _digest_payload(revision),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


def build_outcome_registry_revision(
    *,
    registry_id: str,
    revision: int,
    operator_id: str,
    created_at: datetime,
    previous_revision_sha256: str | None,
    content: RegistryContent,
) -> OutcomeRegistryRevision:
    """Build one validated revision and derive its canonical digest."""
    unchecked = OutcomeRegistryRevision.model_construct(
        schema_id=OUTCOME_REGISTRY_SCHEMA_V1,
        registry_id=registry_id,
        revision=revision,
        operator_id=operator_id,
        created_at=created_at,
        previous_revision_sha256=previous_revision_sha256,
        context_of_use=content.context_of_use,
        outcomes=content.outcomes,
        analyses=content.analyses,
        provenance_refs=content.provenance_refs,
        registry_sha256="0" * 64,
    )
    payload = unchecked.model_dump(mode="python", by_alias=True)
    payload["registry_sha256"] = outcome_registry_digest(unchecked)
    return OutcomeRegistryRevision.model_validate(payload)


def parse_outcome_registry(
    value: str | bytes | Mapping[str, object],
) -> OutcomeRegistryRevision:
    """Parse one strict registry revision from JSON or a mapping."""
    if isinstance(value, (str, bytes)):
        return OutcomeRegistryRevision.model_validate_json(value)
    return OutcomeRegistryRevision.model_validate(value)


def canonical_outcome_registry_json(revision: OutcomeRegistryRevision) -> str:
    """Serialise one revision as stable UTF-8 JSON text."""
    return json.dumps(
        revision.model_dump(mode="json", by_alias=True),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
