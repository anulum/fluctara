# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Recorded and derived N-of-1 self-tracking results
"""Immutable observation, event, analysis, and export values."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from typing import Annotated, Literal, Self

from pydantic import Field, field_validator, model_validator

from fluctara.contracts.blinded_study import AllocationReveal, PlaybackReceipt
from fluctara.contracts.self_tracking_study import (
    AdverseSeverity,
    ConditionCode,
    Digest,
    EventKind,
    FiniteNumber,
    FrozenModel,
    Identifier,
    Label,
    PeriodPlan,
    StudyProtocol,
    StudyStatus,
)


def _aware(value: datetime) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError("timestamp must include a UTC offset")
    return value.astimezone(UTC)


class PeriodObservationCreate(FrozenModel):
    """One completion submitted for a prespecified measurable period."""

    protocol_sha256: Digest
    adherence: FiniteNumber = Field(ge=0.0, le=1.0)
    outcome_value: FiniteNumber | None = None
    missing_reason: Annotated[str, Field(min_length=1, max_length=512)] | None = None
    note: Annotated[str, Field(min_length=1, max_length=1_024)] | None = None

    @model_validator(mode="after")
    def exactly_one_outcome_state(self) -> Self:
        """Distinguish an observed value from explicit missingness."""

        if (self.outcome_value is None) == (self.missing_reason is None):
            raise ValueError("provide either outcome_value or missing_reason")
        return self


class PeriodObservation(PeriodObservationCreate):
    """Persisted owner observation bound to one schedule period."""

    period_index: int = Field(ge=0, le=64)
    recorded_at: datetime

    _normalize_recorded_at = field_validator("recorded_at")(_aware)


class StudyEventCreate(FrozenModel):
    """Append-only deviation, adverse event, or explicit stop request."""

    protocol_sha256: Digest
    kind: EventKind
    description: Annotated[str, Field(min_length=1, max_length=2_048)]
    period_index: int | None = Field(default=None, ge=0, le=64)
    severity: AdverseSeverity | None = None

    @model_validator(mode="after")
    def validate_event(self) -> Self:
        """Reserve severity for adverse events and require it there."""

        adverse = self.kind is EventKind.ADVERSE_EVENT
        if adverse != (self.severity is not None):
            raise ValueError("only adverse events require severity")
        if self.kind is EventKind.SAFETY_VETO and type(self) is StudyEventCreate:
            raise ValueError("safety veto events are system-authored")
        return self


class StudyEvent(StudyEventCreate):
    """Persisted append-only study event."""

    event_id: Identifier
    occurred_at: datetime

    _normalize_occurred_at = field_validator("occurred_at")(_aware)


class StudySnapshot(FrozenModel):
    """Owner-visible study state without mutable protocol fields."""

    protocol: StudyProtocol
    status: StudyStatus
    observations: tuple[PeriodObservation, ...]
    events: tuple[StudyEvent, ...]
    stopped_reason: str | None = None
    updated_at: datetime
    playbacks: tuple[PlaybackReceipt, ...] = Field(default=(), exclude_if=lambda value: not value)
    allocation: AllocationReveal | None = Field(
        default=None, exclude_if=lambda value: value is None
    )

    _normalize_updated_at = field_validator("updated_at")(_aware)


class AssignmentEligibility(FrozenModel):
    """Fail-closed decision for the next incomplete measurable period."""

    eligible: bool
    period: PeriodPlan | None
    veto_reasons: tuple[Label, ...]
    safety_checked_at: datetime

    _normalize_checked_at = field_validator("safety_checked_at")(_aware)


class ConditionSummary(FrozenModel):
    """Descriptive aggregate for one frozen condition."""

    condition: ConditionCode
    observed_periods: int = Field(ge=0)
    missing_periods: int = Field(ge=0)
    low_adherence_periods: int = Field(ge=0)
    mean: FiniteNumber | None


class StudyAnalysis(FrozenModel):
    """Fields of the historical v1 descriptive comparison."""

    study_id: Identifier
    protocol_sha256: Digest
    primary_outcome_id: Identifier
    unit: str
    status: Literal["insufficient_data", "descriptive_complete"]
    condition_a: ConditionSummary
    condition_b: ConditionSummary
    mean_difference_b_minus_a: FiniteNumber | None
    exact_randomization_p_value: FiniteNumber | None
    analyzable_cycles: int = Field(ge=0)
    carryover_handling: str
    missingness_handling: Literal["prespecified_complete_periods_only"]
    claim_ceiling: Literal["within_person_descriptive_comparison"]
    limitations: tuple[Label, ...] = Field(min_length=1)


class StudyAnalysisV2(StudyAnalysis):
    """Descriptive comparison with the exact binary64 calculation identified."""

    calculation_version: Literal["sign_flip_binary64_v2"]


class TypeICalibration(FrozenModel):
    """Deterministic null-simulation evidence for the exact test implementation."""

    cycles: int = Field(ge=2, le=8)
    alpha: FiniteNumber = Field(gt=0.0, lt=1.0)
    null_series: int = Field(gt=0)
    assignments_per_series: int = Field(gt=0)
    empirical_rejection_rate: FiniteNumber = Field(ge=0.0, le=1.0)
    passes: bool


class StudyExport(FrozenModel):
    """Content-addressed machine-readable snapshot and analysis export."""

    schema_id: Literal["fluctara.self-tracking-export.v1", "fluctara.self-tracking-export.v2"] = (
        Field(
            default="fluctara.self-tracking-export.v1",
            alias="schema",
        )
    )
    snapshot: StudySnapshot
    analysis: StudyAnalysis | StudyAnalysisV2
    exported_at: datetime
    export_sha256: Digest

    _normalize_exported_at = field_validator("exported_at")(_aware)

    @model_validator(mode="after")
    def verify_export(self) -> Self:
        """Authenticate the complete frozen snapshot and analysis."""

        is_v2 = self.schema_id == "fluctara.self-tracking-export.v2"
        if is_v2 != isinstance(self.analysis, StudyAnalysisV2):
            raise ValueError("analysis calculation version must match the export schema")
        if self.export_sha256 != study_export_digest(self):
            raise ValueError("export_sha256 does not authenticate the export")
        return self


def study_export_digest(export: StudyExport) -> str:
    """Return the canonical digest excluding the digest field itself."""

    payload = export.model_dump(mode="json", by_alias=True, exclude={"export_sha256"})
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(canonical).hexdigest()
