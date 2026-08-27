# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Findings Contracts
"""Closed contracts for descriptive negative and adverse evidence findings."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

EVIDENCE_FINDING_SCHEMA_V1 = "fluctara.evidence-finding.v1"
Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[^\x00-\x1f\x7f-\x9f]+$"),
]
Digest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
Mac = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
SubjectRef = Annotated[str, Field(pattern=r"^subject:[0-9a-f]{32}$")]
Label = Identifier
PSEUDONYMISED_SUBJECT_REF = "subject:" + "0" * 32


class StrictModel(BaseModel):
    """Base class for closed version-one wire records."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class EvidenceFindingKind(StrEnum):
    """Descriptive classification of one evidence finding."""

    NULL_RESULT = "null_result"
    WORSENING_OBSERVATION = "worsening_observation"
    INTOLERANCE_REPORT = "intolerance_report"
    NON_ADHERENCE = "non_adherence"
    DEVICE_ARTIFACT = "device_artifact"
    SUBGROUP_DIFFERENCE = "subgroup_difference"
    PROTOCOL_DEVIATION = "protocol_deviation"
    CONTRADICTORY_REPLICATION = "contradictory_replication"
    WITHDRAWAL = "withdrawal"
    SAFETY_SIGNAL = "safety_signal"


class EvidenceBasis(StrEnum):
    """Authority class that produced a finding without upgrading its meaning."""

    PARTICIPANT_REPORT = "participant_report"
    DEVICE_OBSERVATION = "device_observation"
    PROTOCOL_AUDIT = "protocol_audit"
    PRESPECIFIED_ANALYSIS = "prespecified_analysis"
    REPLICATION_RESULT = "replication_result"
    OPERATOR_REVIEW = "operator_review"


class ConcernLevel(StrEnum):
    """Bounded review priority that is not a diagnosis or triage decision."""

    INFORMATIONAL = "informational"
    REVIEW = "review"
    URGENT_REVIEW = "urgent_review"


class FindingLifecycle(StrEnum):
    """Current additive lifecycle of an immutable finding revision."""

    ACTIVE = "active"
    CORRECTED = "corrected"
    WITHDRAWN = "withdrawn"
    PSEUDONYMISED_BY_RIGHTS_REQUEST = "pseudonymised_by_rights_request"


class ObservationDirection(StrEnum):
    """Prespecified directional interpretation of the structured observation."""

    NULL = "null"
    IMPROVED = "improved"
    WORSENED = "worsened"
    DIFFERENT = "different"
    NOT_ASSESSED = "not_assessed"


class MissingnessState(StrEnum):
    """Observed missingness state retained beside the result."""

    COMPLETE = "complete"
    PARTIAL = "partial"
    MISSING = "missing"
    NOT_APPLICABLE = "not_applicable"


class AdherenceState(StrEnum):
    """Observed adherence state retained beside the result."""

    ADHERENT = "adherent"
    PARTIAL = "partial"
    NON_ADHERENT = "non_adherent"
    UNKNOWN = "unknown"
    NOT_APPLICABLE = "not_applicable"


class SourceType(StrEnum):
    """Immutable source authority referenced by one finding."""

    EVIDENCE_GRAPH_OBJECT = "evidence_graph_object"
    SELF_TRACKING_EVENT = "self_tracking_event"
    OUTCOME_REGISTRY_ANALYSIS = "outcome_registry_analysis"
    QUALIFICATION_RECORD = "qualification_record"
    DELIVERY_RECEIPT = "delivery_receipt"
    EXTERNAL_REPLICATION = "external_replication"


class ImpactAction(StrEnum):
    """Read-only review proposal derived from current active findings."""

    PROMOTION_HOLD = "promotion_hold"
    SAFETY_REVIEW_PROPOSED = "safety_review_proposed"
    ANALYSIS_QUALIFICATION_REVIEW = "analysis_qualification_review"
    NO_POSITIVE_EVIDENCE = "no_positive_evidence"
    INTERPRETATION_LIMITED = "interpretation_limited"


class VersionedReference(StrictModel):
    """Exact identifier and immutable version of an external domain object."""

    object_id: Identifier
    version: Identifier


class SourceReference(VersionedReference):
    """Exact source object, version and content digest."""

    source_type: SourceType
    sha256: Digest


class EvidenceGraphReference(StrictModel):
    """Exact owner-scoped evidence graph revision used for verification."""

    graph_id: Identifier
    revision: Annotated[int, Field(ge=1, le=2**31 - 1)]
    sha256: Digest


class StructuredObservation(StrictModel):
    """Bounded non-identifying observation summary."""

    direction: ObservationDirection
    unit: Label | None = None
    expected_category: Label | None = None
    observed_category: Label | None = None
    missingness: MissingnessState = MissingnessState.NOT_APPLICABLE
    adherence: AdherenceState = AdherenceState.NOT_APPLICABLE
    reason_code: Label
    affects_prespecified_endpoint: bool = False


class FindingContent(StrictModel):
    """Complete owner-independent content shared by create and correction requests."""

    subject_ref: SubjectRef
    kind: EvidenceFindingKind
    basis: EvidenceBasis
    concern_level: ConcernLevel
    occurred_at: datetime
    source: SourceReference
    evidence_graph: EvidenceGraphReference
    observation: StructuredObservation
    programme: VersionedReference | None = None
    protocol: VersionedReference | None = None
    qualification: VersionedReference | None = None
    setup: VersionedReference | None = None
    delivery_receipt: VersionedReference | None = None
    outcome_registry: VersionedReference | None = None
    claim: VersionedReference | None = None
    contradicts_finding_id: Identifier | None = None

    @model_validator(mode="after")
    def validate_semantics(self) -> FindingContent:
        """Require aware clocks and explicit contradiction/adherence semantics."""
        if self.occurred_at.tzinfo is None or self.occurred_at.utcoffset() is None:
            raise ValueError("finding occurrence time must include a UTC offset")
        contradictory = self.kind is EvidenceFindingKind.CONTRADICTORY_REPLICATION
        if contradictory != (self.contradicts_finding_id is not None):
            raise ValueError("only contradictory replication names a contradicted finding")
        if (
            self.kind is EvidenceFindingKind.NON_ADHERENCE
            and self.observation.adherence is not AdherenceState.NON_ADHERENT
        ):
            raise ValueError("non-adherence finding requires non_adherent observation state")
        if (
            self.kind is EvidenceFindingKind.NULL_RESULT
            and self.observation.direction is not ObservationDirection.NULL
        ):
            raise ValueError("null result requires null observation direction")
        return self


class EvidenceFindingCreate(FindingContent):
    """Request to create or idempotently replay one finding."""

    finding_id: Identifier | None = None
    idempotency_key: Identifier


class EvidenceFindingRevisionCreate(FindingContent):
    """Request to append one exact content-changing correction."""

    expected_revision: Annotated[int, Field(ge=1, le=2**31 - 1)]
    expected_sha256: Digest
    correction_reason: Label


class FindingLifecycleChange(StrictModel):
    """Exact request for a withdrawal or rights pseudonymisation tombstone."""

    expected_revision: Annotated[int, Field(ge=1, le=2**31 - 1)]
    expected_sha256: Digest
    reason_code: Label


class EvidenceFindingRevision(FindingContent):
    """One complete predecessor-linked and authenticated finding revision."""

    schema_id: Literal["fluctara.evidence-finding.v1"] = Field(alias="schema")
    finding_id: Identifier
    revision: Annotated[int, Field(ge=1, le=2**31 - 1)]
    operator_id: Identifier
    recorded_at: datetime
    previous_revision_sha256: Digest | None = None
    previous_revision_mac: Mac
    correction_reason: Label | None = None
    lifecycle: FindingLifecycle
    finding_sha256: Digest
    revision_mac: Mac

    @model_validator(mode="after")
    def validate_revision_shape(self) -> EvidenceFindingRevision:
        """Require aware time and complete predecessor/correction lineage."""
        if self.recorded_at.tzinfo is None or self.recorded_at.utcoffset() is None:
            raise ValueError("finding recording time must include a UTC offset")
        first = self.revision == 1
        if first != (self.previous_revision_sha256 is None):
            raise ValueError("only finding revision one may omit predecessor digest")
        if first != (self.correction_reason is None):
            raise ValueError("only finding revision one may omit correction reason")
        return self


class FindingImpactSummary(StrictModel):
    """Deterministic read-only policy proposals for one owner or claim."""

    finding_ids: tuple[Identifier, ...]
    actions: tuple[ImpactAction, ...]
    mutation_authority: Literal["none"] = "none"


class AggregateCell(StrictModel):
    """Thresholded aggregate cell without subject-level identifiers."""

    kind: EvidenceFindingKind
    protocol_version: Identifier | None = None
    setup_version: Identifier | None = None
    suppressed: bool
    finding_count: Annotated[int, Field(ge=0)] | None = None
    distinct_subjects: Annotated[int, Field(ge=0)] | None = None
    proportion: Annotated[float, Field(ge=0.0, le=1.0)] | None = None


class AggregateReport(StrictModel):
    """Owner-scoped finding aggregate with subtraction-resistant suppression."""

    minimum_distinct_subjects: Annotated[int, Field(ge=5, le=100)]
    suppressed: bool
    total_findings: Annotated[int, Field(ge=0)] | None = None
    total_distinct_subjects: Annotated[int, Field(ge=0)] | None = None
    cells: tuple[AggregateCell, ...]


class FindingIntegrityResult(StrictModel):
    """Authenticated replay result for a complete finding history."""

    finding_id: Identifier
    valid: Literal[True] = True
    verified_revisions: Annotated[int, Field(ge=1)]
    head_sha256: Digest


class FindingExport(StrictModel):
    """Bounded owner export containing immutable finding history."""

    finding_id: Identifier
    history: tuple[EvidenceFindingRevision, ...]
