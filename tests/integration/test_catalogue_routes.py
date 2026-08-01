# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Catalogue Route Tests
"""Real anonymous catalogue routes, owner isolation, and conditional caching."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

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
from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.programmes.store import ProgrammeStore
from fluctara.server import create_app

API = "/api/v1/catalogue"
OWNER = "owner.catalogue"
OPERATOR = "operator.catalogue"

_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_Session = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)


def _override_db() -> Iterator[Any]:
    with _Session() as db:
        yield db


_app = create_app()
_app.dependency_overrides[get_db] = _override_db


@pytest.fixture(autouse=True)
def _fresh_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    Base.metadata.drop_all(_engine)
    Base.metadata.create_all(_engine)
    monkeypatch.delenv("FLUCTARA_CATALOGUE_OWNER_ID", raising=False)
    yield


def _seed() -> None:
    with _Session() as db:
        store = ProgrammeStore(db)
        store.create_programme(
            OWNER,
            OPERATOR,
            ProgrammeCreate(
                idempotency_key="catalogue.route.programme.1",
                programme_id="programme.alpha",
                slug="alpha-focus",
                title="Alpha Focus",
            ),
        )
        store.create_version(
            OWNER,
            OPERATOR,
            "programme.alpha",
            ProgrammeVersionCreate(
                idempotency_key="catalogue.route.version.1",
                expected_revision=1,
                version="1.0.0",
                name="Alpha Focus One",
                description="Technical metadata without an efficacy claim.",
                locales=("de-CH", "en-US"),
                compatibility=("audio.stereo",),
                evidence_ceiling=EvidenceCeiling.TECHNICAL_ONLY,
            ),
        )
        store.transition_version(
            OWNER,
            OPERATOR,
            "programme.alpha",
            "1.0.0",
            ProgrammeVersionTransition(
                idempotency_key="catalogue.route.activate.1",
                expected_revision=2,
                target=ProgrammeLifecycle.ACTIVE,
                reason="Activate local metadata",
            ),
        )
        store.add_asset(
            OWNER,
            OPERATOR,
            "programme.alpha",
            ProgrammeAssetCreate(
                idempotency_key="catalogue.route.asset.1",
                expected_revision=3,
                asset_id="asset.alpha.master",
                version="1.0.0",
                role=AssetRole.SOURCE_MASTER,
                artifact_sha256="a" * 64,
                media_type="audio/wav",
                byte_length=48000000,
            ),
        )
        store.add_sku(
            OWNER,
            OPERATOR,
            "programme.alpha",
            ProgrammeSkuCreate(
                idempotency_key="catalogue.route.sku.1",
                expected_revision=4,
                sku_id="sku.alpha.chf",
                version="1.0.0",
                currency="CHF",
                unit_amount_minor=1900,
                tax_behaviour=TaxBehaviour.INCLUSIVE,
            ),
        )
        collection = store.create_collection(
            OWNER,
            OPERATOR,
            ProgrammeCollectionCreate(
                idempotency_key="catalogue.route.collection.1",
                collection_id="collection.alpha",
                slug="alpha-collection",
                title="Alpha Collection",
            ),
        )
        store.replace_collection_members(
            OWNER,
            OPERATOR,
            collection.collection_id,
            CollectionMembersReplace(
                idempotency_key="catalogue.route.members.1",
                expected_revision=1,
                members=(
                    CollectionMember(
                        position=1,
                        programme_id="programme.alpha",
                        version="1.0.0",
                    ),
                ),
            ),
        )


def test_anonymous_catalogue_fails_closed_without_configured_owner() -> None:
    _seed()
    response = TestClient(_app).get(API)
    assert response.status_code == 200
    assert response.json()["products"] == []
    assert response.json()["collections"] == []


def test_anonymous_product_collection_and_conditional_get(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed()
    monkeypatch.setenv("FLUCTARA_CATALOGUE_OWNER_ID", OWNER)
    client = TestClient(_app)
    catalogue = client.get(API)
    assert catalogue.status_code == 200
    assert catalogue.headers["cache-control"] == "public, no-cache"
    assert catalogue.headers["etag"] == f'"{catalogue.json()["projection_sha256"]}"'
    product = catalogue.json()["products"][0]
    assert product["availability"] == "available"
    assert product["price"]["state"] == "experimental_unapproved"
    assert product["price"]["owner_approved"] is False
    assert product["price"]["provider_product_created"] is False
    assert product["price"]["provider_price_created"] is False
    assert product["structured_data"]["@type"] == "Product"
    assert "offers" not in product["structured_data"]

    cached = client.get(API, headers={"If-None-Match": catalogue.headers["etag"]})
    assert cached.status_code == 304
    assert cached.content == b""
    assert cached.headers["etag"] == catalogue.headers["etag"]
    product_response = client.get(f"{API}/products/programme.alpha/1.0.0")
    assert product_response.json() == product
    assert (
        client.get(
            f"{API}/products/programme.alpha/1.0.0",
            headers={"If-None-Match": product_response.headers["etag"]},
        ).status_code
        == 304
    )
    collection = client.get(f"{API}/collections/collection.alpha")
    assert collection.status_code == 200
    assert collection.json()["member_product_keys"] == ["programme.alpha:1.0.0"]
    assert (
        client.get(
            f"{API}/collections/collection.alpha",
            headers={"If-None-Match": collection.headers["etag"]},
        ).status_code
        == 304
    )


def test_catalogue_routes_are_get_only_and_validate_exact_dimensions(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _seed()
    monkeypatch.setenv("FLUCTARA_CATALOGUE_OWNER_ID", OWNER)
    client = TestClient(_app)
    assert client.get(f"{API}/products/missing/1.0.0").status_code == 404
    assert client.get(f"{API}/collections/missing").status_code == 404
    assert client.get(API, params={"locale": "en_us"}).status_code == 422
    assert client.get(API, params={"currency": "chf"}).status_code == 422
    assert client.post(API, json={}).status_code == 401
    assert client.get(f"{API}-private").status_code == 401
