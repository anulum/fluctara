# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Catalogue Projection Tests
"""Real-store lifecycle, pricing, collection, and source-cache projections."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.catalogue.projection import CatalogueProjector
from fluctara.contracts.programme_catalogue import (
    AssetRole,
    CollectionMember,
    CollectionMembersReplace,
    EvidenceCeiling,
    ProgrammeAssetCreate,
    ProgrammeCollectionCreate,
    ProgrammeCreate,
    ProgrammeLifecycle,
    ProgrammeSkuCreate,
    ProgrammeVersionCreate,
    ProgrammeVersionTransition,
    TaxBehaviour,
)
from fluctara.db.models import Base
from fluctara.programmes.store import ProgrammeStore

OWNER = "owner.catalogue"
OPERATOR = "operator.catalogue"

_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_Session = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)


class Clock:
    """Deterministic store clock for source digest tests."""

    def __init__(self) -> None:
        self.value = datetime(2026, 8, 1, tzinfo=UTC)

    def __call__(self) -> datetime:
        current = self.value
        self.value += timedelta(minutes=1)
        return current


@pytest.fixture()
def store() -> Iterator[ProgrammeStore]:
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    with _Session() as db:
        yield ProgrammeStore(db, now=Clock())


def _programme(store: ProgrammeStore, programme_id: str = "programme.alpha") -> None:
    store.create_programme(
        OWNER,
        OPERATOR,
        ProgrammeCreate(
            idempotency_key=f"create.{programme_id}.1",
            programme_id=programme_id,
            slug=programme_id.replace("programme.", ""),
            title=programme_id.title(),
        ),
    )


def _version(
    store: ProgrammeStore,
    *,
    programme_id: str = "programme.alpha",
    version: str = "1.0.0",
    expected_revision: int = 1,
    supersedes_version: str | None = None,
) -> None:
    store.create_version(
        OWNER,
        OPERATOR,
        programme_id,
        ProgrammeVersionCreate(
            idempotency_key=f"version.{programme_id}.{version}.1",
            expected_revision=expected_revision,
            version=version,
            name=f"{programme_id} {version}",
            description="Local technical programme metadata without an efficacy claim.",
            locales=("de-CH", "en-US"),
            compatibility=("audio.stereo",),
            evidence_ceiling=EvidenceCeiling.TECHNICAL_ONLY,
            supersedes_version=supersedes_version,
        ),
    )


def _transition(
    store: ProgrammeStore,
    target: ProgrammeLifecycle,
    expected_revision: int,
    *,
    version: str = "1.0.0",
    superseded_by_version: str | None = None,
) -> None:
    store.transition_version(
        OWNER,
        OPERATOR,
        "programme.alpha",
        version,
        ProgrammeVersionTransition(
            idempotency_key=f"transition.{version}.{target.value}.{expected_revision}",
            expected_revision=expected_revision,
            target=target,
            reason=f"Move local metadata to {target.value}",
            superseded_by_version=superseded_by_version,
        ),
    )


def _asset(
    store: ProgrammeStore,
    role: AssetRole,
    expected_revision: int,
    *,
    version: str = "1.0.0",
    suffix: str | None = None,
) -> None:
    label = suffix or role.value
    store.add_asset(
        OWNER,
        OPERATOR,
        "programme.alpha",
        ProgrammeAssetCreate(
            idempotency_key=f"asset.{label}.{expected_revision}.1",
            expected_revision=expected_revision,
            asset_id=f"asset.{label}",
            version=version,
            role=role,
            artifact_sha256=("c" if suffix else "a" if role is AssetRole.ARTWORK else "b") * 64,
            media_type="image/png" if role is AssetRole.ARTWORK else "audio/wav",
            byte_length=1024,
        ),
    )


def _sku(store: ProgrammeStore, sku_id: str, amount: int, expected_revision: int) -> None:
    store.add_sku(
        OWNER,
        OPERATOR,
        "programme.alpha",
        ProgrammeSkuCreate(
            idempotency_key=f"sku.{sku_id}.{expected_revision}.1",
            expected_revision=expected_revision,
            sku_id=sku_id,
            version="1.0.0",
            currency="CHF",
            unit_amount_minor=amount,
            tax_behaviour=TaxBehaviour.INCLUSIVE,
        ),
    )


def test_fail_closed_empty_owner_cache_is_bounded(store: ProgrammeStore) -> None:
    projector = CatalogueProjector(store)
    first = projector.project("", "en-US", "CHF")
    assert first.products == ()
    assert projector.project("", "en-US", "CHF") is first
    currencies = [f"A{chr(65 + index // 26)}{chr(65 + index % 26)}" for index in range(128)]
    for currency in currencies:
        projector.project("", "en-US", currency)
    replacement = projector.project("", "en-US", "CHF")
    assert replacement == first
    assert replacement is not first


def test_projection_tracks_deliverables_locale_price_and_source_changes(
    store: ProgrammeStore,
) -> None:
    projector = CatalogueProjector(store)
    _programme(store)
    _version(store)
    draft = projector.project(OWNER, "fr-FR", "CHF")
    product = draft.products[0]
    assert product.availability == "unavailable_draft"
    assert product.resolved_locale == "de-CH"
    assert product.locale_fallback is True
    assert set(product.eligibility.reason_codes) == {
        "lifecycle.draft",
        "assets.deliverable_missing",
    }

    _transition(store, ProgrammeLifecycle.ACTIVE, 2)
    partial = projector.project(OWNER, "en-US", "CHF")
    assert partial.projection_sha256 != draft.projection_sha256
    assert partial.products[0].availability == "unavailable_partial"
    _asset(store, AssetRole.ARTWORK, 3)
    artwork_only = projector.project(OWNER, "en-US", "CHF")
    assert artwork_only.products[0].availability == "unavailable_partial"
    assert artwork_only.products[0].assets[0].role == "artwork"

    _asset(store, AssetRole.SOURCE_MASTER, 4)
    _sku(store, "sku.z", 2900, 5)
    _sku(store, "sku.a", 1900, 6)
    available = projector.project(OWNER, "en-US", "CHF")
    product = available.products[0]
    assert product.availability == "available"
    assert product.eligibility.eligible is True
    assert product.price.state == "experimental_unapproved"
    assert product.price.unit_amount_minor == 1900
    assert product.price.owner_approved is False
    assert product.price.provider_product_created is False
    assert product.price.provider_price_created is False
    assert product.structured_data.sku == "programme.alpha:1.0.0"
    assert "offers" not in product.structured_data.model_dump(by_alias=True)
    assert projector.project(OWNER, "en-US", "CHF") is available
    assert projector.project(OWNER, "en-US", "USD").products[0].price.state == "absent"


def test_withdrawal_and_supersession_remain_visible_in_collections(
    store: ProgrammeStore,
) -> None:
    projector = CatalogueProjector(store)
    _programme(store)
    _version(store)
    _transition(store, ProgrammeLifecycle.ACTIVE, 2)
    _asset(store, AssetRole.SOURCE_MASTER, 3)
    _version(store, version="2.0.0", expected_revision=4, supersedes_version="1.0.0")
    _transition(store, ProgrammeLifecycle.ACTIVE, 5, version="2.0.0")
    _asset(store, AssetRole.SOURCE_MASTER, 6, version="2.0.0", suffix="master-v2")
    collection = store.create_collection(
        OWNER,
        OPERATOR,
        ProgrammeCollectionCreate(
            idempotency_key="collection.alpha.create.1",
            collection_id="collection.alpha",
            slug="alpha-history",
            title="Alpha History",
        ),
    )
    store.replace_collection_members(
        OWNER,
        OPERATOR,
        collection.collection_id,
        CollectionMembersReplace(
            idempotency_key="collection.alpha.members.1",
            expected_revision=1,
            members=(
                CollectionMember(position=1, programme_id="programme.alpha", version="1.0.0"),
                CollectionMember(position=2, programme_id="programme.alpha", version="2.0.0"),
            ),
        ),
    )
    _transition(
        store,
        ProgrammeLifecycle.SUPERSEDED,
        7,
        superseded_by_version="2.0.0",
    )
    projection = projector.project(OWNER, "en-US", "CHF")
    assert [product.availability for product in projection.products] == [
        "superseded",
        "available",
    ]
    assert projection.collections[0].member_product_keys == (
        "programme.alpha:1.0.0",
        "programme.alpha:2.0.0",
    )
    assert projection.collections[0].availability == "unavailable_partial"
    assert projection.collections[0].reason_codes == ("member.unavailable",)


def test_withdrawn_version_is_not_eligible(store: ProgrammeStore) -> None:
    projector = CatalogueProjector(store)
    _programme(store)
    _version(store)
    _transition(store, ProgrammeLifecycle.ACTIVE, 2)
    _asset(store, AssetRole.SOURCE_MASTER, 3)
    before = projector.project(OWNER, "en-US", "CHF")
    _transition(store, ProgrammeLifecycle.WITHDRAWN, 4)
    after = projector.project(OWNER, "en-US", "CHF")
    assert before.products[0].availability == "available"
    assert after.products[0].availability == "withdrawn"
    assert after.products[0].eligibility.reason_codes == ("lifecycle.withdrawn",)
    assert after.source_catalogue_sha256 != before.source_catalogue_sha256
