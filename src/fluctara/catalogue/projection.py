# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Catalogue Projection
"""Source-bound public projections with deterministic cache invalidation."""

from __future__ import annotations

import threading
from collections import OrderedDict
from typing import Literal

from fluctara.contracts.catalogue_projection import (
    CatalogueAvailability,
    CatalogueProjection,
    CollectionProjection,
    ProductProjection,
    ProductStructuredData,
    PublicAssetVariant,
    PublicEligibility,
    PublicEvidenceState,
    PublicPrice,
    PublicPriceState,
)
from fluctara.contracts.programme_catalogue import (
    AssetRole,
    EvidenceCeiling,
    LocalSkuStatus,
    ProgrammeCatalogueExport,
    ProgrammeCollection,
    ProgrammeLifecycle,
    ProgrammeSku,
    programme_catalogue_digest,
)
from fluctara.programmes.store import ProgrammeStore

_EVIDENCE = {
    EvidenceCeiling.TECHNICAL_ONLY: PublicEvidenceState.TECHNICAL_METADATA_ONLY,
    EvidenceCeiling.WELLNESS_NON_DIAGNOSTIC: (
        PublicEvidenceState.WELLNESS_NON_DIAGNOSTIC_UNQUALIFIED
    ),
    EvidenceCeiling.INVESTIGATIONAL_RESEARCH: PublicEvidenceState.INVESTIGATIONAL_UNQUALIFIED,
}
_DELIVERABLE_ROLES = frozenset({AssetRole.SOURCE_MASTER, AssetRole.ENCODED_VARIANT})
_CACHE_LIMIT = 128


class CatalogueProjector:
    """Project one configured owner's complete local catalogue deterministically."""

    _cache: OrderedDict[tuple[str, str, str, str], CatalogueProjection] = OrderedDict()
    _lock = threading.RLock()

    def __init__(self, store: ProgrammeStore, *, policy_version: str = "non-fielding-v1") -> None:
        """Bind the programme catalogue to the projection policy."""
        self._store = store
        self._policy_version = policy_version

    def project(self, owner_id: str, locale: str, currency: str) -> CatalogueProjection:
        """Return a source-digest-bound projection or its exact cached value."""
        source = self._store.export_catalogue(owner_id)
        key = (source.catalogue_sha256, locale, currency, self._policy_version)
        with self._lock:
            cached = self._cache.get(key)
            if cached is not None:
                self._cache.move_to_end(key)
                return cached
            projection = self._build(source, locale, currency)
            self._cache[key] = projection
            if len(self._cache) > _CACHE_LIMIT:
                self._cache.popitem(last=False)
            return projection

    def _build(
        self,
        source: ProgrammeCatalogueExport,
        locale: str,
        currency: str,
    ) -> CatalogueProjection:
        programmes = {item.programme_id: item for item in source.programmes}
        assets_by_version: dict[tuple[str, str], list[PublicAssetVariant]] = {}
        deliverable_versions: set[tuple[str, str]] = set()
        for asset in source.assets:
            asset_key = (asset.programme_id, asset.version)
            if asset.role in _DELIVERABLE_ROLES:
                deliverable_versions.add(asset_key)
            assets_by_version.setdefault(asset_key, []).append(
                PublicAssetVariant(
                    asset_id=asset.asset_id,
                    role=asset.role.value,
                    media_type=asset.media_type,
                    byte_length=asset.byte_length,
                    codec=asset.codec,
                    locale=asset.locale,
                    artifact_sha256=asset.artifact_sha256,
                )
            )
        skus_by_version: dict[tuple[str, str], list[ProgrammeSku]] = {}
        for sku in source.skus:
            if sku.currency == currency and sku.status is LocalSkuStatus.LOCAL_DRAFT:
                skus_by_version.setdefault((sku.programme_id, sku.version), []).append(sku)
        products: list[ProductProjection] = []
        for version in source.versions:
            programme = programmes[version.programme_id]
            key = (version.programme_id, version.version)
            assets = tuple(sorted(assets_by_version.get(key, []), key=lambda item: item.asset_id))
            has_deliverable = key in deliverable_versions
            reasons: list[str] = []
            if version.lifecycle is not ProgrammeLifecycle.ACTIVE:
                reasons.append(f"lifecycle.{version.lifecycle.value}")
            if not has_deliverable:
                reasons.append("assets.deliverable_missing")
            availability = self._availability(version.lifecycle, has_deliverable)
            resolved_locale = locale if locale in version.locales else version.locales[0]
            sku_options = sorted(skus_by_version.get(key, []), key=lambda item: item.sku_id)
            price = self._price(currency, sku_options[0] if sku_options else None)
            structured = ProductStructuredData.model_validate(
                {
                    "@context": "https://schema.org",
                    "@type": "Product",
                    "sku": f"{version.programme_id}:{version.version}",
                    "name": version.name,
                    "description": version.description,
                }
            )
            products.append(
                ProductProjection(
                    programme_id=version.programme_id,
                    version=version.version,
                    slug=programme.slug,
                    title=programme.title,
                    name=version.name,
                    description=version.description,
                    requested_locale=locale,
                    resolved_locale=resolved_locale,
                    locale_fallback=resolved_locale != locale,
                    compatibility=version.compatibility,
                    availability=availability,
                    eligibility=PublicEligibility(
                        eligible=not reasons,
                        reason_codes=tuple(reasons),
                    ),
                    evidence_state=_EVIDENCE[version.evidence_ceiling],
                    assets=assets,
                    price=price,
                    structured_data=structured,
                    source_content_sha256=version.content_sha256,
                )
            )
        products.sort(key=lambda item: (item.programme_id, item.version))
        product_by_key = {f"{item.programme_id}:{item.version}": item for item in products}
        collections = tuple(self._collection(item, product_by_key) for item in source.collections)
        payload = {
            "schema_id": "fluctara.catalogue-projection.v1",
            "policy_version": self._policy_version,
            "requested_locale": locale,
            "requested_currency": currency,
            "pricing_experiment_active": False,
            "personalized_pricing": False,
            "provider_mutation": False,
            "source_catalogue_sha256": source.catalogue_sha256,
            "products": products,
            "collections": collections,
        }
        return CatalogueProjection(
            policy_version=self._policy_version,
            requested_locale=locale,
            requested_currency=currency,
            source_catalogue_sha256=source.catalogue_sha256,
            products=tuple(products),
            collections=collections,
            projection_sha256=programme_catalogue_digest(payload),
        )

    @staticmethod
    def _availability(
        lifecycle: ProgrammeLifecycle,
        has_assets: bool,
    ) -> CatalogueAvailability:
        if lifecycle is ProgrammeLifecycle.WITHDRAWN:
            return CatalogueAvailability.WITHDRAWN
        if lifecycle is ProgrammeLifecycle.SUPERSEDED:
            return CatalogueAvailability.SUPERSEDED
        if lifecycle is ProgrammeLifecycle.DRAFT:
            return CatalogueAvailability.UNAVAILABLE_DRAFT
        if not has_assets:
            return CatalogueAvailability.UNAVAILABLE_PARTIAL
        return CatalogueAvailability.AVAILABLE

    @staticmethod
    def _price(currency: str, sku: ProgrammeSku | None) -> PublicPrice:
        if sku is None:
            return PublicPrice(
                state=PublicPriceState.ABSENT,
                currency=currency,
                assignment_basis="none",
            )
        return PublicPrice(
            state=PublicPriceState.EXPERIMENTAL_UNAPPROVED,
            currency=currency,
            unit_amount_minor=sku.unit_amount_minor,
            tax_behaviour=sku.tax_behaviour.value,
            assignment_basis="catalogue_fixed_non_personalized",
        )

    @staticmethod
    def _collection(
        item: ProgrammeCollection,
        products: dict[str, ProductProjection],
    ) -> CollectionProjection:
        keys = tuple(f"{member.programme_id}:{member.version}" for member in item.members)
        missing = tuple(key for key in keys if key not in products)
        unavailable = tuple(
            key
            for key in keys
            if key in products and products[key].availability is not CatalogueAvailability.AVAILABLE
        )
        reasons = tuple(
            sorted(
                {
                    *("member.missing" for _ in missing),
                    *("member.unavailable" for _ in unavailable),
                }
            )
        )
        availability: Literal["available", "unavailable_partial", "empty"] = (
            "empty" if not keys else "unavailable_partial" if reasons else "available"
        )
        return CollectionProjection(
            collection_id=item.collection_id,
            slug=item.slug,
            title=item.title,
            revision=item.revision,
            member_product_keys=keys,
            availability=availability,
            reason_codes=reasons,
        )
