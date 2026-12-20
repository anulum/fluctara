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
    CONCEALED = "concealed"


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
    value : object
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
            if self.condition not in {ConditionCode.A, ConditionCode.B, ConditionCode.CONCEALED}:
                raise ValueError("intervention periods require condition A or B, or concealed")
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


OPEN_LABEL: Literal["open_label_self_administered"] = "open_label_self_administered"
"""Masking of a study whose schedule names each period's programme."""

DOUBLE_BLIND_ACTIVE_SHAM: Literal["double_blind_active_sham"] = "double_blind_active_sham"
"""Masking of a study that plays an active binaural beat or its matched sham, concealed."""

StudyMasking = Literal["open_label_self_administered", "double_blind_active_sham"]


def _absent(value: object) -> bool:
    """Leave an unset optional field out of the wire form and the protocol digest.

    Protocols, snapshots and exports stored before a field existed then read back, verify and
    serialise exactly as they did.
    """
    return value is None or value == ()


class AudioPreset(FrozenModel):
    """The binaural beat a double-blind study plays: arm A active, arm B its matched sham.

    Binaural beats are heard for carriers up to about 1 kHz and beats up to about 30 Hz, so
    the ranges stay inside them. Carrier and beat move in 0.5 Hz steps, which makes the 20 s
    loop of both arms seamless: the active ears at ``carrier_hz`` and ``carrier_hz +
    beat_hz`` and the sham ears at ``carrier_hz + beat_hz / 2`` all complete whole cycles.
    """

    carrier_hz: FiniteNumber = Field(ge=100.0, le=1000.0)
    beat_hz: FiniteNumber = Field(ge=1.0, le=30.0)
    session_minutes: int = Field(ge=5, le=60)

    @model_validator(mode="after")
    def require_half_hertz_steps(self) -> Self:
        """Keep carrier and beat on the 0.5 Hz grid the seamless loop needs."""
        for name, value in (("carrier_hz", self.carrier_hz), ("beat_hz", self.beat_hz)):
            if not float(value * 2).is_integer():
                raise ValueError(f"{name} must be a multiple of 0.5 Hz")
        return self


class FrozenAudioPreset(AudioPreset):
    """An audio preset frozen into a protocol with the renderer that plays it."""

    renderer: Literal["active_sham_loop_v1"] = "active_sham_loop_v1"
    sample_rate_hz: Literal[48000] = 48000
    loop_seconds: Literal[20] = 20
    target_lufs: FiniteNumber = Field(default=-16.0, ge=-16.0, le=-16.0)
    true_peak_ceiling_dbtp: FiniteNumber = Field(default=-1.0, ge=-1.0, le=-1.0)


class StopRules(FrozenModel):
    """Prespecified automatic stop policy."""

    adverse_severity: AdverseSeverity = AdverseSeverity.MODERATE
    consecutive_missing_periods: int = Field(default=2, ge=1, le=8)


class StudyCreate(FrozenModel):
    """User-authored choices accepted before immutable protocol creation."""

    title: Label
    authority: Literal["general_self_tracking"] = "general_self_tracking"
    masking: StudyMasking = OPEN_LABEL
    programme_a: ProgrammeSelection | None = None
    programme_b: ProgrammeSelection | None = None
    audio: AudioPreset | None = None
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
        """Reject self-comparisons, arms unlike the masking and designs without carryover care."""
        if self.masking == OPEN_LABEL:
            if self.programme_a is None or self.programme_b is None or self.audio is not None:
                raise ValueError("an open-label study compares two programmes and no audio preset")
            a = (self.programme_a.programme_id, self.programme_a.version)
            b = (self.programme_b.programme_id, self.programme_b.version)
            if a == b:
                raise ValueError("programme A and B must be different exact versions")
        elif self.audio is None or self.programme_a is not None or self.programme_b is not None:
            raise ValueError("a double-blind study plays one audio preset and names no programme")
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
    programme_a: FrozenProgramme | None = Field(default=None, exclude_if=_absent)
    programme_b: FrozenProgramme | None = Field(default=None, exclude_if=_absent)
    audio: FrozenAudioPreset | None = Field(default=None, exclude_if=_absent)
    outcome_registry: FrozenOutcomeRegistry
    baseline_days: int
    period_days: int
    washout_days: int
    early_measurement_exclusion_days: int
    cycles: int
    minimum_adherence: FiniteNumber
    stop_rules: StopRules
    masking: StudyMasking = OPEN_LABEL
    assignment_seed_sha256: Digest
    allocation_commitment_sha256: Digest | None = Field(default=None, exclude_if=_absent)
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
        concealed = [
            plan.condition is ConditionCode.CONCEALED
            for plan in self.schedule
            if plan.phase is PeriodPhase.INTERVENTION
        ]
        programmes = (self.programme_a is not None, self.programme_b is not None)
        audio = (self.audio is not None, self.allocation_commitment_sha256 is not None)
        if self.masking == DOUBLE_BLIND_ACTIVE_SHAM:
            if any(programmes) or not all(audio) or not all(concealed):
                raise ValueError("a double-blind protocol plays audio and conceals every condition")
        elif not all(programmes) or any(audio) or any(concealed):
            raise ValueError("an open-label protocol names both programmes and every condition")
        if self.protocol_sha256 != study_protocol_digest(self):
            raise ValueError("protocol_sha256 does not authenticate the protocol")
        return self


def _canonical_json(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()


def study_protocol_digest(protocol: StudyProtocol) -> str:
    """Return the SHA-256 identity of a protocol excluding its digest field."""
    payload = protocol.model_dump(mode="json", by_alias=True, exclude={"protocol_sha256"})
    return hashlib.sha256(_canonical_json(payload)).hexdigest()
