# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Measure Qualification Contracts
"""Independent verification and validation evidence for exact measures.

The three-stage vocabulary follows the V3 framework described by Goldsack et
al. (2020, DOI 10.1038/s41746-020-0260-4). A stage record describes evidence
responsibility; it is never a composite product-validation or clinical claim.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fluctara.contracts.qualification import QualificationTarget

MEASURE_QUALIFICATION_SCHEMA_V1 = "fluctara.measure-qualification.v1"

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[a-z0-9][a-z0-9._:/+-]*$"),
]
Label = Annotated[
    str,
    Field(min_length=1, max_length=512, pattern=r"^[^\x00-\x1f\x7f-\x9f]+$"),
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
EvidenceRef = Annotated[
    str,
    Field(
        min_length=5,
        max_length=2048,
        pattern=r"^(?:doi:|sha256:|urn:|url:https://|registry:)[^\x00-\x20\x7f-\x9f]+$",
    ),
]


class FrozenModel(BaseModel):
    """Closed immutable measure-qualification value."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class QualificationStage(StrEnum):
    """Independent responsibility in the V3 evidence sequence."""

    VERIFICATION = "verification"
    ANALYTICAL_VALIDATION = "analytical_validation"
    CLINICAL_VALIDATION = "clinical_validation"


class AssessmentState(StrEnum):
    """State of one stage, deliberately not a composite validation state."""

    NOT_EVALUATED = "not_evaluated"
    PLANNED = "planned"
    IN_PROGRESS = "in_progress"
    PASSED = "passed"
    LIMITED = "limited"
    FAILED = "failed"
    INCONCLUSIVE = "inconclusive"
    SUSPENDED = "suspended"
    EXPIRED = "expired"
    WITHDRAWN = "withdrawn"


class QualificationEvidenceResult(StrEnum):
    """Direction retained for one stage-specific evidence artifact."""

    POSITIVE = "positive"
    NEGATIVE = "negative"
    INCONCLUSIVE = "inconclusive"


class MetricKind(StrEnum):
    """Objective properties required by stage-specific evidence templates."""

    ACCURACY = "accuracy"
    PRECISION = "precision"
    AGREEMENT = "agreement"
    RELIABILITY = "reliability"
    BIAS = "bias"
    MISSINGNESS = "missingness"
    CHANGE_DETECTION = "change_detection"
    CONSTRUCT_VALIDITY = "construct_validity"
    RESPONSIVENESS = "responsiveness"


class DatasetCustodyClass(StrEnum):
    """Where externally governed data remain; raw data are not embedded."""

    OWNER_CONTROLLED = "owner_controlled"
    PARTNER_CONTROLLED = "partner_controlled"
    PUBLIC_REPOSITORY = "public_repository"


class ReviewRole(StrEnum):
    """Independent review responsibility for a stage decision."""

    ENGINEERING = "engineering"
    ANALYTICAL = "analytical"
    CLINICAL = "clinical"
    STATISTICAL = "statistical"


class ReviewDecision(StrEnum):
    """Direction of an eligible independent review."""

    SUPPORT = "support"
    OPPOSE = "oppose"
    INCONCLUSIVE = "inconclusive"


def _aware(value: datetime, field_name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must include a UTC offset")
    return value.astimezone(UTC)


class MetricCriterion(FrozenModel):
    """One observed metric and its prespecified acceptance interval."""

    kind: MetricKind
    estimate: float
    unit: Label
    confidence_lower: float | None = None
    confidence_upper: float | None = None
    acceptance_minimum: float | None = None
    acceptance_maximum: float | None = None
    method: Label

    @model_validator(mode="after")
    def validate_interval(self) -> MetricCriterion:
        """Require coherent uncertainty and at least one acceptance bound."""
        if self.acceptance_minimum is None and self.acceptance_maximum is None:
            raise ValueError("metric criterion requires an acceptance bound")
        if (
            self.acceptance_minimum is not None
            and self.acceptance_maximum is not None
            and self.acceptance_minimum > self.acceptance_maximum
        ):
            raise ValueError("metric acceptance minimum exceeds maximum")
        if (self.confidence_lower is None) != (self.confidence_upper is None):
            raise ValueError("metric confidence interval requires both bounds")
        if (
            self.confidence_lower is not None
            and self.confidence_upper is not None
            and (
                self.confidence_lower > self.confidence_upper
                or not self.confidence_lower <= self.estimate <= self.confidence_upper
            )
        ):
            raise ValueError("metric estimate must lie inside its confidence interval")
        return self

    def meets_acceptance(self) -> bool:
        """Return whether the estimate satisfies every prespecified bound."""
        return not (
            self.acceptance_minimum is not None
            and self.estimate < self.acceptance_minimum
            or self.acceptance_maximum is not None
            and self.estimate > self.acceptance_maximum
        )


class ExternalDatasetCustody(FrozenModel):
    """Digest-addressed external dataset custody without participant payload."""

    dataset_id: Identifier
    dataset_sha256: Digest
    manifest_sha256: Digest
    custody_class: DatasetCustodyClass
    storage_ref: EvidenceRef
    access_conditions: Label
    retention_policy: Label
    deletion_or_withdrawal_policy: Label


class QualificationEvidence(FrozenModel):
    """One immutable stage-specific evaluation artifact and objective result."""

    evidence_id: Identifier
    stage: QualificationStage
    result: QualificationEvidenceResult
    artifact_sha256: Digest
    protocol_sha256: Digest
    analysis_code_sha256: Digest
    environment_sha256: Digest
    observed_at: datetime
    expires_at: datetime | None = None
    reference_standard: Label
    population_context: Label
    dataset: ExternalDatasetCustody
    metrics: tuple[MetricCriterion, ...] = Field(default_factory=tuple, max_length=32)
    limitations: tuple[Label, ...] = Field(default_factory=tuple, max_length=64)
    resolves_evidence_ids: tuple[Identifier, ...] = Field(default_factory=tuple, max_length=64)
    study_registration_ref: EvidenceRef | None = None
    ethics_or_regulatory_ref: EvidenceRef | None = None

    @field_validator("observed_at")
    @classmethod
    def aware_observed_at(cls, value: datetime) -> datetime:
        """Require an aware UTC evidence timestamp."""
        return _aware(value, "observed_at")

    @field_validator("expires_at")
    @classmethod
    def aware_expires_at(cls, value: datetime | None) -> datetime | None:
        """Require an aware UTC expiry timestamp."""
        return _aware(value, "expires_at") if value is not None else None

    @model_validator(mode="after")
    def validate_evidence(self) -> QualificationEvidence:
        """Reject ambiguous results, duplicate metrics and false clinical custody."""
        if self.expires_at is not None and self.expires_at <= self.observed_at:
            raise ValueError("evidence expiry must follow observation time")
        metric_kinds = [item.kind for item in self.metrics]
        if len(metric_kinds) != len(set(metric_kinds)):
            raise ValueError("evidence metric kinds must be unique")
        if tuple(sorted(set(self.resolves_evidence_ids))) != self.resolves_evidence_ids:
            raise ValueError("resolved evidence ids must be unique and ascending")
        if self.evidence_id in self.resolves_evidence_ids:
            raise ValueError("evidence cannot resolve itself")
        if self.resolves_evidence_ids and self.result is not QualificationEvidenceResult.POSITIVE:
            raise ValueError("only positive evidence may resolve prior evidence")
        if self.result is not QualificationEvidenceResult.POSITIVE and not self.limitations:
            raise ValueError("negative or inconclusive evidence requires limitations")
        clinical_refs = self.study_registration_ref and self.ethics_or_regulatory_ref
        if self.stage is QualificationStage.CLINICAL_VALIDATION:
            if not clinical_refs:
                raise ValueError("clinical evidence requires study and ethics references")
        elif self.study_registration_ref or self.ethics_or_regulatory_ref:
            raise ValueError("study and ethics references are reserved for clinical evidence")
        return self


class EligibleReview(FrozenModel):
    """One reviewer decision with digest-addressed eligibility evidence."""

    review_id: Identifier
    stage: QualificationStage
    reviewer_id: Identifier
    role: ReviewRole
    decision: ReviewDecision
    eligibility_evidence_sha256: Digest
    review_artifact_sha256: Digest
    reviewed_at: datetime
    limitations: tuple[Label, ...] = Field(default_factory=tuple, max_length=32)

    @field_validator("reviewed_at")
    @classmethod
    def aware_reviewed_at(cls, value: datetime) -> datetime:
        """Require an aware UTC review timestamp."""
        return _aware(value, "reviewed_at")


class StageAssessment(FrozenModel):
    """Independent state and cited evidence for exactly one V3 stage."""

    stage: QualificationStage
    state: AssessmentState = AssessmentState.NOT_EVALUATED
    evidence_ids: tuple[Identifier, ...] = Field(default_factory=tuple, max_length=512)
    review_ids: tuple[Identifier, ...] = Field(default_factory=tuple, max_length=128)
    expires_at: datetime | None = None
    limitations: tuple[Label, ...] = Field(default_factory=tuple, max_length=64)

    @field_validator("expires_at")
    @classmethod
    def aware_expires_at(cls, value: datetime | None) -> datetime | None:
        """Require an aware UTC stage expiry."""
        return _aware(value, "expires_at") if value is not None else None

    @model_validator(mode="after")
    def validate_state(self) -> StageAssessment:
        """Bind evidence, expiry and limitation shape to the stage state."""
        evaluated = self.state not in {
            AssessmentState.NOT_EVALUATED,
            AssessmentState.PLANNED,
            AssessmentState.IN_PROGRESS,
        }
        if evaluated and not self.evidence_ids and self.state is not AssessmentState.WITHDRAWN:
            raise ValueError("evaluated stage state requires retained evidence")
        if self.state in {AssessmentState.PASSED, AssessmentState.LIMITED}:
            if self.expires_at is None:
                raise ValueError("active stage state requires an expiry")
        elif self.expires_at is not None and self.state is not AssessmentState.EXPIRED:
            raise ValueError("only active or expired stage states retain expiry")
        if self.state is AssessmentState.LIMITED and not self.limitations:
            raise ValueError("limited stage state requires limitations")
        if self.state is AssessmentState.PASSED and self.limitations:
            raise ValueError("passed stage state cannot carry limitations")
        return self


class MeasureQualificationCreate(FrozenModel):
    """Create a pipeline bound to one immutable base qualification claim."""

    measure_qualification_id: Identifier | None = None
    qualification_id: Identifier
    base_claim_version: int = Field(ge=1, le=2**31 - 1)
    base_claim_sha256: Digest
    context_of_use: Label
    population_context: Label


class MeasureQualificationEvidenceAppend(FrozenModel):
    """Append evidence and reviews without overwriting earlier custody."""

    expected_revision: int = Field(ge=1, le=2**31 - 1)
    evidence: tuple[QualificationEvidence, ...] = Field(default_factory=tuple, max_length=128)
    reviews: tuple[EligibleReview, ...] = Field(default_factory=tuple, max_length=64)

    @model_validator(mode="after")
    def require_content(self) -> MeasureQualificationEvidenceAppend:
        """Require new content with unique identifiers."""
        if not self.evidence and not self.reviews:
            raise ValueError("evidence append requires evidence or reviews")
        evidence_ids = [item.evidence_id for item in self.evidence]
        review_ids = [item.review_id for item in self.reviews]
        if len(evidence_ids) != len(set(evidence_ids)):
            raise ValueError("appended evidence ids must be unique")
        if len(review_ids) != len(set(review_ids)):
            raise ValueError("appended review ids must be unique")
        return self


class StageTransitionRequest(FrozenModel):
    """Request one stage-only transition; no aggregate status exists."""

    expected_revision: int = Field(ge=1, le=2**31 - 1)
    stage: QualificationStage
    target_state: AssessmentState
    evidence_ids: tuple[Identifier, ...] = Field(default_factory=tuple, max_length=512)
    review_ids: tuple[Identifier, ...] = Field(default_factory=tuple, max_length=128)
    expires_at: datetime | None = None
    limitations: tuple[Label, ...] = Field(default_factory=tuple, max_length=64)

    @field_validator("expires_at")
    @classmethod
    def aware_expires_at(cls, value: datetime | None) -> datetime | None:
        """Require an aware UTC requested expiry."""
        return _aware(value, "expires_at") if value is not None else None

    @model_validator(mode="after")
    def unique_references(self) -> StageTransitionRequest:
        """Require deterministic unique evidence and review references."""
        if tuple(sorted(set(self.evidence_ids))) != self.evidence_ids:
            raise ValueError("transition evidence ids must be unique and ascending")
        if tuple(sorted(set(self.review_ids))) != self.review_ids:
            raise ValueError("transition review ids must be unique and ascending")
        return self


class MeasureQualificationRevision(FrozenModel):
    """One complete immutable pipeline snapshot without a composite status."""

    schema_id: Literal["fluctara.measure-qualification.v1"] = Field(alias="schema")
    measure_qualification_id: Identifier
    revision: int = Field(ge=1, le=2**31 - 1)
    qualification_id: Identifier
    base_claim_version: int = Field(ge=1, le=2**31 - 1)
    base_claim_sha256: Digest
    target: QualificationTarget
    context_of_use: Label
    population_context: Label
    stages: tuple[StageAssessment, ...] = Field(min_length=3, max_length=3)
    evidence: tuple[QualificationEvidence, ...] = Field(default_factory=tuple, max_length=1024)
    reviews: tuple[EligibleReview, ...] = Field(default_factory=tuple, max_length=512)
    operator_id: Identifier
    created_at: datetime
    previous_revision_sha256: Digest | None = None
    revision_sha256: Digest

    @model_validator(mode="after")
    def validate_revision(self) -> MeasureQualificationRevision:
        """Verify exact stage inventory, references, ancestry and canonical digest."""
        if self.created_at.tzinfo is None or self.created_at.utcoffset() is None:
            raise ValueError("measure qualification time must include a UTC offset")
        if (self.revision == 1) != (self.previous_revision_sha256 is None):
            raise ValueError("only revision one may omit its predecessor digest")
        stage_ids = [item.stage for item in self.stages]
        if stage_ids != list(QualificationStage):
            raise ValueError("stage inventory must follow the complete V3 order")
        evidence = {item.evidence_id: item for item in self.evidence}
        reviews = {item.review_id: item for item in self.reviews}
        if len(evidence) != len(self.evidence):
            raise ValueError("evidence ids must be unique across the pipeline")
        if len(reviews) != len(self.reviews):
            raise ValueError("review ids must be unique across the pipeline")
        for stage in self.stages:
            if any(
                evidence_id not in evidence or evidence[evidence_id].stage is not stage.stage
                for evidence_id in stage.evidence_ids
            ):
                raise ValueError("stage evidence reference is absent or belongs to another stage")
            if any(
                review_id not in reviews or reviews[review_id].stage is not stage.stage
                for review_id in stage.review_ids
            ):
                raise ValueError("stage review reference is absent or belongs to another stage")
        if self.revision_sha256 != measure_qualification_digest(self):
            raise ValueError("measure qualification digest does not match canonical content")
        return self


class StageEvidenceTemplate(FrozenModel):
    """Machine-readable minimum evidence responsibility for one stage."""

    stage: QualificationStage
    required_metrics: tuple[MetricKind, ...]
    requires_external_dataset_custody: bool = True
    required_supporting_review_roles: tuple[ReviewRole, ...]
    boundary: Label


_REQUIRED_METRICS = {
    QualificationStage.VERIFICATION: (MetricKind.ACCURACY, MetricKind.PRECISION),
    QualificationStage.ANALYTICAL_VALIDATION: (
        MetricKind.AGREEMENT,
        MetricKind.RELIABILITY,
        MetricKind.BIAS,
        MetricKind.MISSINGNESS,
        MetricKind.CHANGE_DETECTION,
    ),
    QualificationStage.CLINICAL_VALIDATION: (
        MetricKind.CONSTRUCT_VALIDITY,
        MetricKind.RESPONSIVENESS,
    ),
}


def stage_evidence_templates() -> tuple[StageEvidenceTemplate, ...]:
    """Return the complete stable V3 evidence-template roster."""
    roles = {
        QualificationStage.VERIFICATION: (ReviewRole.ENGINEERING,),
        QualificationStage.ANALYTICAL_VALIDATION: (ReviewRole.ANALYTICAL,),
        QualificationStage.CLINICAL_VALIDATION: (
            ReviewRole.CLINICAL,
            ReviewRole.STATISTICAL,
        ),
    }
    boundaries = {
        QualificationStage.VERIFICATION: (
            "Sample-level capture and transfer against specifications; no measure validity claim"
        ),
        QualificationStage.ANALYTICAL_VALIDATION: (
            "Algorithm-derived measure against a reference; no clinical relevance claim"
        ),
        QualificationStage.CLINICAL_VALIDATION: (
            "Context-bound clinical relevance requiring separate eligible review and authority"
        ),
    }
    return tuple(
        StageEvidenceTemplate(
            stage=stage,
            required_metrics=_REQUIRED_METRICS[stage],
            required_supporting_review_roles=roles[stage],
            boundary=boundaries[stage],
        )
        for stage in QualificationStage
    )


def required_metric_kinds(stage: QualificationStage) -> frozenset[MetricKind]:
    """Return objective metrics required for a positive stage decision."""
    return frozenset(_REQUIRED_METRICS[stage])


def _digest_payload(revision: MeasureQualificationRevision) -> dict[str, object]:
    return revision.model_dump(mode="json", by_alias=True, exclude={"revision_sha256"})


def measure_qualification_digest(revision: MeasureQualificationRevision) -> str:
    """Return the canonical SHA-256 digest for one complete revision."""
    encoded = json.dumps(
        _digest_payload(revision),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


def build_measure_qualification_revision(
    *,
    measure_qualification_id: str,
    revision: int,
    qualification_id: str,
    base_claim_version: int,
    base_claim_sha256: str,
    target: QualificationTarget,
    context_of_use: str,
    population_context: str,
    stages: tuple[StageAssessment, ...],
    evidence: tuple[QualificationEvidence, ...],
    reviews: tuple[EligibleReview, ...],
    operator_id: str,
    created_at: datetime,
    previous_revision_sha256: str | None,
) -> MeasureQualificationRevision:
    """Build and validate one canonical immutable pipeline revision."""
    unchecked = MeasureQualificationRevision.model_construct(
        schema_id=MEASURE_QUALIFICATION_SCHEMA_V1,
        measure_qualification_id=measure_qualification_id,
        revision=revision,
        qualification_id=qualification_id,
        base_claim_version=base_claim_version,
        base_claim_sha256=base_claim_sha256,
        target=target,
        context_of_use=context_of_use,
        population_context=population_context,
        stages=stages,
        evidence=evidence,
        reviews=reviews,
        operator_id=operator_id,
        created_at=created_at,
        previous_revision_sha256=previous_revision_sha256,
        revision_sha256="0" * 64,
    )
    payload = unchecked.model_dump(mode="python", by_alias=True)
    payload["revision_sha256"] = measure_qualification_digest(unchecked)
    return MeasureQualificationRevision.model_validate(payload)


def parse_measure_qualification(
    value: str | bytes | Mapping[str, object],
) -> MeasureQualificationRevision:
    """Parse a strict canonical pipeline revision from JSON or a mapping."""
    if isinstance(value, (str, bytes)):
        return MeasureQualificationRevision.model_validate_json(value)
    return MeasureQualificationRevision.model_validate(value)


def canonical_measure_qualification_json(revision: MeasureQualificationRevision) -> str:
    """Serialize one verified revision as deterministic UTF-8 JSON."""
    return json.dumps(
        revision.model_dump(mode="json", by_alias=True),
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )
