# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Catalogue Projection Contracts
"""Truthful read-only product projections over local programme metadata."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

CATALOGUE_PROJECTION_SCHEMA_V1: Literal["fluctara.catalogue-projection.v1"] = (
    "fluctara.catalogue-projection.v1"
)
Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[A-Za-z0-9][A-Za-z0-9._:/+-]*$"),
]
Digest = Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]
Currency = Annotated[str, Field(pattern=r"^[A-Z]{3}$")]
Locale = Annotated[str, Field(pattern=r"^[a-z]{2,3}(?:-[A-Z][a-z]{3})?(?:-[A-Z]{2})?$")]


class FrozenModel(BaseModel):
    """Closed immutable base for public catalogue records."""

    model_config = ConfigDict(extra="forbid", frozen=True, populate_by_name=True)


class CatalogueAvailability(StrEnum):
    """Truthful public availability derived from lifecycle and completeness."""

    AVAILABLE = "available"
    UNAVAILABLE_DRAFT = "unavailable_draft"
    UNAVAILABLE_PARTIAL = "unavailable_partial"
    WITHDRAWN = "withdrawn"
    SUPERSEDED = "superseded"


class PublicEvidenceState(StrEnum):
    """Claim-safe evidence projection that never implies qualification."""

    TECHNICAL_METADATA_ONLY = "technical_metadata_only"
    WELLNESS_NON_DIAGNOSTIC_UNQUALIFIED = "wellness_non_diagnostic_unqualified"
    INVESTIGATIONAL_UNQUALIFIED = "investigational_unqualified"


class PublicPriceState(StrEnum):
    """Public status of local commercial metadata."""

    ABSENT = "absent"
    EXPERIMENTAL_UNAPPROVED = "experimental_unapproved"


class PublicAssetVariant(FrozenModel):
    """Public-safe technical asset metadata without a delivery URL."""

    asset_id: Identifier
    role: Identifier
    media_type: str = Field(min_length=3, max_length=128)
    byte_length: Annotated[int, Field(ge=0)]
    codec: Identifier | None = None
    locale: Locale | None = None
    artifact_sha256: Digest


class PublicPrice(FrozenModel):
    """Non-personalized local price hypothesis with no provider effect."""

    state: PublicPriceState
    currency: Currency
    unit_amount_minor: Annotated[int, Field(ge=0)] | None = None
    tax_behaviour: Identifier | None = None
    assignment_basis: Literal["none", "catalogue_fixed_non_personalized"]
    owner_approved: Literal[False] = False
    local_only: Literal[True] = True
    provider_product_created: Literal[False] = False
    provider_price_created: Literal[False] = False


class PublicEligibility(FrozenModel):
    """Eligibility result with explicit fail-closed reasons."""

    eligible: bool
    reason_codes: tuple[Identifier, ...]


class ProductStructuredData(FrozenModel):
    """Schema.org Product metadata that deliberately excludes Offer fields."""

    context: Literal["https://schema.org"] = Field(alias="@context")
    type: Literal["Product"] = Field(alias="@type")
    sku: Identifier
    name: str = Field(min_length=1, max_length=256)
    description: str = Field(min_length=1, max_length=4096)


class ProductProjection(FrozenModel):
    """One exact programme/version public product projection."""

    programme_id: Identifier
    version: Identifier
    slug: str
    title: str
    name: str
    description: str
    requested_locale: Locale
    resolved_locale: Locale
    locale_fallback: bool
    compatibility: tuple[Identifier, ...]
    availability: CatalogueAvailability
    eligibility: PublicEligibility
    evidence_state: PublicEvidenceState
    evidence_qualified: Literal[False] = False
    app_unlock_state: Literal["not_configured"] = "not_configured"
    assets: tuple[PublicAssetVariant, ...]
    price: PublicPrice
    structured_data: ProductStructuredData
    source_content_sha256: Digest


class CollectionProjection(FrozenModel):
    """Latest ordered collection projection with partial-state disclosure."""

    collection_id: Identifier
    slug: str
    title: str
    revision: Annotated[int, Field(ge=1)]
    member_product_keys: tuple[Identifier, ...]
    availability: Literal["available", "unavailable_partial", "empty"]
    reason_codes: tuple[Identifier, ...]


class CatalogueProjection(FrozenModel):
    """Deterministic configured-owner read-only catalogue snapshot."""

    schema_id: Literal["fluctara.catalogue-projection.v1"] = CATALOGUE_PROJECTION_SCHEMA_V1
    policy_version: Identifier
    requested_locale: Locale
    requested_currency: Currency
    pricing_experiment_active: Literal[False] = False
    personalized_pricing: Literal[False] = False
    provider_mutation: Literal[False] = False
    source_catalogue_sha256: Digest
    products: tuple[ProductProjection, ...]
    collections: tuple[CollectionProjection, ...]
    projection_sha256: Digest
