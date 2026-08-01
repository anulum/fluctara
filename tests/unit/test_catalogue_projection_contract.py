# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Catalogue Projection Contract Tests
"""Schema, digest, strictness, and non-fielding boundary tests."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from fluctara.contracts.catalogue_projection import (
    CatalogueProjection,
    ProductStructuredData,
    PublicPrice,
)
from fluctara.contracts.programme_catalogue import programme_catalogue_digest

FIXTURE = Path("tests/fixtures/catalogue_projection_v1.json")
SCHEMA = Path("schemas/fluctara.catalogue-projection.v1.schema.json")


@pytest.fixture(scope="module")
def example() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))


def test_shared_fixture_matches_contract_schema_and_digest(example: dict[str, Any]) -> None:
    projection = CatalogueProjection.model_validate(example)
    payload = projection.model_dump(mode="json", exclude={"projection_sha256"})
    assert projection.projection_sha256 == programme_catalogue_digest(payload)
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    validator = cast(Any, importlib.import_module("jsonschema")).Draft202012Validator
    validator.check_schema(schema)
    validator(schema).validate(projection.model_dump(mode="json", by_alias=True))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("owner_approved", True),
        ("local_only", False),
        ("provider_product_created", True),
        ("provider_price_created", True),
    ],
)
def test_price_boundary_literals_fail_closed(field: str, value: bool) -> None:
    payload: dict[str, object] = {
        "state": "experimental_unapproved",
        "currency": "CHF",
        "unit_amount_minor": 1900,
        "tax_behaviour": "inclusive",
        "assignment_basis": "catalogue_fixed_non_personalized",
        "owner_approved": False,
        "local_only": True,
        "provider_product_created": False,
        "provider_price_created": False,
    }
    payload[field] = value
    with pytest.raises(ValidationError):
        PublicPrice.model_validate(payload)


def test_structured_data_cannot_contain_offer_fields() -> None:
    payload = {
        "@context": "https://schema.org",
        "@type": "Product",
        "sku": "programme.alpha:1.0.0",
        "name": "Alpha Focus One",
        "description": "Technical metadata only.",
        "offers": {"@type": "Offer", "price": "19.00"},
    }
    with pytest.raises(ValidationError, match="Extra inputs"):
        ProductStructuredData.model_validate(payload)
    payload.pop("offers")
    payload["@type"] = "Offer"
    with pytest.raises(ValidationError):
        ProductStructuredData.model_validate(payload)


def test_projection_rejects_unknown_fields_and_invalid_dimensions(
    example: dict[str, Any],
) -> None:
    invalid = dict(example)
    invalid["provider_price_id"] = "price_not_allowed"
    with pytest.raises(ValidationError, match="Extra inputs"):
        CatalogueProjection.model_validate(invalid)
    invalid = dict(example)
    invalid["requested_locale"] = "en_us"
    with pytest.raises(ValidationError, match="pattern"):
        CatalogueProjection.model_validate(invalid)
    invalid = dict(example)
    invalid["requested_currency"] = "chf"
    with pytest.raises(ValidationError, match="pattern"):
        CatalogueProjection.model_validate(invalid)
