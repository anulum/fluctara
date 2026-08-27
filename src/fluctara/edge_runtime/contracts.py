# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Privacy-Sovereign Edge Runtime Contracts
"""Closed contracts for local package custody and runtime state."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fluctara.contracts.protocol_package import ProtocolPackageV1

EDGE_PACKAGE_UPDATE_SCHEMA_V1 = "fluctara.edge-package-update.v1"

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[a-z0-9][a-z0-9._:/+-]*$"),
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
BoundedText = Annotated[str, Field(min_length=1, max_length=512)]


class FrozenModel(BaseModel):
    """Immutable closed base for edge-runtime records."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class AttestationLevel(StrEnum):
    """Authority carried by caller-verified platform evidence."""

    NONE = "none"
    HOST_VERIFIED = "host_verified"
    PLATFORM_VERIFIED = "platform_verified"


class RuntimeEventKind(StrEnum):
    """Encrypted local event categories understood by selective disclosure."""

    PACKAGE_INSTALLED = "package_installed"
    PROTOCOL_COMPILED = "protocol_compiled"
    REGULATION_DERIVED = "regulation_derived"
    OUTPUT_STOPPED = "output_stopped"
    PAYLOADS_DELETED = "payloads_deleted"


class DisclosureField(StrEnum):
    """Non-raw fields an owner may permit in one sync batch."""

    EVENT_KIND = "event_kind"
    PACKAGE_SHA256 = "package_sha256"
    RESULT_SHA256 = "result_sha256"
    STOP_REASON = "stop_reason"
    DELETION_RECEIPT = "deletion_receipt"


class RuntimeState(StrEnum):
    """Fail-safe local orchestration state."""

    IDLE = "idle"
    COMPILED = "compiled"
    RUNNING = "running"
    STOPPED = "stopped"


def aware_utc(value: datetime, field_name: str) -> datetime:
    """Return an aware instant normalized to UTC."""

    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must include a UTC offset")
    return value.astimezone(UTC)


class EdgeAttestation(FrozenModel):
    """Caller-verified attestation bound to an exact runtime tuple."""

    level: AttestationLevel
    device_id: Identifier
    application_id: Identifier
    application_version: Annotated[str, Field(min_length=1, max_length=96)]
    observed_at: datetime
    expires_at: datetime | None = None
    verifier_id: Identifier | None = None
    evidence_sha256: Digest | None = None

    @field_validator("observed_at")
    @classmethod
    def aware_observed_at(cls, value: datetime) -> datetime:
        """Normalize the observation time to UTC."""

        return aware_utc(value, "observed_at")

    @field_validator("expires_at")
    @classmethod
    def aware_expires_at(cls, value: datetime | None) -> datetime | None:
        """Normalize an optional expiry to UTC."""

        return aware_utc(value, "expires_at") if value is not None else None

    @model_validator(mode="after")
    def validate_authority(self) -> Self:
        """Keep absent and verified evidence states unambiguous."""

        has_evidence = self.verifier_id is not None and self.evidence_sha256 is not None
        if self.level is AttestationLevel.NONE and (
            self.verifier_id is not None or self.evidence_sha256 is not None
        ):
            raise ValueError("unattested runtime cannot carry verifier evidence")
        if self.level is not AttestationLevel.NONE and not has_evidence:
            raise ValueError("verified attestation requires verifier and evidence digest")
        if self.expires_at is not None and self.expires_at <= self.observed_at:
            raise ValueError("attestation expiry must follow observation")
        return self


class EdgePackageUpdate(FrozenModel):
    """Signed monotonic package update accepted by an edge runtime."""

    schema_id: Literal["fluctara.edge-package-update.v1"] = Field(
        default="fluctara.edge-package-update.v1",
        alias="schema",
    )
    update_id: Identifier
    release_sequence: Annotated[int, Field(ge=1, le=2_147_483_647)]
    package: ProtocolPackageV1
    previous_package_sha256: Digest | None = None
    issued_at: datetime
    expires_at: datetime
    required_attestation: AttestationLevel = AttestationLevel.NONE
    update_sha256: Digest

    @field_validator("issued_at", "expires_at")
    @classmethod
    def aware_times(cls, value: datetime, info: Any) -> datetime:
        """Normalize package lifecycle times to UTC."""

        return aware_utc(value, info.field_name)

    @model_validator(mode="after")
    def validate_update(self) -> Self:
        """Require authenticated, linked, expiring package custody."""

        if self.package.signature is None:
            raise ValueError("edge package updates require a detached signature")
        if self.expires_at <= self.issued_at:
            raise ValueError("package update expiry must follow issue time")
        if self.release_sequence == 1 and self.previous_package_sha256 is not None:
            raise ValueError("first package update cannot name a predecessor")
        if self.release_sequence > 1 and self.previous_package_sha256 is None:
            raise ValueError("successor package update must name its predecessor")
        if self.update_sha256 != edge_package_update_digest(self):
            raise ValueError("edge package update digest is invalid")
        return self


class EdgeRuntimeStatus(FrozenModel):
    """Privacy-minimised local runtime status."""

    runtime_id: Identifier
    state: RuntimeState
    current_package_sha256: Digest | None
    pending_events: int
    acknowledged_events: int
    deleted_payloads: int
    head_event_sha256: Digest | None


def edge_package_update_digest(update: EdgePackageUpdate) -> str:
    """Return the canonical SHA-256 identity of a package update."""

    payload = update.model_dump(mode="json", by_alias=True, exclude={"update_sha256"})
    encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return hashlib.sha256(encoded.encode()).hexdigest()


__all__ = [
    "AttestationLevel",
    "BoundedText",
    "Digest",
    "DisclosureField",
    "EDGE_PACKAGE_UPDATE_SCHEMA_V1",
    "EdgeAttestation",
    "EdgePackageUpdate",
    "EdgeRuntimeStatus",
    "FrozenModel",
    "Identifier",
    "RuntimeEventKind",
    "RuntimeState",
    "aware_utc",
    "edge_package_update_digest",
]
