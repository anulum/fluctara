# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Claim Lifecycle Contracts
"""Strict versioned records for evidence claims and accountable review."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from fluctara.utc_instants import utc_instant

CLAIM_LIFECYCLE_SCHEMA_V1 = "fluctara.claim-lifecycle.v1"

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[^\x00-\x1f\x7f-\x9f]+$"),
]
Statement = Annotated[
    str,
    Field(min_length=1, max_length=2_000, pattern=r"^[^\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]+$"),
]
Digest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
IntegrityMac = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class ClaimEvidenceStage(StrEnum):
    """Ordered evidence maturity without implied clinical authority."""

    CULTURAL = "cultural"
    SPECULATIVE = "speculative"
    EXPLORATORY = "exploratory"
    MEASURED = "measured"
    ANALYSED = "analysed"
    REPLICATED = "replicated"
    PRODUCT_SUPPORTED = "product_supported"


class ClaimOrigin(StrEnum):
    """Immutable origin class used by the promotion firewall."""

    CULTURAL_RECORD = "cultural_record"
    EXPERIMENTAL_LAB = "experimental_lab"
    EVIDENCE_REVIEW = "evidence_review"


class ClaimIntendedUse(StrEnum):
    """Declared downstream use of a statement."""

    CULTURAL_CONTEXT = "cultural_context"
    EXPLORATORY_HYPOTHESIS = "exploratory_hypothesis"
    EVIDENCE_STATEMENT = "evidence_statement"
    PRODUCT_CLAIM = "product_claim"
    HEALTH_RECOMMENDATION = "health_recommendation"


class ClaimDisposition(StrEnum):
    """Administrative state kept separate from evidence maturity."""

    ACTIVE = "active"
    REVOKED = "revoked"


class ClaimAction(StrEnum):
    """Append-only lifecycle action."""

    SUBMIT = "submit"
    PROMOTE = "promote"
    CORRECT = "correct"
    REVOKE = "revoke"


class ReviewerKind(StrEnum):
    """Actor category recorded for a promotion decision."""

    ACCOUNTABLE_HUMAN = "accountable_human"
    AUTOMATED_SYSTEM = "automated_system"


class StrictModel(BaseModel):
    """Closed immutable claim contract."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class ClaimSourceReference(StrictModel):
    """Exact version of the record from which a claim originated."""

    source_id: Identifier
    source_version: Identifier
    source_sha256: Digest


class ClaimEvidenceReference(StrictModel):
    """Exact Evidence Graph revision reviewed for one lifecycle action."""

    graph_id: Identifier
    graph_revision: Annotated[int, Field(ge=1, le=2**31 - 1)]
    graph_sha256: Digest


class ClaimSubmission(StrictModel):
    """Owner-authored initial claim content."""

    idempotency_key: Identifier
    statement: Statement
    origin: ClaimOrigin
    intended_use: ClaimIntendedUse
    stage: ClaimEvidenceStage
    source: ClaimSourceReference
    evidence: tuple[ClaimEvidenceReference, ...] = Field(min_length=1, max_length=32)
    expires_at: datetime

    @field_validator("statement")
    @classmethod
    def normalize_statement(cls, value: str) -> str:
        """Reject hidden leading or trailing whitespace."""

        if value != value.strip():
            raise ValueError("statement must be normalized")
        return value

    @field_validator("expires_at")
    @classmethod
    def normalize_expiry(cls, value: datetime) -> datetime:
        """Require and normalize an aware expiry."""

        return utc_instant(value, "expires_at must include a UTC offset")

    @model_validator(mode="after")
    def stable_evidence(self) -> Self:
        """Require deterministic unique Evidence Graph references."""

        keys = tuple((item.graph_id, item.graph_revision) for item in self.evidence)
        if keys != tuple(sorted(set(keys))):
            raise ValueError("evidence references must be unique and ascending")
        return self


class ClaimPromotion(StrictModel):
    """Accountable review request for one adjacent upward transition."""

    expected_revision: Annotated[int, Field(ge=1, le=2**31 - 1)]
    target_stage: ClaimEvidenceStage
    evidence: tuple[ClaimEvidenceReference, ...] = Field(min_length=1, max_length=32)
    reason: Annotated[str, Field(min_length=1, max_length=1_000)]
    expires_at: datetime
    reviewer_kind: ReviewerKind

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        """Reject ambiguous whitespace-only review reasons."""

        if value != value.strip():
            raise ValueError("reason must be normalized")
        return value

    @field_validator("expires_at")
    @classmethod
    def normalize_expiry(cls, value: datetime) -> datetime:
        """Require and normalize an aware expiry."""

        return utc_instant(value, "expires_at must include a UTC offset")


class ClaimCorrection(StrictModel):
    """Owner-authored corrected statement and exact replacement evidence."""

    expected_revision: Annotated[int, Field(ge=1, le=2**31 - 1)]
    statement: Statement
    intended_use: ClaimIntendedUse
    evidence: tuple[ClaimEvidenceReference, ...] = Field(min_length=1, max_length=32)
    reason: Annotated[str, Field(min_length=1, max_length=1_000)]
    expires_at: datetime

    @field_validator("statement", "reason")
    @classmethod
    def normalize_text(cls, value: str) -> str:
        """Require normalized correction text."""

        if value != value.strip():
            raise ValueError("correction text must be normalized")
        return value

    @field_validator("expires_at")
    @classmethod
    def normalize_expiry(cls, value: datetime) -> datetime:
        """Require and normalize an aware expiry."""

        return utc_instant(value, "expires_at must include a UTC offset")


class ClaimRevocation(StrictModel):
    """Exact owner request to terminate a claim."""

    expected_revision: Annotated[int, Field(ge=1, le=2**31 - 1)]
    reason: Annotated[str, Field(min_length=1, max_length=1_000)]

    @field_validator("reason")
    @classmethod
    def normalize_reason(cls, value: str) -> str:
        """Require normalized revocation text."""

        if value != value.strip():
            raise ValueError("reason must be normalized")
        return value


class ClaimLifecycleRevision(StrictModel):
    """One authenticated immutable claim lifecycle revision."""

    schema_id: Literal["fluctara.claim-lifecycle.v1"] = Field(
        default="fluctara.claim-lifecycle.v1",
        alias="schema",
    )
    claim_id: Identifier
    revision: Annotated[int, Field(ge=1, le=2**31 - 1)]
    owner_id: Identifier
    statement: Statement
    origin: ClaimOrigin
    intended_use: ClaimIntendedUse
    stage: ClaimEvidenceStage
    disposition: ClaimDisposition
    source: ClaimSourceReference
    evidence: tuple[ClaimEvidenceReference, ...]
    expires_at: datetime
    recorded_at: datetime
    action: ClaimAction
    reason: str | None = None
    reviewer_id: Identifier | None = None
    reviewer_kind: ReviewerKind | None = None
    previous_record_sha256: Digest | None = None
    record_sha256: Digest
    integrity_mac: IntegrityMac

    @field_validator("expires_at", "recorded_at")
    @classmethod
    def normalize_time(cls, value: datetime) -> datetime:
        """Require canonical aware timestamps."""

        return utc_instant(value, "claim timestamps must include a UTC offset")

    @model_validator(mode="after")
    def validate_lineage_and_actor(self) -> Self:
        """Bind first/replacement lineage and promotion reviewer fields."""

        if (self.revision == 1) != (self.previous_record_sha256 is None):
            raise ValueError("claim revision lineage is inconsistent")
        reviewer_fields = self.reviewer_id is not None or self.reviewer_kind is not None
        if self.action is ClaimAction.PROMOTE:
            if not (self.reviewer_id and self.reviewer_kind):
                raise ValueError("promotion requires reviewer identity and kind")
        elif reviewer_fields:
            raise ValueError("reviewer fields are reserved for promotion")
        if self.action is ClaimAction.SUBMIT:
            if self.revision != 1 or self.reason is not None:
                raise ValueError("submission must be the reason-free first revision")
        elif not self.reason:
            raise ValueError("lifecycle changes require a reason")
        return self

    @property
    def expired(self) -> bool:
        """Return whether the claim is expired at the current UTC time."""

        return self.expires_at <= datetime.now(UTC)


class ClaimPage(StrictModel):
    """Bounded latest-claim page."""

    items: tuple[ClaimLifecycleRevision, ...]


class ClaimEvidenceDisclosure(StrictModel):
    """Read-only projection binding one claim head to its reviewed shared evidence class."""

    claim_id: Identifier
    revision: Annotated[int, Field(ge=1, le=2**31 - 1)]
    origin: ClaimOrigin
    stage: ClaimEvidenceStage
    disposition: ClaimDisposition
    expired: bool
    active_for_disclosure: bool
    evidence_class: Annotated[str, Field(min_length=1, max_length=64)]
    evidence_label: Annotated[str, Field(min_length=1, max_length=128)]
    source: ClaimSourceReference
    evidence: tuple[ClaimEvidenceReference, ...]
    expires_at: datetime


class ClaimEvidenceDisclosurePage(StrictModel):
    """Bounded page of reviewed claim evidence disclosures."""

    schema_id: Literal["fluctara.claim-disclosures.v1"] = Field(
        default="fluctara.claim-disclosures.v1",
        alias="schema",
    )
    items: tuple[ClaimEvidenceDisclosure, ...]
    truncated: bool = False


def claim_record_digest(body: dict[str, Any]) -> str:
    """Return the SHA-256 digest of a canonical revision body."""

    payload = json.dumps(
        body,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=_json_default,
    ).encode("utf-8")
    return f"sha256:{hashlib.sha256(payload).hexdigest()}"


def _json_default(value: object) -> object:
    if isinstance(value, datetime):
        if value.tzinfo is None or value.utcoffset() is None:
            raise TypeError("canonical claim timestamps must be aware")
        return value.astimezone(UTC).isoformat().replace("+00:00", "Z")
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json", by_alias=True)
    raise TypeError(f"unsupported canonical claim value: {type(value).__name__}")


__all__ = [
    "CLAIM_LIFECYCLE_SCHEMA_V1",
    "ClaimAction",
    "ClaimCorrection",
    "ClaimDisposition",
    "ClaimEvidenceDisclosure",
    "ClaimEvidenceDisclosurePage",
    "ClaimEvidenceReference",
    "ClaimEvidenceStage",
    "ClaimIntendedUse",
    "ClaimLifecycleRevision",
    "ClaimOrigin",
    "ClaimPage",
    "ClaimPromotion",
    "ClaimRevocation",
    "ClaimSourceReference",
    "ClaimSubmission",
    "ReviewerKind",
    "claim_record_digest",
]
