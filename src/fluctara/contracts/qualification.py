# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Qualification Registry Contracts
"""Versioned qualification claims and immutable evidence provenance."""

from __future__ import annotations

import base64
import hashlib
import json
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal, Self

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    field_validator,
    model_validator,
)

QUALIFICATION_CLAIM_SCHEMA_V1 = "fluctara.qualification-claim.v1"
QUALIFICATION_AUDIT_SCHEMA_V1 = "fluctara.qualification-audit.v1"


def _visible_version(value: str) -> str:
    """Refuse a version that is only whitespace.

    The Rust contract trims each target version and refuses an empty result as an
    incomplete tuple; accepting it here would store a claim that runtime refuses.
    """
    if not value.strip():
        raise ValueError("version must contain a non-whitespace character")
    return value


Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/+-]*$"),
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
VersionString = Annotated[
    str,
    Field(min_length=1, max_length=128),
    AfterValidator(_visible_version),
]


class FrozenModel(BaseModel):
    """Closed immutable base for qualification wire records."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class QualificationStatus(StrEnum):
    """Lifecycle status of one exact qualification tuple."""

    DRAFT = "draft"
    UNDER_REVIEW = "under_review"
    QUALIFIED = "qualified"
    LIMITED = "limited"
    SUSPENDED = "suspended"
    REJECTED = "rejected"
    REVOKED = "revoked"
    EXPIRED = "expired"


class EvidenceKind(StrEnum):
    """Purpose of one retained evidence artifact."""

    CALIBRATION = "calibration"
    DATASET = "dataset"
    VERIFICATION = "verification"
    VALIDATION = "validation"
    NEGATIVE_RESULT = "negative_result"
    ADVERSE_EVENT = "adverse_event"
    CORRECTIVE_ACTION = "corrective_action"


class EvidenceResult(StrEnum):
    """Direction of an evidence result."""

    POSITIVE = "positive"
    NEGATIVE = "negative"
    INCONCLUSIVE = "inconclusive"


class AdverseSeverity(StrEnum):
    """Bounded severity vocabulary inherited from the safety policy."""

    UNSPECIFIED = "unspecified"
    MILD = "mild"
    MODERATE = "moderate"
    SEVERE = "severe"
    URGENT_HELP_SUGGESTED = "urgent_help_suggested"


def _aware(value: datetime, field_name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must include a UTC offset")
    return value.astimezone(UTC)


class DetachedSignature(FrozenModel):
    """Verifiable Ed25519 signature over one SHA-256 artifact digest."""

    algorithm: Literal["ed25519"] = "ed25519"
    key_id: Identifier
    public_key_b64: str = Field(min_length=44, max_length=44)
    signature_b64: str = Field(min_length=88, max_length=88)
    signed_sha256: Digest

    @model_validator(mode="after")
    def verify_signature(self) -> Self:
        """Reject malformed keys and signatures that do not authenticate the digest."""

        try:
            public_key = base64.b64decode(self.public_key_b64, validate=True)
            signature = base64.b64decode(self.signature_b64, validate=True)
            if len(public_key) != 32 or len(signature) != 64:
                raise ValueError("Ed25519 key/signature lengths are invalid")
            Ed25519PublicKey.from_public_bytes(public_key).verify(
                signature,
                bytes.fromhex(self.signed_sha256),
            )
        except (InvalidSignature, ValueError) as exc:
            raise ValueError("detached Ed25519 signature is invalid") from exc
        return self


class QualificationTarget(FrozenModel):
    """Exact hardware, software, site, protocol and signal/output tuple."""

    device_id: Identifier
    firmware_version: VersionString
    operating_system: Identifier
    operating_system_version: VersionString
    application_id: Identifier
    application_version: VersionString
    site_ids: tuple[Identifier, ...] = Field(min_length=1, max_length=32)
    protocol_id: Identifier
    protocol_version: VersionString
    measure_ids: tuple[Identifier, ...] = Field(default=(), max_length=128)
    actuator_ids: tuple[Identifier, ...] = Field(default=(), max_length=128)

    @field_validator("site_ids", "measure_ids", "actuator_ids")
    @classmethod
    def unique_sorted(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        """Make tuple identity deterministic and reject duplicate members."""

        if tuple(sorted(set(values))) != values:
            raise ValueError("target identifier tuples must be unique and ascending")
        return values

    @model_validator(mode="after")
    def require_signal_or_output(self) -> Self:
        """Require the tuple to qualify at least one measure or actuator."""

        if not self.measure_ids and not self.actuator_ids:
            raise ValueError("qualification target needs a measure or actuator")
        return self


class QualificationEvidence(FrozenModel):
    """One immutable positive, negative, adverse or corrective artifact."""

    evidence_id: Identifier
    kind: EvidenceKind
    result: EvidenceResult
    artifact_sha256: Digest
    observed_at: datetime
    expires_at: datetime | None = None
    dataset_id: Identifier | None = None
    calibration_id: Identifier | None = None
    severity: AdverseSeverity | None = None
    resolves_evidence_ids: tuple[Identifier, ...] = Field(default=(), max_length=128)
    signature: DetachedSignature | None = None
    source_uri: str | None = Field(default=None, min_length=1, max_length=2048)
    notes: str | None = Field(default=None, min_length=1, max_length=2048)

    @field_validator("observed_at")
    @classmethod
    def aware_observed_at(cls, value: datetime) -> datetime:
        """Require an aware UTC observation timestamp."""
        return _aware(value, "observed_at")

    @field_validator("expires_at")
    @classmethod
    def aware_expires_at(cls, value: datetime | None) -> datetime | None:
        """Require an aware UTC expiry timestamp."""
        return _aware(value, "expires_at") if value is not None else None

    @field_validator("resolves_evidence_ids")
    @classmethod
    def unique_resolutions(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        """Require unique evidence identifiers resolved by corrective evidence."""
        if tuple(sorted(set(values))) != values:
            raise ValueError("resolves_evidence_ids must be unique and ascending")
        return values

    @model_validator(mode="after")
    def validate_evidence_semantics(self) -> Self:
        """Enforce adverse, corrective, expiry and signature invariants."""

        if self.expires_at is not None and self.expires_at <= self.observed_at:
            raise ValueError("evidence expires_at must follow observed_at")
        if self.signature is not None and self.signature.signed_sha256 != self.artifact_sha256:
            raise ValueError("signature digest must match artifact_sha256")
        if self.evidence_id in self.resolves_evidence_ids:
            raise ValueError("evidence cannot resolve itself")
        if self.kind is EvidenceKind.ADVERSE_EVENT:
            if self.result is not EvidenceResult.NEGATIVE or self.severity is None:
                raise ValueError("adverse evidence requires negative result and severity")
        elif self.severity is not None:
            raise ValueError("severity is only valid for adverse evidence")
        if self.kind is EvidenceKind.CORRECTIVE_ACTION:
            if self.result is not EvidenceResult.POSITIVE or not self.resolves_evidence_ids:
                raise ValueError("corrective action requires positive result and resolved evidence")
        elif self.resolves_evidence_ids:
            raise ValueError("only corrective action evidence may resolve prior evidence")
        return self


class QualificationClaimCreate(FrozenModel):
    """Create the immutable first draft version of a qualification claim."""

    qualification_id: Identifier | None = None
    target: QualificationTarget
    evidence: tuple[QualificationEvidence, ...] = Field(default=(), max_length=512)
    limitations: tuple[str, ...] = Field(default=(), max_length=128)
    expires_at: datetime | None = None

    @field_validator("limitations")
    @classmethod
    def clean_limitations(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        """Normalize and validate qualification limitation text."""
        cleaned = tuple(value.strip() for value in values)
        if any(not value or len(value) > 512 for value in cleaned):
            raise ValueError("limitations must contain 1 to 512 characters")
        if tuple(sorted(set(cleaned))) != cleaned:
            raise ValueError("limitations must be unique and ascending")
        return cleaned

    @field_validator("expires_at")
    @classmethod
    def aware_expiry(cls, value: datetime | None) -> datetime | None:
        """Require an aware UTC qualification expiry."""
        return _aware(value, "expires_at") if value is not None else None

    @model_validator(mode="after")
    def unique_evidence(self) -> Self:
        """Require unique evidence entries in a qualification mutation."""
        ids = [item.evidence_id for item in self.evidence]
        if len(ids) != len(set(ids)):
            raise ValueError("evidence ids must be unique")
        return self


class QualificationEvidenceAppend(FrozenModel):
    """Append evidence by creating a new immutable claim version."""

    expected_version: Annotated[int, Field(ge=1)]
    evidence: tuple[QualificationEvidence, ...] = Field(min_length=1, max_length=512)
    limitations: tuple[str, ...] | None = None
    expires_at: datetime | None = None

    @field_validator("expires_at")
    @classmethod
    def aware_expiry(cls, value: datetime | None) -> datetime | None:
        """Require an aware UTC qualification expiry."""
        return _aware(value, "expires_at") if value is not None else None

    @model_validator(mode="after")
    def unique_evidence(self) -> Self:
        """Require unique evidence entries in a qualification mutation."""
        ids = [item.evidence_id for item in self.evidence]
        if len(ids) != len(set(ids)):
            raise ValueError("appended evidence ids must be unique")
        if self.limitations is not None:
            cleaned = tuple(value.strip() for value in self.limitations)
            if any(not value or len(value) > 512 for value in cleaned):
                raise ValueError("limitations must contain 1 to 512 characters")
            if tuple(sorted(set(cleaned))) != cleaned:
                raise ValueError("limitations must be unique and ascending")
        return self


class QualificationTransitionRequest(FrozenModel):
    """Request one evidence-bound status transition."""

    expected_version: Annotated[int, Field(ge=1)]
    target_status: QualificationStatus
    reason_code: Identifier
    evidence_ids: tuple[Identifier, ...] = Field(default=(), max_length=512)

    @field_validator("evidence_ids")
    @classmethod
    def unique_evidence_ids(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        """Require unique evidence identifiers in a qualification claim."""
        if tuple(sorted(set(values))) != values:
            raise ValueError("evidence_ids must be unique and ascending")
        return values


class QualificationClaim(FrozenModel):
    """One immutable version of an owner-scoped qualification claim."""

    schema_id: Literal["fluctara.qualification-claim.v1"] = Field(
        default="fluctara.qualification-claim.v1",
        alias="schema",
    )
    qualification_id: Identifier
    version: Annotated[int, Field(ge=1)]
    target: QualificationTarget
    status: QualificationStatus
    evidence: tuple[QualificationEvidence, ...] = Field(default=(), max_length=512)
    limitations: tuple[str, ...] = Field(default=(), max_length=128)
    expires_at: datetime | None = None
    created_at: datetime
    operator_id: Identifier
    previous_claim_sha256: Digest | None = None
    claim_sha256: Digest

    @field_validator("expires_at", "created_at")
    @classmethod
    def aware_timestamps(cls, value: datetime | None) -> datetime | None:
        """Validate qualification claim timestamps and ordering."""
        return _aware(value, "timestamp") if value is not None else None

    def verify_hash(self) -> bool:
        """Return whether the stored digest authenticates the canonical claim."""

        return self.claim_sha256 == qualification_claim_digest(
            qualification_id=self.qualification_id,
            version=self.version,
            target=self.target,
            status=self.status,
            evidence=self.evidence,
            limitations=self.limitations,
            expires_at=self.expires_at,
            created_at=self.created_at,
            operator_id=self.operator_id,
            previous_claim_sha256=self.previous_claim_sha256,
        )


class QualificationAuditEvent(FrozenModel):
    """Append-only hash-chained operator audit event."""

    schema_id: Literal["fluctara.qualification-audit.v1"] = Field(
        default="fluctara.qualification-audit.v1",
        alias="schema",
    )
    event_id: Identifier
    qualification_id: Identifier
    claim_version: Annotated[int, Field(ge=1)]
    operator_id: Identifier
    action: Identifier
    from_status: QualificationStatus | None = None
    to_status: QualificationStatus
    reason_code: Identifier
    evidence_ids: tuple[Identifier, ...] = Field(default=(), max_length=512)
    occurred_at: datetime
    previous_event_sha256: Digest | None = None
    event_sha256: Digest

    @field_validator("occurred_at")
    @classmethod
    def aware_occurred_at(cls, value: datetime) -> datetime:
        """Require an aware UTC evidence timestamp."""
        return _aware(value, "occurred_at")


def _json_bytes(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()


def qualification_target_digest(target: QualificationTarget) -> str:
    """Return the canonical SHA-256 identity of an exact target tuple."""

    return hashlib.sha256(_json_bytes(target.model_dump(mode="json"))).hexdigest()


def qualification_claim_digest(
    *,
    qualification_id: str,
    version: int,
    target: QualificationTarget,
    status: QualificationStatus,
    evidence: tuple[QualificationEvidence, ...],
    limitations: tuple[str, ...],
    expires_at: datetime | None,
    created_at: datetime,
    operator_id: str,
    previous_claim_sha256: str | None,
) -> str:
    """Hash every immutable claim field except the digest itself."""

    payload = {
        "schema": QUALIFICATION_CLAIM_SCHEMA_V1,
        "qualification_id": qualification_id,
        "version": version,
        "target": target.model_dump(mode="json"),
        "status": status.value,
        "evidence": [item.model_dump(mode="json") for item in evidence],
        "limitations": list(limitations),
        "expires_at": expires_at,
        "created_at": created_at,
        "operator_id": operator_id,
        "previous_claim_sha256": previous_claim_sha256,
    }
    return hashlib.sha256(_json_bytes(payload)).hexdigest()


def canonical_qualification_json(claim: QualificationClaim) -> str:
    """Serialize one verified claim in deterministic wire form."""

    if not claim.verify_hash():
        raise ValueError("qualification claim digest mismatch")
    return json.dumps(
        claim.model_dump(mode="json", by_alias=True),
        sort_keys=True,
        separators=(",", ":"),
    )
