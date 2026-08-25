# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Direct-download public catalogue contract tests

from __future__ import annotations

import copy
import json
import shutil
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator, FormatChecker  # type: ignore[import-untyped]
from tools.public_catalogue_site import (
    PublicationError,
    build,
    render_landing_catalogue,
    render_programme,
    validate_inputs,
    validate_output,
)
from tools.public_site_gate import validate as validate_public_site

ROOT = Path(__file__).parents[2]
PROJECTION_FIXTURE = ROOT / "tests/fixtures/catalogue_projection_v1.json"
PUBLICATION_SCHEMA = ROOT / "schemas/fluctara.public-catalogue-publication.v1.schema.json"
SITE = ROOT / "docs/site"
AT = datetime(2026, 8, 26, 12, tzinfo=UTC)


def approved_publication() -> tuple[dict[str, Any], dict[str, Any]]:
    projection = json.loads(PROJECTION_FIXTURE.read_text(encoding="utf-8"))
    publication: dict[str, Any] = {
        "schema_id": "fluctara.public-catalogue-publication.v1",
        "publication_state": "approved",
        "generated_at": "2026-08-26T10:00:00Z",
        "source_projection_sha256": projection["projection_sha256"],
        "programmes": [
            {
                "product_key": "programme.alpha:1.0.0",
                "source_content_sha256": "c" * 64,
                "slug": "alpha-focus",
                "publication_status": "published",
                "reviewed_at": "2026-08-25T10:00:00Z",
                "expires_at": "2026-09-25T10:00:00Z",
                "claim_owner": "owner-approved-publication",
                "duration_minutes": 20,
                "safety_summary": "Listen at a comfortable volume and stop if uncomfortable.",
                "accessibility_summary": (
                    "The programme details are available without audio playback."
                ),
                "faq": [
                    {
                        "question": "Do I need the Fluctara app?",
                        "answer": "No. The approved file is delivered directly after purchase.",
                    }
                ],
                "price": {
                    "currency": "CHF",
                    "unit_amount_minor": 1900,
                    "tax_included": True,
                    "territory": "CH",
                    "valid_from": "2026-08-25T10:00:00Z",
                    "valid_until": "2026-09-25T10:00:00Z",
                    "purchase_url": "https://polar.sh/api/v1/checkout-links/polar_cl_contract123/redirect",
                    "provider": "polar",
                    "checkout_kind": "durable_link",
                    "delivery_mode": "provider_personal_download",
                    "downloadable_benefit_created": True,
                    "downloadable_artifact_sha256": "b" * 64,
                    "owner_approved": True,
                    "provider_product_created": True,
                    "provider_price_created": True,
                },
                "owner_approved": True,
            }
        ],
        "collections": [
            {
                "collection_id": "collection.alpha",
                "slug": "alpha-collection",
                "publication_status": "published",
                "reviewed_at": "2026-08-25T10:00:00Z",
                "expires_at": "2026-09-25T10:00:00Z",
                "claim_owner": "owner-approved-publication",
                "owner_approved": True,
            }
        ],
    }
    return publication, projection


def test_approved_direct_download_renders_without_app_gate() -> None:
    publication, projection = approved_publication()
    inputs = validate_inputs(publication, projection, AT)

    html = render_programme(projection["products"][0], publication["programmes"][0])
    landing = render_landing_catalogue(inputs)

    assert "Buy directly &mdash; app not required" in html
    assert "personal download" in html.lower()
    assert "b" * 64 in html
    assert publication["programmes"][0]["price"]["purchase_url"] in html
    assert "Alpha Focus One" in landing
    assert "CHF 19.00" in landing
    assert "/programmes/alpha-focus/" in landing


@pytest.mark.parametrize(  # type: ignore[untyped-decorator]
    ("field", "value", "match"),
    [
        (
            "purchase_url",
            "https://app.fluctara.com/checkout/session_123",
            "exact durable",
        ),
        (
            "purchase_url",
            "https://polar.sh/checkout/polar_cs_temporary",
            "exact durable",
        ),
        (
            "purchase_url",
            "https://polar.sh:invalid/api/v1/checkout-links/polar_cl_contract123/redirect",
            "invalid URL authority",
        ),
        ("checkout_kind", "temporary_session", "durable_link"),
        ("downloadable_benefit_created", False, "download approvals"),
        ("downloadable_artifact_sha256", "d" * 64, "published audio asset"),
    ],
)
def test_direct_download_offer_fails_closed(field: str, value: object, match: str) -> None:
    publication, projection = approved_publication()
    publication["programmes"][0]["price"][field] = value

    with pytest.raises(PublicationError, match=match):
        validate_inputs(publication, projection, AT)


def test_publication_schema_requires_direct_delivery_evidence() -> None:
    publication, _ = approved_publication()
    schema = json.loads(PUBLICATION_SCHEMA.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=FormatChecker())

    assert list(validator.iter_errors(publication)) == []
    del publication["programmes"][0]["price"]["downloadable_artifact_sha256"]
    errors = list(validator.iter_errors(publication))
    assert any(
        child.validator == "required"
        and "downloadable_artifact_sha256" in child.validator_value
        for error in errors
        for child in error.context
    )


def test_disabled_landing_invents_no_offer() -> None:
    publication = json.loads((SITE / "data/public_catalogue.json").read_text(encoding="utf-8"))
    inputs = validate_inputs(publication, None, AT)

    html = render_landing_catalogue(inputs)

    assert "Catalogue preparing" in html
    assert "invented price" in html
    assert "purchase-programme" not in html
    assert "schema.org/Offer" not in html


def test_approved_build_is_exact_idempotent_and_passes_public_gate(tmp_path: Path) -> None:
    publication, projection = approved_publication()
    inputs = validate_inputs(publication, projection, AT)
    site = tmp_path / "site"
    shutil.copytree(SITE, site)

    build(inputs, site)
    first = {
        path.relative_to(site): path.read_bytes()
        for path in sorted(site.rglob("*"))
        if path.is_file()
    }
    build(inputs, site)

    validate_output(inputs, site)
    assert validate_public_site(site) == []
    assert first == {
        path.relative_to(site): path.read_bytes()
        for path in sorted(site.rglob("*"))
        if path.is_file()
    }


def test_published_programme_without_price_has_no_offer() -> None:
    publication, projection = approved_publication()
    publication_without_price = copy.deepcopy(publication)
    publication_without_price["programmes"][0]["price"] = None
    inputs = validate_inputs(publication_without_price, projection, AT)

    html = render_programme(
        projection["products"][0], publication_without_price["programmes"][0]
    )

    assert "Purchase unavailable" in html
    assert "schema.org/Offer" not in html
    assert "purchase-programme" not in html
    assert "Public price not approved" in render_landing_catalogue(inputs)
