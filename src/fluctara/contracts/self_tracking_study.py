# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Frozen contracts for descriptive N-of-1 self-tracking studies
"""Closed protocol and observation contracts for personal A/B comparisons.

These records support general self-tracking only. They deliberately do not
authorise clinical research or turn a within-person comparison into a causal,
diagnostic, efficacy, or therapeutic claim.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

SELF_TRACKING_STUDY_SCHEMA_V1 = "fluctara.self-tracking-study.v1"

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[a-z0-9][a-z0-9._:-]*$"),
]
Label = Annotated[str, Field(min_length=1, max_length=256)]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
FiniteNumber = Annotated[float, Field(allow_inf_nan=False)]


class FrozenModel(BaseModel):
    """Closed immutable wire value."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class StudyStatus(StrEnum):
    """Lifecycle of an immutable self-tracking protocol."""

    ACTIVE = "active"
    COMPLETED = "completed"
    STOPPED = "stopped"


class PeriodPhase(StrEnum):
    """Prespecified phase represented by a schedule row."""

    BASELINE = "baseline"
    WASHOUT = "washout"
    INTERVENTION = "intervention"


class ConditionCode(StrEnum):
    """Opaque analysis labels; package identity remains separately frozen."""

    BASELINE = "baseline"
    A = "A"
    B = "B"


class AdverseSeverity(StrEnum):
    """Ordered participant-reported adverse-event severity."""

    MILD = "mild"
    MODERATE = "moderate"
    SEVERE = "severe"
    URGENT_HELP_SUGGESTED = "urgent_help_suggested"


def adverse_severity_label(value: object) -> str:
    """Return ``value`` as an :class:`AdverseSeverity` label, refusing anything else.

    There is no default and no mapping: an unknown, missing or differently written
    label raises and names the accepted values, so nothing is recorded as a milder
    severity than the one reported.

    Parameters
    ----------
    value
        The reported severity, a label or an :class:`AdverseSeverity` member.

    Returns
    -------
    str
        The label, exactly as one of the :class:`AdverseSeverity` values.

    Raises
    ------
    ValueError
        If ``value`` is not one of the :class:`AdverseSeverity` labels.
    """
    accepted = tuple(level.value for level in AdverseSeverity)
    if isinstance(value, str) and value in accepted:
        return str(AdverseSeverity(value).value)
    raise ValueError(f"severity must be one of {', '.join(accepted)}; got {value!r}")


class EventKind(StrEnum):
    """Append-only event categories available in a personal study."""

    DEVIATION = "deviation"
    ADVERSE_EVENT = "adverse_event"
    MANUAL_STOP = "manual_stop"
    SAFETY_VETO = "safety_veto"


class ProgrammeSelection(FrozenModel):
    """User selection resolved to an exact active and qualified version."""

    programme_id: Identifier
    version: Identifier
    qualification_id: Identifier


class FrozenProgramme(FrozenModel):
    """Exact programme and qualification snapshot frozen into the protocol."""

    programme_id: Identifier
    version: Identifier
    name: Label
    content_sha256: Digest
    qualification_id: Identifier
    qualification_version: int = Field(ge=1)
    qualification_sha256: Digest


class FrozenOutcomeRegistry(FrozenModel):
    """Exact owner registry revision that prevents outcome switching."""

    registry_id: Identifier
    revision: int = Field(ge=1)
    registry_sha256: Digest
    primary_outcome_id: Identifier
    primary_outcome_label: Label
    unit: Annotated[str, Field(min_length=1, max_length=64)]
    direction: Identifier


class PeriodPlan(FrozenModel):
    """One immutable baseline, washout, or intervention schedule row."""

    period_index: int = Field(ge=0, le=64)
    cycle_index: int | None = Field(default=None, ge=0, le=16)
    phase: PeriodPhase
    condition: ConditionCode | None = None
    start_day: int = Field(ge=0, le=2_048)
    end_day: int = Field(gt=0, le=2_048)
    analysis_starts_day: int | None = Field(default=None, ge=0, le=2_048)

    @model_validator(mode="after")
    def validate_period(self) -> Self:
        """Bind phase, condition, cycle, and analysis window consistently."""

        if self.end_day <= self.start_day:
            raise ValueError("period end_day must follow start_day")
        if self.phase is PeriodPhase.INTERVENTION:
            if self.condition not in {ConditionCode.A, ConditionCode.B}:
                raise ValueError("intervention periods require condition A or B")
            if self.cycle_index is None:
                raise ValueError("only intervention periods belong to a cycle")
            if self.analysis_starts_day is None:
                raise ValueError("only intervention periods require analysis_starts_day")
            if not self.start_day <= self.analysis_starts_day < self.end_day:
                raise ValueError("analysis_starts_day must fall inside the intervention period")
        else:
            if self.cycle_index is not None:
                raise ValueError("only intervention periods belong to a cycle")
            if self.analysis_starts_day is not None:
                raise ValueError("only intervention periods require analysis_starts_day")
            if self.phase is PeriodPhase.BASELINE and self.condition is not ConditionCode.BASELINE:
                raise ValueError("baseline period requires the baseline condition")
            if self.phase is PeriodPhase.WASHOUT and self.condition is not None:
                raise ValueError("washout periods cannot carry a condition")
        return self


class StopRules(FrozenModel):
    """Prespecified automatic stop policy."""

    adverse_severity: AdverseSeverity = AdverseSeverity.MODERATE
    consecutive_missing_periods: int = Field(default=2, ge=1, le=8)


class StudyCreate(FrozenModel):
    """User-authored choices accepted before immutable protocol creation."""

    title: Label
    authority: Literal["general_self_tracking"] = "general_self_tracking"
    programme_a: ProgrammeSelection
    programme_b: ProgrammeSelection
    outcome_registry_id: Identifier
    primary_outcome_id: Identifier
    baseline_days: int = Field(default=3, ge=1, le=30)
    period_days: int = Field(default=3, ge=2, le=30)
    washout_days: int = Field(default=1, ge=0, le=14)
    early_measurement_exclusion_days: int = Field(default=0, ge=0, le=14)
    cycles: int = Field(default=4, ge=2, le=8)
    minimum_adherence: FiniteNumber = Field(default=0.8, ge=0.0, le=1.0)
    stop_rules: StopRules = Field(default_factory=StopRules)
    limitations_acknowledged: Literal[True]

    @model_validator(mode="after")
    def validate_design(self) -> Self:
        """Reject self-comparisons and designs with no carryover handling."""

        a = (self.programme_a.programme_id, self.programme_a.version)
        b = (self.programme_b.programme_id, self.programme_b.version)
        if a == b:
            raise ValueError("programme A and B must be different exact versions")
        if self.washout_days == 0 and self.early_measurement_exclusion_days == 0:
            raise ValueError("design requires washout or early-measurement exclusion")
        if self.early_measurement_exclusion_days >= self.period_days:
            raise ValueError("early-measurement exclusion must leave analyzable days")
        return self


class StudyProtocol(FrozenModel):
    """Content-addressed protocol frozen before the first assignment."""

    schema_id: Literal["fluctara.self-tracking-study.v1"] = Field(
        default="fluctara.self-tracking-study.v1",
        alias="schema",
    )
    study_id: Identifier
    title: Label
    authority: Literal["general_self_tracking"]
    programme_a: FrozenProgramme
    programme_b: FrozenProgramme
    outcome_registry: FrozenOutcomeRegistry
    baseline_days: int
    period_days: int
    washout_days: int
    early_measurement_exclusion_days: int
    cycles: int
    minimum_adherence: FiniteNumber
    stop_rules: StopRules
    masking: Literal["open_label_self_administered"] = "open_label_self_administered"
    assignment_seed_sha256: Digest
    schedule: tuple[PeriodPlan, ...] = Field(min_length=5, max_length=33)
    created_at: datetime
    protocol_sha256: Digest

    @field_validator("created_at")
    @classmethod
    def normalize_created_at(cls, value: datetime) -> datetime:
        """Require an aware timestamp and canonicalise it to UTC."""

        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("created_at must include a UTC offset")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def verify_protocol(self) -> Self:
        """Authenticate the complete frozen protocol and ordered schedule."""

        if tuple(item.period_index for item in self.schedule) != tuple(range(len(self.schedule))):
            raise ValueError("schedule period indexes must be contiguous")
        if self.protocol_sha256 != study_protocol_digest(self):
            raise ValueError("protocol_sha256 does not authenticate the protocol")
        return self


def _canonical_json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()


def study_protocol_digest(protocol: StudyProtocol) -> str:
    """Return the SHA-256 identity of a protocol excluding its digest field."""

    payload = protocol.model_dump(mode="json", by_alias=True, exclude={"protocol_sha256"})
    return hashlib.sha256(_canonical_json(payload)).hexdigest()
