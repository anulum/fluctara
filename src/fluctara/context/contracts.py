# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Context profile contracts
"""Public contracts for short-lived context events and live projections."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")]


class FrozenModel(BaseModel):
    """Reject unknown input and prevent response mutation."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class ContextValueState(StrEnum):
    """Explicit availability state for one transient context input."""

    VALUE = "value"
    UNKNOWN = "unknown"
    UNAVAILABLE = "unavailable"
    PREFER_NOT_TO_SAY = "prefer_not_to_say"
    CLEARED = "cleared"


class ContextFieldInput(FrozenModel):
    """One transient field observation with provenance and uncertainty."""

    field_id: Identifier
    state: ContextValueState
    value: Any | None = None
    source: Identifier
    quality: Identifier
    observed_at: datetime
    expires_at: datetime | None = None
    uncertainty: float | None = Field(None, ge=0.0, le=1.0, allow_inf_nan=False)
    method: str | None = Field(None, max_length=256)
    frame_id: Identifier | None = None

    @field_validator("observed_at", "expires_at")
    @classmethod
    def require_aware_time(cls, value: datetime | None) -> datetime | None:
        """Normalize timestamps to UTC and reject ambiguous local time."""

        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("context timestamps must include a UTC offset")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def value_matches_state(self) -> Self:
        """Require a payload only for an explicit value observation."""

        if (self.state is ContextValueState.VALUE) != (self.value is not None):
            raise ValueError("value must be present only when state is value")
        if self.expires_at is not None and self.expires_at <= self.observed_at:
            raise ValueError("expires_at must be after observed_at")
        return self


class ContextEventCreate(FrozenModel):
    """Append one optimistic, idempotent set of context observations."""

    idempotency_key: Identifier
    expected_revision: int = Field(ge=0)
    schema_version: Identifier
    notice_version: Identifier
    fields: tuple[ContextFieldInput, ...] = Field(min_length=1, max_length=16)

    @field_validator("fields")
    @classmethod
    def unique_fields(cls, fields: tuple[ContextFieldInput, ...]) -> tuple[ContextFieldInput, ...]:
        """Reject two competing values for the same field in one event."""

        identifiers = [field.field_id for field in fields]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("fields must contain unique field_id values")
        return fields


class ContextField(FrozenModel):
    """Decrypted owner-visible state for one transient field."""

    field_id: str
    path: str
    purpose_id: str
    state: ContextValueState
    value: Any | None = None
    source: str
    quality: str
    observed_at: datetime
    expires_at: datetime
    uncertainty: float | None = None
    method: str | None = None
    frame_id: str | None = None


class ContextEvent(FrozenModel):
    """One immutable encrypted event in the owner's context stream."""

    context_id: str
    event_id: str
    revision: int
    schema_version: str
    notice_version: str
    fields: tuple[ContextField, ...]
    created_at: datetime
    expires_at: datetime
    previous_digest: str | None = None
    digest: str


class ContextSnapshot(FrozenModel):
    """Live projection that never includes expired or cleared observations."""

    context_id: str
    revision: int
    as_of: datetime
    fields: tuple[ContextField, ...]
    missing_field_ids: tuple[str, ...]
    expired_field_ids: tuple[str, ...]


class ReadinessInputState(StrEnum):
    """Transparent context availability state, not a health or efficacy score."""

    BLOCKED = "blocked"
    INSUFFICIENT = "insufficient"
    CAUTION = "caution"
    AVAILABLE = "available"


class ReadinessInputRequest(FrozenModel):
    """Evaluate one exact context revision under dominant safety inputs."""

    context_revision: int = Field(ge=1)
    user_stop_active: bool
    contraindication_refs: tuple[Identifier, ...] = Field(default=(), max_length=32)

    @field_validator("contraindication_refs")
    @classmethod
    def unique_refs(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        """Reject duplicated opaque constraint references."""

        if len(values) != len(set(values)):
            raise ValueError("contraindication_refs must be unique")
        return values


class ReadinessInputs(FrozenModel):
    """Explain usable, missing, stale, and safety-dominant readiness inputs."""

    context_id: str
    revision: int
    state: ReadinessInputState
    reasons: tuple[str, ...]
    fields: tuple[ContextField, ...]
    missing_field_ids: tuple[str, ...]
    expired_field_ids: tuple[str, ...]
    user_stop_active: bool
    contraindication_refs: tuple[str, ...]
    score: None = None


class ContextClearResult(FrozenModel):
    """Owner-requested deletion result for the transient context stream."""

    deleted_events: int


class ContextFieldDeletionRequest(FrozenModel):
    """Redact selected field values from every retained context event."""

    idempotency_key: Identifier
    expected_revision: int = Field(ge=1)
    field_ids: tuple[Identifier, ...] = Field(min_length=1, max_length=16)

    @field_validator("field_ids")
    @classmethod
    def unique_field_ids(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        """Reject duplicated deletion targets."""

        if len(values) != len(set(values)):
            raise ValueError("field_ids must be unique")
        return tuple(sorted(values))


class ContextFieldDeletionResult(FrozenModel):
    """Value-free result of an idempotent context-field redaction."""

    tombstone_id: str
    context_id: str
    deleted_field_ids: tuple[str, ...]
    redacted_events: int
    previous_revision: int
    revision: int
    prior_digest: str
    digest: str
    created_at: datetime
