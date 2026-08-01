# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme Catalogue Contract Tests
"""Wire strictness, semantic boundaries, schema, and canonical digest tests."""

from __future__ import annotations

import importlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from fluctara.contracts.programme_catalogue import (
    AssetRole,
    CollectionMembersReplace,
    ProgrammeAssetCreate,
    ProgrammeCatalogueExport,
    ProgrammeSku,
    ProgrammeSkuCreate,
    ProgrammeVersionCreate,
    ProgrammeVersionTransition,
    canonical_programme_json,
    programme_catalogue_digest,
)

FIXTURE = Path("tests/fixtures/programme_catalogue_v1.json")
SCHEMA = Path("schemas/fluctara.programme-catalogue.v1.schema.json")


@pytest.fixture(scope="module")
def examples() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))


def test_shared_export_fixture_matches_contract_schema_and_digest(
    examples: dict[str, Any],
) -> None:
    export = ProgrammeCatalogueExport.model_validate(examples["export"])
    payload = export.model_dump(mode="json", exclude={"catalogue_sha256"})
    assert export.catalogue_sha256 == programme_catalogue_digest(payload)
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    validator = cast(Any, importlib.import_module("jsonschema")).Draft202012Validator
    validator.check_schema(schema)
    validator(schema).validate(export.model_dump(mode="json"))


def test_canonical_json_is_order_independent_and_utf8() -> None:
    left = {"title": "Šum", "revision": 2}
    right = {"revision": 2, "title": "Šum"}
    assert canonical_programme_json(left) == canonical_programme_json(right)
    assert programme_catalogue_digest(left) == programme_catalogue_digest(right)


def test_version_dimensions_must_be_unique_and_sorted(examples: dict[str, Any]) -> None:
    value = dict(examples["version_create"])
    value["locales"] = ["en-US", "de-CH"]
    with pytest.raises(ValidationError, match="unique and ascending"):
        ProgrammeVersionCreate.model_validate(value)


def test_collection_positions_are_consecutive_and_exact_versions_unique() -> None:
    with pytest.raises(ValidationError, match="consecutive"):
        CollectionMembersReplace.model_validate(
            {
                "idempotency_key": "collection.members.invalid.1",
                "expected_revision": 1,
                "members": [{"position": 2, "programme_id": "programme.alpha", "version": "1"}],
            }
        )
    with pytest.raises(ValidationError, match="unique exact versions"):
        CollectionMembersReplace.model_validate(
            {
                "idempotency_key": "collection.members.invalid.2",
                "expected_revision": 1,
                "members": [
                    {"position": 1, "programme_id": "programme.alpha", "version": "1"},
                    {"position": 2, "programme_id": "programme.alpha", "version": "1"},
                ],
            }
        )


def test_asset_roles_preserve_master_encoded_distinction(examples: dict[str, Any]) -> None:
    master = ProgrammeAssetCreate.model_validate(examples["asset_create"])
    assert master.role is AssetRole.SOURCE_MASTER
    invalid = dict(examples["asset_create"])
    invalid["role"] = "encoded_variant"
    with pytest.raises(ValidationError, match="require codec"):
        ProgrammeAssetCreate.model_validate(invalid)
    invalid["role"] = "source_master"
    invalid["codec"] = "flac"
    with pytest.raises(ValidationError, match="must not"):
        ProgrammeAssetCreate.model_validate(invalid)


def test_sku_is_local_only_and_currency_uses_iso_shape(examples: dict[str, Any]) -> None:
    request = ProgrammeSkuCreate.model_validate(examples["sku_create"])
    sku = ProgrammeSku(
        sku_id=cast(str, request.sku_id),
        programme_id="programme.alpha",
        version=request.version,
        currency=request.currency,
        unit_amount_minor=request.unit_amount_minor,
        tax_behaviour=request.tax_behaviour,
        created_at=cast(datetime, "2026-08-01T00:00:00Z"),
    )
    assert sku.local_only is True
    assert sku.provider_product_created is False
    assert sku.provider_price_created is False
    invalid = dict(examples["sku_create"])
    invalid["currency"] = "chf"
    with pytest.raises(ValidationError, match="pattern"):
        ProgrammeSkuCreate.model_validate(invalid)


def test_supersession_reference_is_only_valid_for_superseded_target() -> None:
    with pytest.raises(ValidationError, match="requires"):
        ProgrammeVersionTransition(
            idempotency_key="version.transition.invalid.1",
            expected_revision=2,
            target=cast(Any, "superseded"),
            reason="replacement ready",
        )
    with pytest.raises(ValidationError, match="only valid"):
        ProgrammeVersionTransition(
            idempotency_key="version.transition.invalid.2",
            expected_revision=2,
            target=cast(Any, "active"),
            reason="activate",
            superseded_by_version="2.0.0",
        )


def test_contracts_reject_unknown_fields(examples: dict[str, Any]) -> None:
    invalid = dict(examples["sku_create"])
    invalid["provider_product_id"] = "prod_not_allowed"
    with pytest.raises(ValidationError, match="Extra inputs"):
        ProgrammeSkuCreate.model_validate(invalid)


def test_contracts_reject_naive_times_blank_text_and_self_supersession(
    examples: dict[str, Any],
) -> None:
    invalid_export = dict(examples["export"])
    invalid_export["programmes"] = [
        {**invalid_export["programmes"][0], "created_at": datetime(2026, 8, 1)}
    ]
    with pytest.raises(ValidationError, match="UTC offset"):
        ProgrammeCatalogueExport.model_validate(invalid_export)
    invalid_version = dict(examples["version_create"])
    invalid_version["name"] = "   "
    with pytest.raises(ValidationError, match="must contain"):
        ProgrammeVersionCreate.model_validate(invalid_version)
    invalid_version = dict(examples["version_create"])
    invalid_version["supersedes_version"] = invalid_version["version"]
    with pytest.raises(ValidationError, match="cannot supersede itself"):
        ProgrammeVersionCreate.model_validate(invalid_version)


def test_canonical_json_rejects_unsupported_python_objects() -> None:
    with pytest.raises(TypeError, match="unsupported canonical"):
        canonical_programme_json({"bad": object()})
