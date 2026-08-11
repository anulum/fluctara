# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Body and sensory profile contracts
"""Public contracts for immutable Body and Sensory Profile revisions."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

Identifier = Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9._:-]{0,127}$")]


class FrozenModel(BaseModel):
    """Reject unknown input and prevent response mutation."""

    model_config = ConfigDict(extra="forbid", frozen=True)


class ProfileValueState(StrEnum):
    """Explicit state of a profile field without implicit inference."""

    VALUE = "value"
    UNKNOWN = "unknown"
    PREFER_NOT_TO_SAY = "prefer_not_to_say"
    CLEARED = "cleared"


class ProfileFieldInput(FrozenModel):
    """One allowlisted field observation and its provenance envelope."""

    field_id: Identifier
    state: ProfileValueState
    value: Any | None = None
    provenance: Identifier
    measurement_method: str | None = Field(None, max_length=256)
    confidence: Identifier
    effective_at: datetime
    expires_at: datetime | None = None
    correction_of_revision: int | None = Field(None, ge=1)

    @field_validator("effective_at", "expires_at")
    @classmethod
    def require_aware_time(cls, value: datetime | None) -> datetime | None:
        """Normalize timestamps to UTC and reject ambiguous local time."""

        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("profile timestamps must include a UTC offset")
        return value.astimezone(UTC)

    @model_validator(mode="after")
    def value_matches_state(self) -> Self:
        """Require payload only for the explicit value state."""

        if (self.state is ProfileValueState.VALUE) != (self.value is not None):
            raise ValueError("value must be present only when state is value")
        if self.expires_at is not None and self.expires_at <= self.effective_at:
            raise ValueError("expires_at must be after effective_at")
        return self


class ProfileRevisionCreate(FrozenModel):
    """Append one optimistic, idempotent profile snapshot revision."""

    idempotency_key: Identifier
    expected_revision: int = Field(ge=0)
    schema_version: Identifier
    notice_version: Identifier
    purpose_id: Identifier
    fields: tuple[ProfileFieldInput, ...] = Field(min_length=1, max_length=59)

    @field_validator("fields")
    @classmethod
    def unique_fields(cls, fields: tuple[ProfileFieldInput, ...]) -> tuple[ProfileFieldInput, ...]:
        """Reject ambiguous duplicate field observations."""

        identifiers = [field.field_id for field in fields]
        if len(identifiers) != len(set(identifiers)):
            raise ValueError("fields must contain unique field_id values")
        return fields


class ProfileField(FrozenModel):
    """Decrypted owner-visible field state from one immutable revision."""

    field_id: str
    path: str
    state: ProfileValueState
    value: Any | None = None
    provenance: str
    measurement_method: str | None = None
    confidence: str
    effective_at: datetime
    expires_at: datetime | None = None
    correction_of_revision: int | None = None


class ProfileRevision(FrozenModel):
    """One immutable, owner-scoped profile snapshot."""

    profile_id: str
    revision: int
    schema_version: str
    notice_version: str
    purpose_id: str
    fields: tuple[ProfileField, ...]
    created_at: datetime
    previous_digest: str | None = None
    digest: str


class ProfileAuditEvent(FrozenModel):
    """Value-free mutation evidence for a profile revision."""

    profile_id: str
    revision: int
    purpose_id: str
    field_ids: tuple[str, ...]
    field_count: int
    actor_matches_owner: bool
    created_at: datetime
    digest: str


class SelectiveProfileResponse(FrozenModel):
    """A purpose-limited projection of the latest profile revision."""

    profile_id: str
    revision: int
    purpose_id: str
    fields: tuple[ProfileField, ...]
    omitted_expired: tuple[str, ...]


class ProfileFieldDeletionRequest(FrozenModel):
    """Redact selected field values from every retained profile revision."""

    idempotency_key: Identifier
    expected_revision: int = Field(ge=1)
    field_ids: tuple[Identifier, ...] = Field(min_length=1, max_length=59)

    @field_validator("field_ids")
    @classmethod
    def unique_field_ids(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        """Reject duplicated deletion targets."""

        if len(values) != len(set(values)):
            raise ValueError("field_ids must be unique")
        return tuple(sorted(values))


class ProfileFieldDeletionResult(FrozenModel):
    """Value-free result of an idempotent profile-field redaction."""

    tombstone_id: str
    profile_id: str
    deleted_field_ids: tuple[str, ...]
    redacted_revisions: int
    previous_revision: int
    revision: int
    prior_digest: str
    digest: str
    created_at: datetime
