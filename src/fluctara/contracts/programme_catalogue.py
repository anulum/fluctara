# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme Catalogue Contracts
"""Stable programme identity and immutable local catalogue records."""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Literal, Self

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PROGRAMME_CATALOGUE_SCHEMA_V1: Literal["fluctara.programme-catalogue.v1"] = (
    "fluctara.programme-catalogue.v1"
)

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/+-]*$"),
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Revision = Annotated[int, Field(ge=1)]
IdempotencyKey = Annotated[
    str,
    Field(min_length=8, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/+-]*$"),
]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
Locale = Annotated[str, Field(pattern=r"^[a-z]{2,3}(?:-[A-Z][a-z]{3})?(?:-[A-Z]{2})?$")]


class FrozenModel(BaseModel):
    """Closed immutable base for catalogue wire records."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class ProgrammeLifecycle(StrEnum):
    """Availability state of one exact immutable programme version."""

    DRAFT = "draft"
    ACTIVE = "active"
    WITHDRAWN = "withdrawn"
    SUPERSEDED = "superseded"


class EvidenceCeiling(StrEnum):
    """Maximum claim class supported by the catalogue metadata."""

    TECHNICAL_ONLY = "technical_only"
    WELLNESS_NON_DIAGNOSTIC = "wellness_non_diagnostic"
    INVESTIGATIONAL_RESEARCH = "investigational_research"


class AssetRole(StrEnum):
    """Technical role of one digest-addressed object."""

    SOURCE_MASTER = "source_master"
    ENCODED_VARIANT = "encoded_variant"
    ARTWORK = "artwork"
    DOCUMENT = "document"


class TaxBehaviour(StrEnum):
    """Whether local price metadata includes tax."""

    INCLUSIVE = "inclusive"
    EXCLUSIVE = "exclusive"
    NOT_APPLICABLE = "not_applicable"


class LocalSkuStatus(StrEnum):
    """Deliberately local-only commercial metadata state."""

    LOCAL_DRAFT = "local_draft"
    WITHDRAWN = "withdrawn"


def _aware(value: datetime, field_name: str) -> datetime:
    if value.tzinfo is None or value.utcoffset() is None:
        raise ValueError(f"{field_name} must include a UTC offset")
    return value.astimezone(UTC)


def _clean_text(value: str, field_name: str, *, maximum: int) -> str:
    cleaned = value.strip()
    if not cleaned or len(cleaned) > maximum:
        raise ValueError(f"{field_name} must contain 1 to {maximum} characters")
    return cleaned


def _ordered_unique(values: tuple[str, ...], field_name: str) -> tuple[str, ...]:
    if tuple(sorted(set(values))) != values:
        raise ValueError(f"{field_name} must be unique and ascending")
    return values


def canonical_programme_json(value: object) -> str:
    """Serialize one catalogue value deterministically."""

    payload = value.model_dump(mode="json") if isinstance(value, BaseModel) else value
    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
        default=_json_default,
    )


def _json_default(value: object) -> object:
    if isinstance(value, BaseModel):
        return value.model_dump(mode="json")
    if isinstance(value, datetime):
        return _aware(value, "timestamp").isoformat()
    raise TypeError(f"unsupported canonical catalogue value: {type(value).__name__}")


def programme_catalogue_digest(value: object) -> str:
    """Return the SHA-256 digest of a canonical catalogue value."""

    return hashlib.sha256(canonical_programme_json(value).encode()).hexdigest()


class ProgrammeCreate(FrozenModel):
    """Create one stable owner-scoped programme identity."""

    idempotency_key: IdempotencyKey
    programme_id: Identifier | None = None
    slug: Annotated[str, Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=96)]
    title: str = Field(min_length=1, max_length=256)

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        """Normalize and bound the stable programme title."""

        return _clean_text(value, "title", maximum=256)


class Programme(FrozenModel):
    """Stable identity whose revision advances as catalogue objects are added."""

    programme_id: Identifier
    slug: str
    title: str
    revision: Revision
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def aware_times(cls, value: datetime, info: object) -> datetime:
        """Normalize programme timestamps to UTC."""

        return _aware(value, getattr(info, "field_name", "timestamp"))


class ProgrammeVersionCreate(FrozenModel):
    """Append immutable content for one exact programme version."""

    idempotency_key: IdempotencyKey
    expected_revision: Revision
    version: Identifier
    name: str = Field(min_length=1, max_length=256)
    description: str = Field(min_length=1, max_length=4096)
    locales: tuple[Locale, ...] = Field(min_length=1, max_length=64)
    compatibility: tuple[Identifier, ...] = Field(default=(), max_length=128)
    evidence_ceiling: EvidenceCeiling
    supersedes_version: Identifier | None = None

    @field_validator("name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        """Normalize and bound the immutable version name."""

        return _clean_text(value, "name", maximum=256)

    @field_validator("description")
    @classmethod
    def clean_description(cls, value: str) -> str:
        """Normalize and bound the immutable version description."""

        return _clean_text(value, "description", maximum=4096)

    @field_validator("locales", "compatibility")
    @classmethod
    def sorted_sets(cls, values: tuple[str, ...], info: object) -> tuple[str, ...]:
        """Require deterministic unique locale and compatibility tuples."""

        return _ordered_unique(values, getattr(info, "field_name", "values"))

    @model_validator(mode="after")
    def cannot_supersede_self(self) -> Self:
        """Reject self-referential version ancestry."""

        if self.supersedes_version == self.version:
            raise ValueError("a programme version cannot supersede itself")
        return self


class ProgrammeVersion(FrozenModel):
    """Immutable version content joined to its latest append-only lifecycle state."""

    programme_id: Identifier
    version: Identifier
    name: str
    description: str
    locales: tuple[Locale, ...]
    compatibility: tuple[Identifier, ...]
    evidence_ceiling: EvidenceCeiling
    supersedes_version: Identifier | None = None
    content_sha256: Digest
    lifecycle: ProgrammeLifecycle
    state_revision: Revision
    superseded_by_version: Identifier | None = None
    created_at: datetime
    state_changed_at: datetime

    @field_validator("created_at", "state_changed_at")
    @classmethod
    def aware_times(cls, value: datetime, info: object) -> datetime:
        """Normalize version content and lifecycle timestamps to UTC."""

        return _aware(value, getattr(info, "field_name", "timestamp"))


class ProgrammeVersionTransition(FrozenModel):
    """Append one lifecycle state after an optimistic aggregate check."""

    idempotency_key: IdempotencyKey
    expected_revision: Revision
    target: ProgrammeLifecycle
    reason: str = Field(min_length=1, max_length=512)
    superseded_by_version: Identifier | None = None

    @field_validator("reason")
    @classmethod
    def clean_reason(cls, value: str) -> str:
        """Normalize and bound the lifecycle transition reason."""

        return _clean_text(value, "reason", maximum=512)

    @model_validator(mode="after")
    def supersession_reference_matches_target(self) -> Self:
        """Bind replacement identity exclusively to supersession transitions."""

        if self.target is ProgrammeLifecycle.SUPERSEDED:
            if self.superseded_by_version is None:
                raise ValueError("superseded transition requires superseded_by_version")
        elif self.superseded_by_version is not None:
            raise ValueError("superseded_by_version is only valid for superseded transition")
        return self


class ProgrammeAssetCreate(FrozenModel):
    """Attach one immutable technical object to an exact programme version."""

    idempotency_key: IdempotencyKey
    expected_revision: Revision
    asset_id: Identifier | None = None
    version: Identifier
    role: AssetRole
    artifact_sha256: Digest
    media_type: str = Field(min_length=3, max_length=128)
    byte_length: Annotated[int, Field(ge=0)]
    codec: Identifier | None = None
    locale: Locale | None = None

    @model_validator(mode="after")
    def enforce_technical_metadata(self) -> Self:
        """Keep source-master and encoded-variant metadata distinct."""

        if self.role is AssetRole.ENCODED_VARIANT and self.codec is None:
            raise ValueError("encoded variants require codec metadata")
        if self.role is AssetRole.SOURCE_MASTER and self.codec is not None:
            raise ValueError("source masters must not be described as encoded variants")
        return self


class ProgrammeAsset(FrozenModel):
    """Digest-addressed object distinct from programme identity and version content."""

    asset_id: Identifier
    programme_id: Identifier
    version: Identifier
    role: AssetRole
    artifact_sha256: Digest
    media_type: str
    byte_length: int
    codec: Identifier | None = None
    locale: Locale | None = None
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def aware_created_at(cls, value: datetime) -> datetime:
        """Normalize asset creation time to UTC."""

        return _aware(value, "created_at")


class ProgrammeSkuCreate(FrozenModel):
    """Create local price metadata without touching a payment provider."""

    idempotency_key: IdempotencyKey
    expected_revision: Revision
    sku_id: Identifier | None = None
    version: Identifier
    currency: Currency
    unit_amount_minor: Annotated[int, Field(ge=0, le=999_999_999)]
    tax_behaviour: TaxBehaviour


class ProgrammeSku(FrozenModel):
    """Local-only SKU metadata; never proof of provider-side product or price."""

    sku_id: Identifier
    programme_id: Identifier
    version: Identifier
    currency: Currency
    unit_amount_minor: int
    tax_behaviour: TaxBehaviour
    status: LocalSkuStatus = LocalSkuStatus.LOCAL_DRAFT
    local_only: Literal[True] = True
    provider_product_created: Literal[False] = False
    provider_price_created: Literal[False] = False
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def aware_created_at(cls, value: datetime) -> datetime:
        """Normalize local SKU creation time to UTC."""

        return _aware(value, "created_at")


class CollectionMember(FrozenModel):
    """Ordered reference to one exact programme/version identity."""

    position: Annotated[int, Field(ge=1)]
    programme_id: Identifier
    version: Identifier


class ProgrammeCollectionCreate(FrozenModel):
    """Create stable owner-scoped collection identity."""

    idempotency_key: IdempotencyKey
    collection_id: Identifier | None = None
    slug: Annotated[str, Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", max_length=96)]
    title: str = Field(min_length=1, max_length=256)

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        """Normalize and bound the stable collection title."""

        return _clean_text(value, "title", maximum=256)


class CollectionMembersReplace(FrozenModel):
    """Append a complete ordered membership revision."""

    idempotency_key: IdempotencyKey
    expected_revision: Revision
    members: tuple[CollectionMember, ...] = Field(default=(), max_length=512)

    @field_validator("members")
    @classmethod
    def consecutive_unique_members(
        cls, values: tuple[CollectionMember, ...]
    ) -> tuple[CollectionMember, ...]:
        """Require consecutive positions and unique exact-version members."""

        positions = tuple(member.position for member in values)
        if positions != tuple(range(1, len(values) + 1)):
            raise ValueError("collection positions must be consecutive from one")
        identities = tuple((member.programme_id, member.version) for member in values)
        if len(set(identities)) != len(identities):
            raise ValueError("collection members must be unique exact versions")
        return values


class ProgrammeCollection(FrozenModel):
    """Stable collection joined to its latest append-only membership revision."""

    collection_id: Identifier
    slug: str
    title: str
    revision: Revision
    members: tuple[CollectionMember, ...]
    members_sha256: Digest
    created_at: datetime
    updated_at: datetime

    @field_validator("created_at", "updated_at")
    @classmethod
    def aware_times(cls, value: datetime, info: object) -> datetime:
        """Normalize collection timestamps to UTC."""

        return _aware(value, getattr(info, "field_name", "timestamp"))


class ProgrammeAuditEvent(FrozenModel):
    """Append-only hash-chained mutation record."""

    sequence: Revision
    event_id: Identifier
    operator_id: Identifier
    action: Identifier
    entity_kind: Identifier
    entity_id: Identifier
    idempotency_key: IdempotencyKey
    resulting_revision: Revision
    occurred_at: datetime
    previous_event_sha256: Digest | None = None
    event_sha256: Digest

    @field_validator("occurred_at")
    @classmethod
    def aware_occurred_at(cls, value: datetime) -> datetime:
        """Normalize audit event time to UTC."""

        return _aware(value, "occurred_at")


class ProgrammeCatalogueExport(FrozenModel):
    """Deterministic owner-scoped local catalogue snapshot."""

    schema_id: Literal["fluctara.programme-catalogue.v1"] = PROGRAMME_CATALOGUE_SCHEMA_V1
    programmes: tuple[Programme, ...]
    versions: tuple[ProgrammeVersion, ...]
    assets: tuple[ProgrammeAsset, ...]
    skus: tuple[ProgrammeSku, ...]
    collections: tuple[ProgrammeCollection, ...]
    audit: tuple[ProgrammeAuditEvent, ...]
    catalogue_sha256: Digest
