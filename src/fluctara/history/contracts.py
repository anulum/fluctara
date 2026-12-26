# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session history contracts
"""Strict contracts for private session history and conservative reconstruction."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fluctara.personalization.constraint_contracts import (
    PersonalConstraintResult,
    RegisteredPersonalConstraintCommand,
)

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[^\x00-\x1f\x7f-\x9f]+$"),
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class StrictModel(BaseModel):
    """Reject undeclared fields across the history write surface."""

    model_config = ConfigDict(extra="forbid")


class HistoryAnnotationKind(StrEnum):
    """User-authored annotation categories with distinct display semantics."""

    OUTCOME = "outcome"
    ADVERSE = "adverse"
    NOTE = "note"


class AdverseSeverity(StrEnum):
    """Non-diagnostic severity labels for a user-observed adverse response."""

    MILD = "mild"
    MODERATE = "moderate"
    SEVERE = "severe"


class HistoryCreateRequest(StrictModel):
    """Bind one server-reconstructed compile result to an owned receipt."""

    idempotency_key: Identifier
    receipt_id: Identifier
    command: RegisteredPersonalConstraintCommand
    expected_constraint_sha256: Digest
    expected_ir_sha256: Digest


class HistorySnapshot(StrictModel):
    """Encrypted immutable source record for one original compiled setup."""

    schema_id: Literal["fluctara.session-history.v1"] = "fluctara.session-history.v1"
    data_label: Literal["original"] = "original"
    receipt_id: Identifier
    command: RegisteredPersonalConstraintCommand
    result: PersonalConstraintResult
    recorded_at: datetime


class HistoryAnnotationCreate(StrictModel):
    """Append a user observation or a correction without rewriting history."""

    idempotency_key: Identifier
    kind: HistoryAnnotationKind
    summary: str = Field(min_length=1, max_length=2000)
    observed_at: datetime
    outcome_value: float | None = Field(default=None, ge=-1e12, le=1e12)
    outcome_unit: str | None = Field(default=None, min_length=1, max_length=64)
    severity: AdverseSeverity | None = None
    correction_of: Identifier | None = None

    @field_validator("summary")
    @classmethod
    def normalise_summary(cls, value: str) -> str:
        """Reject whitespace-only observations and normalise outer whitespace."""
        normalised = value.strip()
        if not normalised:
            raise ValueError("summary cannot be blank")
        return normalised

    @model_validator(mode="after")
    def validate_kind_fields(self) -> Self:
        """Keep outcome values and adverse severity on their matching kinds."""
        if (self.outcome_value is not None or self.outcome_unit is not None) and (
            self.kind is not HistoryAnnotationKind.OUTCOME
        ):
            raise ValueError("outcome value and unit require kind=outcome")
        if (self.outcome_value is None) != (self.outcome_unit is None):
            raise ValueError("outcome value and unit must be supplied together")
        if self.severity is not None and self.kind is not HistoryAnnotationKind.ADVERSE:
            raise ValueError("severity requires kind=adverse")
        return self


class HistoryAnnotation(StrictModel):
    """One append-only annotation revision in an owner's history."""

    annotation_id: Identifier
    kind: HistoryAnnotationKind
    summary: str
    observed_at: datetime
    outcome_value: float | None
    outcome_unit: str | None
    severity: AdverseSeverity | None
    correction_of: Identifier | None
    corrected_by: Identifier | None
    created_at: datetime


class ReplayEligibility(StrictModel):
    """Current conservative reconstruction decision for one historical setup."""

    eligible: bool
    reasons: tuple[str, ...]


class HistoryEntry(StrictModel):
    """Privacy-minimised owner projection of one retained compiled session."""

    history_id: Identifier
    revision: int = Field(ge=1)
    data_label: Literal["original"]
    programme_id: Identifier
    programme_version: Identifier
    profile_revision: int = Field(ge=1)
    context_revision: int = Field(ge=1)
    candidate_id: Identifier
    device_id: Identifier
    capability_revision: int = Field(ge=1)
    qualification_id: Identifier
    qualification_version: int = Field(ge=1)
    receipt_id: Identifier
    receipt_status: Literal["complete", "partial"]
    constraint_sha256: Digest
    ir_sha256: Digest
    compile_at: datetime
    created_at: datetime
    updated_at: datetime
    annotations: tuple[HistoryAnnotation, ...]
    annotation_history: tuple[HistoryAnnotation, ...]
    replay: ReplayEligibility
    association_boundary: Literal["retrospective_association_not_efficacy_proof"] = (
        "retrospective_association_not_efficacy_proof"
    )


class HistoryPage(StrictModel):
    """Cursor-paginated owner history inside the window that the plan shows."""

    items: tuple[HistoryEntry, ...]
    next_cursor: str | None
    shown_since: datetime | None = Field(
        default=None, description="Start of the shown history. Null shows everything."
    )
    older_entries: int = Field(
        default=0, ge=0, description="Stored entries before the window. The export has them."
    )


class HistoryDifference(StrictModel):
    """One value-free field difference between two owned session records."""

    field: str
    left: str | int
    right: str | int


class HistoryComparison(StrictModel):
    """Bounded comparison that makes no causal or efficacy inference."""

    left_history_id: Identifier
    right_history_id: Identifier
    differences: tuple[HistoryDifference, ...]
    shared_annotations: int = Field(ge=0)
    conclusion: Literal["comparison_only_no_causal_inference"] = (
        "comparison_only_no_causal_inference"
    )


class HistoryReplay(StrictModel):
    """A deterministic reconstruction; it never starts physical output."""

    source_history_id: Identifier
    data_label: Literal["reconstructed"] = "reconstructed"
    result: PersonalConstraintResult
    exact_match: Literal[True] = True
    execution_started: Literal[False] = False


class HistoryDeletionRequest(StrictModel):
    """Optimistic, idempotent request to redact one session-history record."""

    idempotency_key: Identifier
    expected_revision: int = Field(ge=1)


class HistoryDeletionResult(StrictModel):
    """Value-free deletion tombstone and external-custody boundary."""

    history_id: Identifier
    deleted: Literal[True] = True
    revision: int = Field(ge=2)
    deleted_annotations: int = Field(ge=0)
    deleted_at: datetime
    retained_boundaries: tuple[str, ...]


class HistoryTombstone(StrictModel):
    """Value-free proof that a history record and its notes were redacted."""

    history_id: Identifier
    revision: int = Field(ge=2)
    deleted_at: datetime


class HistoryExport(StrictModel):
    """Owner export including active records, revision history and tombstones."""

    schema_id: Literal["fluctara.session-history-export.v1"] = "fluctara.session-history-export.v1"
    exported_at: datetime
    entries: tuple[HistoryEntry, ...]
    tombstones: tuple[HistoryTombstone, ...]
    limitations: tuple[str, ...]


class HistorySyncAction(StrEnum):
    """Offline mutation actions accepted by the deterministic sync surface."""

    ADD_ANNOTATION = "add_annotation"
    DELETE_HISTORY = "delete_history"


class HistorySyncOperation(StrictModel):
    """One client-generated, idempotent mutation in an offline sync batch."""

    operation_id: Identifier
    history_id: Identifier
    action: HistorySyncAction
    expected_revision: int = Field(ge=1)
    annotation: HistoryAnnotationCreate | None = None

    @model_validator(mode="after")
    def validate_payload(self) -> Self:
        """Require an annotation payload only for annotation operations."""
        if (self.action is HistorySyncAction.ADD_ANNOTATION) != (self.annotation is not None):
            raise ValueError("annotation payload must match add_annotation action")
        return self


class HistorySyncRequest(StrictModel):
    """Ordered offline mutation batch for one local device installation."""

    device_id: Identifier
    operations: tuple[HistorySyncOperation, ...] = Field(min_length=1, max_length=100)

    @field_validator("operations")
    @classmethod
    def unique_operation_ids(
        cls, value: tuple[HistorySyncOperation, ...]
    ) -> tuple[HistorySyncOperation, ...]:
        """Reject ambiguous duplicate operation identifiers in one batch."""
        ids = tuple(item.operation_id for item in value)
        if len(ids) != len(set(ids)):
            raise ValueError("operation_id values must be unique")
        return value


class HistorySyncAcknowledgement(StrictModel):
    """Per-operation acknowledgement retained for exact offline replay."""

    operation_id: Identifier
    status: Literal["applied", "replayed", "conflict", "not_found"]
    history_id: Identifier
    revision: int | None = Field(default=None, ge=1)
    detail: str


class HistorySyncResult(StrictModel):
    """Ordered sync acknowledgements and a fresh cursor-paginated projection."""

    acknowledgements: tuple[HistorySyncAcknowledgement, ...]
    page: HistoryPage
