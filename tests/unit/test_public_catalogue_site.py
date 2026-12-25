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
import runpy
import shutil
import sys
from argparse import Namespace
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime
from html import escape
from pathlib import Path
from typing import Any, cast

import pytest
import tools.public_catalogue_site as catalogue
from jsonschema import Draft202012Validator, FormatChecker
from tools.public_catalogue_site import (
    build,
    calculate_projection_digest,
    expected_pages,
    generated_files,
    load_inputs,
    load_json,
    main,
    parse_time,
    render_build_offers,
    render_index,
    render_landing_catalogue,
    render_landing_cta,
    render_programme,
    replace_landing_catalogue,
    replace_landing_ctas,
    require_digest,
    require_keys,
    require_string,
    status_label,
    validate_inputs,
    validate_offers,
    validate_output,
    validate_price,
    validate_review,
)
from tools.public_offer_skus import PublicationError
from tools.public_site_gate import validate as validate_public_site

ROOT = Path(__file__).parents[2]
PROJECTION_FIXTURE = ROOT / "tests/fixtures/catalogue_projection_v1.json"
PUBLICATION_SCHEMA = ROOT / "schemas/fluctara.public-catalogue-publication.v3.schema.json"
SITE = ROOT / "docs/site"
AT = datetime(2026, 8, 26, 12, tzinfo=UTC)


def approved_publication() -> tuple[dict[str, Any], dict[str, Any]]:
    projection = json.loads(PROJECTION_FIXTURE.read_text(encoding="utf-8"))
    publication: dict[str, Any] = {
        "schema_id": "fluctara.public-catalogue-publication.v3",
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
                    "purchase_endpoint": (
                        "https://api.fluctara.com/api/v1/public-purchases/checkout"
                    ),
                    "sku_id": "alpha-focus-one-chf",
                    "provider": "polar",
                    "checkout_kind": "guest_session",
                    "delivery_mode": "owner_controlled_passwordless_download",
                    "delivery_custody": "private_digest_addressed_filesystem",
                    "delivery_verified": True,
                    "downloadable_artifact_sha256s": ["b" * 64],
                    "owner_approved": True,
                    "provider_product_created": True,
                    "provider_price_created": True,
                    "consumer_terms_reviewed": True,
                    "media_licence_reviewed": True,
                    "tax_reviewed": True,
                    "purchase_recovery_verified": True,
                    "terms_version": "terms-v1",
                    "media_licence_version": "media-v1",
                    "statutory_rights_notice_version": "rights-v1",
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


def rebind_projection(publication: dict[str, Any], projection: dict[str, Any]) -> None:
    projection["projection_sha256"] = calculate_projection_digest(projection)
    publication["source_projection_sha256"] = projection["projection_sha256"]


def test_approved_direct_download_renders_without_app_gate() -> None:
    publication, projection = approved_publication()
    inputs = validate_inputs(publication, projection, AT)

    html = render_programme(projection["products"][0], publication["programmes"][0])
    landing = render_landing_catalogue(inputs)

    assert "Continue to secure Polar checkout" in html
    assert "passwordless private download" in html.lower()
    assert "1 verified formats" in html
    assert "b" * 64 in html
    assert publication["programmes"][0]["price"]["purchase_endpoint"] in html
    assert "form-action 'self' https://api.fluctara.com https://polar.sh" in html
    assert 'method="post"' in html
    assert "Alpha Focus One" in landing
    assert "CHF 19.00" in landing
    assert "/programmes/alpha-focus/" in landing


@pytest.mark.parametrize(
    ("field", "value", "match"),
    [
        (
            "purchase_endpoint",
            "https://app.fluctara.com/checkout/session_123",
            "exact Fluctara",
        ),
        (
            "purchase_endpoint",
            "https://polar.sh/checkout/polar_cs_temporary",
            "exact Fluctara",
        ),
        (
            "purchase_endpoint",
            "https://polar.sh:invalid/api/v1/checkout-links/polar_cl_contract123/redirect",
            "invalid URL authority",
        ),
        ("checkout_kind", "temporary_session", "guest_session"),
        ("delivery_verified", False, "delivery reviews"),
        ("downloadable_artifact_sha256s", ["d" * 64], "published audio asset set"),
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
    del publication["programmes"][0]["price"]["downloadable_artifact_sha256s"]
    errors = list(validator.iter_errors(publication))
    assert any(
        child.validator == "required"
        and isinstance(child.validator_value, list)
        and "downloadable_artifact_sha256s" in child.validator_value
        for error in errors
        for child in error.context
    )


def test_disabled_landing_invents_no_offer() -> None:
    publication = json.loads((SITE / "data/public_catalogue.json").read_text(encoding="utf-8"))
    inputs = validate_inputs(publication, None, AT)

    html = render_landing_catalogue(inputs)

    assert "First release in preparation" in html
    assert "Full SHA-256 digest" in html
    assert "invented price" in html
    assert "purchase-programme" not in html
    assert "schema.org/Offer" not in html

    cta = render_landing_cta(inputs)
    assert "Join the first-release list" in cta
    assert "Browse direct downloads" not in cta
    assert validate_public_site(SITE) == []


def test_landing_cta_tracks_purchase_authority() -> None:
    publication, projection = approved_publication()
    inputs = validate_inputs(publication, projection, AT)

    assert "Browse direct downloads" in render_landing_cta(inputs)

    publication["programmes"][0]["price"] = None
    inputs = validate_inputs(publication, projection, AT)
    cta = render_landing_cta(inputs)
    assert "Review published programmes" in cta
    assert "Ask when purchase opens" in cta


def test_landing_cta_replacement_requires_one_marker_pair() -> None:
    fragment = "<!-- catalogue-cta:start -->actions<!-- catalogue-cta:end -->"
    template = f"before{fragment}after"

    assert replace_landing_ctas(template, fragment) == template
    with pytest.raises(PublicationError, match="one catalogue CTA marker pair"):
        replace_landing_ctas(f"{fragment}{fragment}", fragment)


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

    html = render_programme(projection["products"][0], publication_without_price["programmes"][0])

    assert "Purchase unavailable" in html
    assert "schema.org/Offer" not in html
    assert "purchase-programme" not in html
    assert "Public price not approved" in render_landing_catalogue(inputs)


def test_primitive_validators_reject_every_invalid_shape(tmp_path: Path) -> None:
    object_path = tmp_path / "object.json"
    object_path.write_text('{"ok": true}', encoding="utf-8")
    assert load_json(object_path) == {"ok": True}

    list_path = tmp_path / "list.json"
    list_path.write_text("[]", encoding="utf-8")
    with pytest.raises(PublicationError, match="root must be an object"):
        load_json(list_path)

    assert parse_time("2026-08-26T10:00:00Z", "at") == datetime(2026, 8, 26, 10, tzinfo=UTC)
    for value, match in (
        (None, "expected ISO"),
        ("not-a-time", "invalid ISO"),
        ("2026-08-26T10:00:00", "timezone is required"),
    ):
        with pytest.raises(PublicationError, match=match):
            parse_time(value, "at")

    require_keys({"one": 1}, {"one"}, "keys")
    with pytest.raises(PublicationError, match="missing"):
        require_keys({}, {"one"}, "keys")
    with pytest.raises(PublicationError, match="extra"):
        require_keys({"one": 1, "two": 2}, {"one"}, "keys")

    assert require_string(" value ", "text") == "value"
    for value in (None, "   ", "xx"):
        with pytest.raises(PublicationError, match="non-empty string"):
            require_string(value, "text", maximum=1)

    assert require_digest("a" * 64, "digest") == "a" * 64
    for value in (None, "A" * 64):
        with pytest.raises(PublicationError, match="lowercase SHA-256"):
            require_digest(value, "digest")


def test_projection_digest_rejects_malformed_products() -> None:
    _, projection = approved_publication()
    invalid_values: list[tuple[dict[str, Any], str]] = [
        ({"products": None}, "expected array"),
        ({"products": [None]}, "expected object"),
        ({"products": [{}]}, "structured_data: expected object"),
        ({"products": [{"structured_data": {"@type": "Product"}}]}, "aliases are missing"),
        (
            {"products": [{"structured_data": {"@context": "https://schema.org"}}]},
            "aliases are missing",
        ),
    ]
    for value, match in invalid_values:
        with pytest.raises(PublicationError, match=match):
            calculate_projection_digest(value)

    assert calculate_projection_digest(projection) == projection["projection_sha256"]


def test_review_validation_rejects_unapproved_future_and_expired() -> None:
    publication, _ = approved_publication()
    baseline = publication["programmes"][0]

    for field, value, match in (
        ("owner_approved", False, "owner_approved"),
        ("claim_owner", "", "non-empty string"),
        ("reviewed_at", "2026-08-27T10:00:00Z", "future"),
        ("expires_at", "2026-08-26T11:00:00Z", "stale or expired"),
    ):
        approval = copy.deepcopy(baseline)
        approval[field] = value
        with pytest.raises(PublicationError, match=match):
            validate_review(approval, "approval", AT)


@pytest.mark.parametrize(
    ("field", "value", "match"),
    [
        ("provider", "other", "reviewed Polar"),
        ("checkout_kind", "link", "guest_session"),
        ("delivery_mode", "app", "owner_controlled_passwordless_download"),
        ("delivery_custody", "public_directory", "private_digest_addressed_filesystem"),
        ("sku_id", "", "non-empty string"),
        ("terms_version", "bad version", "invalid contract version"),
        ("currency", None, "ISO-style currency"),
        ("currency", "chf", "ISO-style currency"),
        ("unit_amount_minor", "1900", "non-negative integer"),
        ("unit_amount_minor", True, "non-negative integer"),
        ("unit_amount_minor", -1, "non-negative integer"),
        ("tax_included", "yes", "expected boolean"),
        ("territory", None, "country code"),
        ("territory", "ch", "country code"),
        ("valid_from", "2026-08-27T10:00:00Z", "not currently valid"),
        ("valid_until", "2026-08-26T11:00:00Z", "not currently valid"),
        ("downloadable_artifact_sha256s", ["B" * 64], "lowercase SHA-256"),
    ],
)
def test_price_validation_rejects_invalid_fields(field: str, value: object, match: str) -> None:
    publication, projection = approved_publication()
    price = copy.deepcopy(publication["programmes"][0]["price"])
    price[field] = value

    with pytest.raises(PublicationError, match=match):
        validate_price(price, "price", AT, projection["products"][0]["assets"])


def test_price_requires_complete_ordered_unique_asset_set() -> None:
    publication, projection = approved_publication()
    baseline = copy.deepcopy(publication["programmes"][0]["price"])
    assets = [
        *projection["products"][0]["assets"],
        {
            "asset_id": "asset.alpha.flac",
            "role": "encoded_variant",
            "media_type": "audio/flac",
            "artifact_sha256": "c" * 64,
        },
    ]
    baseline["downloadable_artifact_sha256s"] = ["b" * 64, "c" * 64]

    assert validate_price(copy.deepcopy(baseline), "price", AT, assets) == baseline
    for digests, match in (
        ([], "expected 1 to 32 digests"),
        (("b" * 64,), "expected 1 to 32 digests"),
        (["b" * 64, "b" * 64], "duplicate digest"),
        (["c" * 64, "b" * 64], "complete ordered published audio asset set"),
        (["b" * 64], "complete ordered published audio asset set"),
    ):
        invalid = copy.deepcopy(baseline)
        invalid["downloadable_artifact_sha256s"] = digests
        with pytest.raises(PublicationError, match=match):
            validate_price(invalid, "price", AT, assets)


@pytest.mark.parametrize(
    "url",
    [
        "http://api.fluctara.com/api/v1/public-purchases/checkout",
        "https://example.com/api/v1/public-purchases/checkout",
        "https://fluctara.com/api/v1/public-purchases/checkout",
        "https://api.fluctara.com:444/api/v1/public-purchases/checkout",
        "https://user@api.fluctara.com/api/v1/public-purchases/checkout",
        "https://user:pass@api.fluctara.com/api/v1/public-purchases/checkout",
        "https://api.fluctara.com/api/v1/public-purchases/checkout?x=1",
        "https://api.fluctara.com/api/v1/public-purchases/checkout#x",
        "https://api.fluctara.com/api/v1/not-public-purchases",
    ],
)
def test_price_validation_rejects_every_url_boundary(url: str) -> None:
    publication, projection = approved_publication()
    price = copy.deepcopy(publication["programmes"][0]["price"])
    price["purchase_endpoint"] = url

    with pytest.raises(PublicationError, match="exact Fluctara"):
        validate_price(price, "price", AT, projection["products"][0]["assets"])


def test_price_validation_rejects_shape_keys_and_approval_gaps() -> None:
    publication, projection = approved_publication()
    baseline = publication["programmes"][0]["price"]
    assets = projection["products"][0]["assets"]

    with pytest.raises(PublicationError, match="object or null"):
        validate_price([], "price", AT, assets)
    extra = copy.deepcopy(baseline)
    extra["extra"] = True
    with pytest.raises(PublicationError, match="extra"):
        validate_price(extra, "price", AT, assets)
    unapproved = copy.deepcopy(baseline)
    unapproved["owner_approved"] = False
    with pytest.raises(PublicationError, match="reviews"):
        validate_price(unapproved, "price", AT, assets)

    mixed_assets: list[Any] = [None, {"role": "artwork", "artifact_sha256": "0" * 64}, *assets]
    assert validate_price(copy.deepcopy(baseline), "price", AT, mixed_assets) == baseline


def test_publication_top_level_states_fail_closed() -> None:
    publication, projection = approved_publication()
    cases: list[tuple[dict[str, Any], dict[str, Any] | None, str]] = []

    missing = copy.deepcopy(publication)
    del missing["schema_id"]
    cases.append((missing, projection, "missing"))
    wrong_schema = copy.deepcopy(publication)
    wrong_schema["schema_id"] = "wrong"
    cases.append((wrong_schema, projection, "unsupported schema"))
    wrong_programmes = copy.deepcopy(publication)
    wrong_programmes["programmes"] = {}
    cases.append((wrong_programmes, projection, "must be arrays"))
    wrong_collections = copy.deepcopy(publication)
    wrong_collections["collections"] = {}
    cases.append((wrong_collections, projection, "must be arrays"))
    wrong_state = copy.deepcopy(publication)
    wrong_state["publication_state"] = "draft"
    cases.append((wrong_state, projection, "disabled or approved"))
    cases.append((copy.deepcopy(publication), None, "requires a catalogue projection"))
    wrong_projection_schema = copy.deepcopy(projection)
    wrong_projection_schema["schema_id"] = "wrong"
    cases.append((copy.deepcopy(publication), wrong_projection_schema, "projection.schema_id"))
    invalid_digest = copy.deepcopy(projection)
    invalid_digest["projection_sha256"] = "UPPER"
    cases.append((copy.deepcopy(publication), invalid_digest, "lowercase SHA-256"))
    mismatched_digest = copy.deepcopy(projection)
    mismatched_digest["projection_sha256"] = "a" * 64
    cases.append((copy.deepcopy(publication), mismatched_digest, "digest does not match"))
    wrong_binding = copy.deepcopy(publication)
    wrong_binding["source_projection_sha256"] = "a" * 64
    cases.append((wrong_binding, projection, "does not bind"))

    for candidate, candidate_projection, match in cases:
        with pytest.raises(PublicationError, match=match):
            validate_inputs(candidate, candidate_projection, AT)


def test_disabled_publication_rejects_every_bound_state() -> None:
    baseline = json.loads((SITE / "data/public_catalogue.json").read_text(encoding="utf-8"))
    cases: list[tuple[dict[str, Any], dict[str, Any] | None, str]] = []

    bound = copy.deepcopy(baseline)
    bound["source_projection_sha256"] = "a" * 64
    cases.append((bound, None, "must not bind"))
    with_programme = copy.deepcopy(baseline)
    with_programme["programmes"] = [{}]
    cases.append((with_programme, None, "zero objects"))
    with_collection = copy.deepcopy(baseline)
    with_collection["collections"] = [{}]
    cases.append((with_collection, None, "zero objects"))
    _, projection = approved_publication()
    cases.append((copy.deepcopy(baseline), projection, "must not receive"))

    for candidate, candidate_projection, match in cases:
        with pytest.raises(PublicationError, match=match):
            validate_inputs(candidate, candidate_projection, AT)


@pytest.mark.parametrize(
    "field", ["pricing_experiment_active", "personalized_pricing", "provider_mutation"]
)
def test_projection_rejects_each_active_commercial_state(field: str) -> None:
    publication, projection = approved_publication()
    projection[field] = True
    rebind_projection(publication, projection)

    with pytest.raises(PublicationError, match="prohibited active"):
        validate_inputs(publication, projection, AT)


def test_projection_rejects_duplicate_products() -> None:
    publication, projection = approved_publication()
    projection["products"].append(copy.deepcopy(projection["products"][0]))
    rebind_projection(publication, projection)

    with pytest.raises(PublicationError, match="duplicate programme.alpha"):
        validate_inputs(publication, projection, AT)


def assert_programme_invalid(
    publication: dict[str, Any], projection: dict[str, Any], match: str
) -> None:
    rebind_projection(publication, projection)
    with pytest.raises(PublicationError, match=match):
        validate_inputs(publication, projection, AT)


def test_programme_review_rejects_identity_and_projection_mismatches() -> None:
    publication, projection = approved_publication()
    publication["programmes"][0] = None
    assert_programme_invalid(publication, projection, "expected object")

    publication, projection = approved_publication()
    publication["programmes"][0]["slug"] = "Bad Slug"
    assert_programme_invalid(publication, projection, "slug: invalid")

    publication, projection = approved_publication()
    duplicate = copy.deepcopy(publication["programmes"][0])
    duplicate["slug"] = "other-slug"
    publication["programmes"].append(duplicate)
    assert_programme_invalid(publication, projection, "duplicate key or slug")

    publication, projection = approved_publication()
    second_product = copy.deepcopy(projection["products"][0])
    second_product["programme_id"] = "programme.beta"
    projection["products"].append(second_product)
    duplicate_slug = copy.deepcopy(publication["programmes"][0])
    duplicate_slug["product_key"] = "programme.beta:1.0.0"
    publication["programmes"].append(duplicate_slug)
    assert_programme_invalid(publication, projection, "duplicate key or slug")

    publication, projection = approved_publication()
    publication["programmes"][0]["product_key"] = "programme.missing:1.0.0"
    assert_programme_invalid(publication, projection, "missing from exact projection")

    publication, projection = approved_publication()
    publication["programmes"][0]["source_content_sha256"] = "d" * 64
    assert_programme_invalid(publication, projection, "content digest mismatch")


def test_programme_review_rejects_lifecycle_mismatches() -> None:
    publication, projection = approved_publication()
    projection["products"][0]["availability"] = "withdrawn"
    assert_programme_invalid(publication, projection, "not eligible and available")

    publication, projection = approved_publication()
    projection["products"][0]["eligibility"]["eligible"] = False
    assert_programme_invalid(publication, projection, "not eligible and available")

    publication, projection = approved_publication()
    publication["programmes"][0]["publication_status"] = "withdrawn"
    publication["programmes"][0]["price"] = None
    assert_programme_invalid(publication, projection, "withdrawn approval")

    publication, projection = approved_publication()
    publication["programmes"][0]["publication_status"] = "superseded"
    publication["programmes"][0]["price"] = None
    assert_programme_invalid(publication, projection, "superseded approval")

    publication, projection = approved_publication()
    publication["programmes"][0]["publication_status"] = "draft"
    publication["programmes"][0]["price"] = None
    assert_programme_invalid(publication, projection, "publication_status: invalid")


@pytest.mark.parametrize("duration", [None, True, 0, 1441])
def test_programme_review_rejects_invalid_duration(duration: object) -> None:
    publication, projection = approved_publication()
    publication["programmes"][0]["duration_minutes"] = duration
    assert_programme_invalid(publication, projection, "duration_minutes")


def test_programme_review_rejects_invalid_faq_assets_and_price_state() -> None:
    publication, projection = approved_publication()
    publication["programmes"][0]["faq"] = {}
    assert_programme_invalid(publication, projection, "expected up to 12")

    publication, projection = approved_publication()
    publication["programmes"][0]["faq"] = [{"question": "Q", "answer": "A"} for _ in range(13)]
    assert_programme_invalid(publication, projection, "expected up to 12")

    publication, projection = approved_publication()
    publication["programmes"][0]["faq"] = [None]
    assert_programme_invalid(publication, projection, r"faq\[0\]: expected object")

    publication, projection = approved_publication()
    publication["programmes"][0]["faq"][0]["extra"] = "x"
    assert_programme_invalid(publication, projection, "extra")

    publication, projection = approved_publication()
    projection["products"][0]["assets"] = None
    assert_programme_invalid(publication, projection, "assets must be an array")

    publication, projection = approved_publication()
    publication["programmes"][0]["publication_status"] = "withdrawn"
    projection["products"][0]["availability"] = "withdrawn"
    assert_programme_invalid(publication, projection, "cannot have a price")


def assert_collection_invalid(
    publication: dict[str, Any], projection: dict[str, Any], match: str
) -> None:
    rebind_projection(publication, projection)
    with pytest.raises(PublicationError, match=match):
        validate_inputs(publication, projection, AT)


def test_collection_review_rejects_identity_and_lifecycle_mismatches() -> None:
    publication, projection = approved_publication()
    publication["collections"][0] = None
    assert_collection_invalid(publication, projection, "expected object")

    publication, projection = approved_publication()
    publication["collections"][0]["slug"] = "Bad Slug"
    assert_collection_invalid(publication, projection, "slug: invalid")

    publication, projection = approved_publication()
    duplicate = copy.deepcopy(publication["collections"][0])
    duplicate["slug"] = "other-collection"
    publication["collections"].append(duplicate)
    assert_collection_invalid(publication, projection, "duplicate id or slug")

    publication, projection = approved_publication()
    second_collection = copy.deepcopy(projection["collections"][0])
    second_collection["collection_id"] = "collection.beta"
    second_collection["title"] = "Beta"
    projection["collections"].append(second_collection)
    duplicate_slug = copy.deepcopy(publication["collections"][0])
    duplicate_slug["collection_id"] = "collection.beta"
    publication["collections"].append(duplicate_slug)
    assert_collection_invalid(publication, projection, "duplicate id or slug")

    publication, projection = approved_publication()
    publication["collections"][0]["collection_id"] = "collection.missing"
    assert_collection_invalid(publication, projection, "missing from exact projection")

    publication, projection = approved_publication()
    projection["collections"][0]["availability"] = "withdrawn"
    assert_collection_invalid(publication, projection, "not fully available")

    publication, projection = approved_publication()
    publication["collections"][0]["publication_status"] = "withdrawn"
    assert_collection_invalid(publication, projection, "conflicts with projection")

    publication, projection = approved_publication()
    publication["collections"][0]["publication_status"] = "draft"
    assert_collection_invalid(publication, projection, "publication_status: invalid")


def test_collection_review_rejects_invalid_members() -> None:
    publication, projection = approved_publication()
    projection["collections"][0]["member_product_keys"] = None
    assert_collection_invalid(publication, projection, "every collection member")

    publication, projection = approved_publication()
    projection["collections"][0]["member_product_keys"] = ["programme.missing:1.0.0"]
    assert_collection_invalid(publication, projection, "every collection member")


def test_render_helpers_cover_withdrawn_empty_and_plural_states() -> None:
    publication, projection = approved_publication()
    publication["programmes"][0]["publication_status"] = "withdrawn"
    publication["programmes"][0]["price"] = None
    projection["products"][0]["availability"] = "withdrawn"
    rebind_projection(publication, projection)
    inputs = validate_inputs(publication, projection, AT)

    assert "First release in preparation" in render_landing_catalogue(inputs)
    assert "Withdrawn" in status_label("withdrawn")
    assert "Superseded" in status_label("superseded")

    product = copy.deepcopy(projection["products"][0])
    product["assets"] = []
    approval = copy.deepcopy(publication["programmes"][0])
    approval["faq"] = []
    html = render_programme(product, approval)
    assert "Not published" in html
    assert "No programme-specific FAQ" in html

    published, published_projection = approved_publication()
    published["programmes"][0]["price"]["tax_included"] = False
    html = render_programme(published_projection["products"][0], published["programmes"][0])
    assert "Tax treatment shown at purchase" in html

    plural_inputs = catalogue.CatalogueInputs(
        publication={
            "programmes": [],
            "collections": [published["collections"][0]],
        },
        projection={
            "products": [],
            "collections": [
                {
                    **published_projection["collections"][0],
                    "member_product_keys": ["one", "two"],
                }
            ],
        },
        at=AT,
    )
    assert "2 exact programme versions" in render_index(plural_inputs, "collections")


def test_landing_catalogue_replacement_requires_one_marker_pair() -> None:
    fragment = "<!-- catalogue-feature:start -->cards<!-- catalogue-feature:end -->"
    assert replace_landing_catalogue(f"before{fragment}after", fragment) == f"before{fragment}after"
    with pytest.raises(PublicationError, match="one catalogue feature marker pair"):
        replace_landing_catalogue("no markers", fragment)


_MARKED_REGIONS = [
    pytest.param(replace_landing_ctas, "catalogue-cta", "catalogue CTA", id="cta"),
    pytest.param(replace_landing_catalogue, "catalogue-feature", "catalogue feature", id="feature"),
]


@pytest.mark.parametrize(("replace_region", "marker", "name"), _MARKED_REGIONS)
@pytest.mark.parametrize(
    "layout",
    [
        pytest.param("{start}a", id="start-only"),
        pytest.param("a{end}", id="end-only"),
        pytest.param("{start}a{end}b{end}", id="second-end"),
        pytest.param("{start}a{start}b{end}", id="second-start"),
    ],
)
def test_marked_region_needs_exactly_one_start_and_one_end_marker(
    replace_region: Callable[[str, str], str], marker: str, name: str, layout: str
) -> None:
    """Each marker of the pair is counted on its own: a missing or doubled one is refused."""
    start, end = f"<!-- {marker}:start -->", f"<!-- {marker}:end -->"
    html = layout.format(start=start, end=end)
    with pytest.raises(PublicationError, match=f"expected one {name} marker pair"):
        replace_region(html, f"{start}new{end}")


@pytest.mark.parametrize(("replace_region", "marker", "name"), _MARKED_REGIONS)
def test_marked_region_refuses_an_end_marker_before_its_start(
    replace_region: Callable[[str, str], str], marker: str, name: str
) -> None:
    """Reversed markers fail with the documented publication error, not a bare ValueError."""
    start, end = f"<!-- {marker}:start -->", f"<!-- {marker}:end -->"
    with pytest.raises(PublicationError, match=f"the {name} end marker precedes its start marker"):
        replace_region(f"before{end}copy{start}after", f"{start}new{end}")


def test_disabled_page_inventory_and_missing_roots(tmp_path: Path) -> None:
    publication = json.loads((SITE / "data/public_catalogue.json").read_text(encoding="utf-8"))
    inputs = validate_inputs(publication, None, AT)
    assert set(expected_pages(inputs)) == {
        Path("programmes/index.html"),
        Path("collections/index.html"),
    }
    assert generated_files(tmp_path) == set()

    manual = tmp_path / "programmes/manual/index.html"
    manual.parent.mkdir(parents=True)
    manual.write_text("manual page", encoding="utf-8")
    assert generated_files(tmp_path) == set()

    site = tmp_path / "site"
    build(inputs, site)
    validate_output(inputs, site)
    assert not (site / "index.html").exists()


def test_build_removes_stale_generated_pages_even_with_nonempty_parent(tmp_path: Path) -> None:
    publication, projection = approved_publication()
    inputs = validate_inputs(publication, projection, AT)
    site = tmp_path / "site"
    shutil.copytree(SITE, site)
    stale = site / "programmes/stale/index.html"
    stale.parent.mkdir(parents=True)
    stale.write_text(catalogue.MARKER, encoding="utf-8")
    (stale.parent / "keep.txt").write_text("keep", encoding="utf-8")

    build(inputs, site)

    assert not stale.exists()
    assert (stale.parent / "keep.txt").is_file()


def test_validate_output_rejects_page_inventory_content_and_landing_drift(tmp_path: Path) -> None:
    publication, projection = approved_publication()
    inputs = validate_inputs(publication, projection, AT)
    site = tmp_path / "site"
    shutil.copytree(SITE, site)
    build(inputs, site)

    missing = site / "programmes/alpha-focus/index.html"
    missing.unlink()
    with pytest.raises(PublicationError, match="page set mismatch"):
        validate_output(inputs, site)
    build(inputs, site)

    missing.write_text(
        missing.read_text(encoding="utf-8").replace("Alpha Focus One", "Drift", 1),
        encoding="utf-8",
    )
    with pytest.raises(PublicationError, match="differs from manifest"):
        validate_output(inputs, site)
    build(inputs, site)

    landing = site / "index.html"
    landing.write_text(
        landing.read_text(encoding="utf-8").replace("Alpha Focus One", "Drift", 1), encoding="utf-8"
    )
    with pytest.raises(PublicationError, match="landing catalogue differs"):
        validate_output(inputs, site)
    build(inputs, site)

    landing.write_text(
        landing.read_text(encoding="utf-8").replace("Browse direct downloads", "Drift", 1),
        encoding="utf-8",
    )
    with pytest.raises(PublicationError, match="landing actions differ"):
        validate_output(inputs, site)


def test_load_inputs_covers_optional_projection_and_time(tmp_path: Path) -> None:
    disabled_path = tmp_path / "disabled.json"
    disabled_path.write_text(
        (SITE / "data/public_catalogue.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    disabled = load_inputs(Namespace(publication=disabled_path, projection=None, at=None))
    assert disabled.projection is None

    publication, projection = approved_publication()
    publication_path = tmp_path / "approved.json"
    projection_path = tmp_path / "projection.json"
    publication_path.write_text(json.dumps(publication), encoding="utf-8")
    projection_path.write_text(json.dumps(projection), encoding="utf-8")
    approved = load_inputs(
        Namespace(
            publication=publication_path,
            projection=projection_path,
            at="2026-08-26T12:00:00Z",
        )
    )
    assert approved.at == AT


def test_cli_main_build_validate_self_test_and_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    disabled_path = tmp_path / "disabled.json"
    disabled_path.write_text(
        (SITE / "data/public_catalogue.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    site = tmp_path / "site"

    monkeypatch.setattr(
        sys,
        "argv",
        [
            "public_catalogue_site.py",
            "build",
            "--publication",
            str(disabled_path),
            "--site",
            str(site),
            "--at",
            "2026-08-26T12:00:00Z",
        ],
    )
    assert main() == 0

    monkeypatch.setattr(sys, "argv", [*sys.argv[:1], "validate", *sys.argv[2:]])
    assert main() == 0

    publication, _ = approved_publication()
    approved_path = tmp_path / "approved.json"
    approved_path.write_text(json.dumps(publication), encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "public_catalogue_site.py",
            "self-test",
            "--publication",
            str(approved_path),
            "--projection",
            str(PROJECTION_FIXTURE),
            "--at",
            "2026-08-26T12:00:00Z",
        ],
    )
    assert main() == 0

    invalid_path = tmp_path / "invalid.json"
    invalid_path.write_text("{", encoding="utf-8")
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "public_catalogue_site.py",
            "validate",
            "--publication",
            str(invalid_path),
            "--site",
            str(site),
        ],
    )
    assert main() == 1


def test_module_entrypoint_exits_with_main_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    disabled_path = tmp_path / "disabled.json"
    disabled_path.write_text(
        (SITE / "data/public_catalogue.json").read_text(encoding="utf-8"), encoding="utf-8"
    )
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "public_catalogue_site.py",
            "build",
            "--publication",
            str(disabled_path),
            "--site",
            str(tmp_path / "site"),
            "--at",
            "2026-08-26T12:00:00Z",
        ],
    )

    with pytest.raises(SystemExit, match="0"):
        runpy.run_path(catalogue.__file__, run_name="__main__")


def test_public_site_gate_rejects_mislabeled_availability_primary(tmp_path: Path) -> None:
    """Reject a misleading preview CTA independently of the current sale state."""
    site = tmp_path / "site"
    shutil.copytree(SITE, site)
    publication = load_json(SITE / "data/public_catalogue.json")
    build(validate_inputs(publication, None, AT), site)
    assert validate_public_site(site) == []
    index = site / "index.html"
    index.write_text(
        index.read_text(encoding="utf-8").replace(
            "mailto:protoscience@anulum.li?subject=Fluctara%20first%20release",
            "/programmes/",
        ),
        encoding="utf-8",
    )

    errors = validate_public_site(site)
    assert any("fail-closed first-release availability path" in error for error in errors)


def test_public_site_gate_rejects_purchase_form_on_static_origin(tmp_path: Path) -> None:
    publication, projection = approved_publication()
    site = tmp_path / "site"
    shutil.copytree(SITE, site)
    build(validate_inputs(publication, projection, AT), site)
    programme = site / "programmes/alpha-focus/index.html"
    programme.write_text(
        programme.read_text(encoding="utf-8").replace(
            "https://api.fluctara.com/api/v1/public-purchases/checkout",
            "https://fluctara.com/api/v1/public-purchases/checkout",
        ),
        encoding="utf-8",
    )

    errors = validate_public_site(site)

    assert any("every purchase form must POST" in error for error in errors)


def test_public_site_gate_rejects_purchase_csp_without_api_origin(tmp_path: Path) -> None:
    publication, projection = approved_publication()
    site = tmp_path / "site"
    shutil.copytree(SITE, site)
    build(validate_inputs(publication, projection, AT), site)
    programme = site / "programmes/alpha-focus/index.html"
    programme.write_text(
        programme.read_text(encoding="utf-8").replace(
            "form-action 'self' https://api.fluctara.com https://polar.sh",
            "form-action 'self'",
        ),
        encoding="utf-8",
    )

    errors = validate_public_site(site)

    assert any("CSP must authorise the exact public API form origin" in error for error in errors)


def test_public_site_gate_rejects_purchase_csp_without_checkout_origin(tmp_path: Path) -> None:
    # The API answers the purchase form with a 303 to the provider checkout, and
    # browsers apply `form-action` to that redirect too. A page that authorises
    # only the API origin looks right and silently never reaches checkout.
    publication, projection = approved_publication()
    site = tmp_path / "site"
    shutil.copytree(SITE, site)
    build(validate_inputs(publication, projection, AT), site)
    programme = site / "programmes/alpha-focus/index.html"
    programme.write_text(
        programme.read_text(encoding="utf-8").replace(
            "form-action 'self' https://api.fluctara.com https://polar.sh",
            "form-action 'self' https://api.fluctara.com",
        ),
        encoding="utf-8",
    )

    errors = validate_public_site(site)

    assert any("provider checkout origin" in error for error in errors)


# --- build offers: what the page may say a session can be built from ---------

OFFERS_FIXTURE = ROOT / "operations/catalogue/build_offers.json"
PHASE_PLANS_FIXTURE = ROOT / "operations/catalogue/offer_phase_plans.json"
PREVIEWS_FIXTURE = ROOT / "operations/catalogue/offer_previews.json"


def test_programmes_hero_demo_uses_manifest_and_shared_player() -> None:
    """Publish a usable demo in the requested hero, only when a preview exists."""
    inputs = validate_inputs(load_json(SITE / "data/public_catalogue.json"), None, AT)
    previews = catalogue.validate_previews(load_json(PREVIEWS_FIXTURE))
    inputs = replace(inputs, previews=previews)
    html = catalogue.render_index(inputs, "programmes")
    demo = html.index('class="catalogue-demo"')
    assert html.index("<h1>Programmes</h1>") < demo < html.index("</section>", demo)
    assert html.count('id="preview-dialog"') == 1
    assert html.count('src="../js/preview.js"') == 1
    assert 'href="../css/preview.css"' in html
    assert previews["instant-calm"]["file"] in html
    assert 'data-preview-beat-hz="10"' in html
    assert "432 Hz carrier, 10 Hz beat" in html
    assert "Listen to the audio preview" in html
    assert "byte-for-byte" not in html
    assert "autoplay" not in html
    for missing in (replace(inputs, previews={}), inputs):
        kind = "programmes" if not missing.previews else "collections"
        without_demo = catalogue.render_index(missing, kind)
        assert "catalogue-demo" not in without_demo
        assert 'id="preview-dialog"' not in without_demo
        assert 'src="../js/preview.js"' not in without_demo


def offers_document() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(OFFERS_FIXTURE.read_text(encoding="utf-8")))


def test_shipped_offers_are_internally_consistent() -> None:
    """The registry the site actually publishes must satisfy its own rules."""

    offers = validate_offers(offers_document())
    assert len(offers) == 15
    assert len({offer["slug"] for offer in offers}) == 15


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (lambda d: d.__setitem__("schema_id", "other"), "unsupported schema"),
        (lambda d: d.__setitem__("generated_at", "not-a-time"), "invalid ISO date-time"),
        (lambda d: d.__setitem__("offer_state", "purchasable"), "expected one of"),
        (lambda d: d.__setitem__("offers", []), "non-empty array"),
        (lambda d: d.__setitem__("offers", {}), "non-empty array"),
        (lambda d: d.pop("offer_state"), "missing=..offer_state"),
        (lambda d: d.__setitem__("extra", 1), "extra=..extra"),
    ],
)
def test_offer_document_faults_fail_closed(mutate: Any, match: str) -> None:
    document = offers_document()
    mutate(document)
    with pytest.raises(PublicationError, match=match):
        validate_offers(document)


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (lambda o: o.__setitem__("beat_hz", 9.0), "not in the delta band"),
        (lambda o: o.__setitem__("band", "gamma"), "band: expected one of"),
        (lambda o: o.__setitem__("carrier_origin", "invented"), "unknown carrier origin"),
        (lambda o: o.__setitem__("difficulty", "expert"), "difficulty: expected one of"),
        (lambda o: o.__setitem__("minutes", 0), "minutes: expected a positive integer"),
        (lambda o: o.__setitem__("phases", -1), "phases: expected a positive integer"),
        (lambda o: o.__setitem__("phases", True), "phases: expected a positive integer"),
        (lambda o: o.__setitem__("beat_hz", 0), "beat_hz: expected a positive number"),
        (lambda o: o.__setitem__("carrier_hz", "440"), "carrier_hz: expected a positive number"),
        (lambda o: o.__setitem__("beat_hz", True), "beat_hz: expected a positive number"),
        (lambda o: o.__setitem__("carrier_hz", 1.0), "carrier must sit above the beat"),
        (lambda o: o.__setitem__("slug", "Not A Slug"), "expected a lower-case slug"),
        (lambda o: o.__setitem__("slug", 7), "expected a lower-case slug"),
        (lambda o: o.__setitem__("name", "  "), "expected a non-empty name"),
        (lambda o: o.__setitem__("name", None), "expected a non-empty name"),
        (lambda o: o.__setitem__("category", ""), "expected a non-empty category"),
        (lambda o: o.__setitem__("category", 3), "expected a non-empty category"),
        (lambda o: o.pop("band"), "missing=..band"),
    ],
)
def test_one_bad_offer_fails_the_whole_registry(mutate: Any, match: str) -> None:
    """A page that misdescribes one offer is not partly correct, it is wrong."""

    document = offers_document()
    mutate(document["offers"][0])
    with pytest.raises(PublicationError, match=match):
        validate_offers(document)


def test_a_duplicate_slug_is_refused() -> None:
    document = offers_document()
    document["offers"][1]["slug"] = document["offers"][0]["slug"]
    with pytest.raises(PublicationError, match="duplicate offer slug"):
        validate_offers(document)


def test_an_offer_must_be_an_object() -> None:
    document = offers_document()
    document["offers"][0] = "deep-sleep"
    with pytest.raises(PublicationError, match="expected an object"):
        validate_offers(document)


def test_rendered_offers_name_every_entry_and_only_cultural_carriers() -> None:
    """The carrier note is a disclosure, so it must not over- or under-claim."""

    offers = validate_offers(offers_document())
    html = render_build_offers(offers)
    for offer in offers:
        assert escape(str(offer["name"])) in html
    assert "440 Hz &mdash;" not in html
    assert "136.1 Hz, 174 Hz, 285 Hz, 396 Hz, 432 Hz, 528 Hz, 963 Hz" in html
    # The card is the landing page's `.intro-grid article`, so the only classes
    # of its own are the ones an offer needs.
    assert html.count('class="intro-grid offer-grid"') == 1
    # Each card is now the link to that offer's own page.
    assert html.count('class="offer-card"') == len(offers)
    for offer in offers:
        assert f'href="/programmes/{offer["slug"]}/"' in html
    assert html.count('class="offer-card-head"') == len(offers)
    assert html.count('class="offer-band"') == len(offers)
    assert "3 phases" in html
    assert "45 min" in html


def test_the_empty_shelf_notice_yields_to_the_offers() -> None:
    """A page listing fifteen starting points must not also say it is empty.

    The notice earns its place on a page with nothing else on it, and reads as a
    contradiction on a page that leads with what can be built. No offer carries a
    price or a purchase control, so nothing is claimed to be for sale either way.
    """

    publication = load_json(SITE / "data/public_catalogue.json")
    inputs = validate_inputs(publication, None, AT)
    with_offers = replace(inputs, offers=validate_offers(offers_document()))

    populated = render_index(with_offers, "programmes")
    assert "First release in preparation" not in populated
    assert "Join the availability list" not in populated

    # With nothing to show, the notice is still the right answer.
    bare = render_index(inputs, "programmes")
    assert "First release in preparation" in bare
    # And collections never carries offers, so it keeps the notice either way.
    assert "First release in preparation" in render_index(with_offers, "collections")


def test_the_programmes_page_carries_the_offers_and_collections_does_not() -> None:
    publication = load_json(SITE / "data/public_catalogue.json")
    inputs = validate_inputs(publication, None, AT)
    with_offers = replace(inputs, offers=validate_offers(offers_document()))
    assert "Starting points" in render_index(with_offers, "programmes")
    assert "Starting points" not in render_index(with_offers, "collections")
    assert "Starting points" not in render_index(inputs, "programmes")


def test_load_inputs_reads_offers_only_when_asked(tmp_path: Path) -> None:
    arguments = Namespace(
        publication=SITE / "data/public_catalogue.json",
        projection=None,
        offers=None,
        at="2026-08-26T12:00:00Z",
    )
    assert load_inputs(arguments).offers == []
    arguments.offers = OFFERS_FIXTURE
    assert len(load_inputs(arguments).offers) == 15


@pytest.mark.parametrize("state", ["preview", "on_sale"])
def test_collections_index_follows_individual_download_availability(
    tmp_path: Path, state: str
) -> None:
    """Build both release states without advertising unapproved bundles."""
    offers = offers_document()
    offers["offer_state"] = state
    manifest = tmp_path / "offers.json"
    manifest.write_text(json.dumps(offers), encoding="utf-8")
    inputs = load_inputs(
        Namespace(
            publication=SITE / "data/public_catalogue.json",
            projection=None,
            offers=manifest,
            phase_plans=PHASE_PLANS_FIXTURE,
            previews=PREVIEWS_FIXTURE,
            skus=ROOT / "operations/catalogue/offer_skus.json",
            at="2026-09-06T00:00:00Z",
        )
    )
    site = tmp_path / "site"
    build(inputs, site)
    validate_output(inputs, site)
    html = (site / "collections/index.html").read_text(encoding="utf-8")
    assert "<form" not in html
    if state == "on_sale":
        assert "Programme bundles are not available yet" in html
        assert f"buy {len(inputs.offers)} individual programmes now" in html
        assert 'href="/programmes/">Browse all programmes' in html
        assert "First release in preparation" not in html
    else:
        assert "First release in preparation" in html
        assert "individual programmes now" not in html


def test_shipped_offer_pages_render_their_phase_plans_and_measured_previews() -> None:
    publication = load_json(SITE / "data/public_catalogue.json")
    inputs = replace(
        validate_inputs(publication, None, AT),
        offers=validate_offers(offers_document()),
        plans=catalogue.validate_phase_plans(load_json(PHASE_PLANS_FIXTURE)),
        previews=catalogue.validate_previews(load_json(PREVIEWS_FIXTURE)),
    )

    pages = expected_pages(inputs)

    assert len(pages) == len(inputs.offers) + 2
    for offer in inputs.offers:
        page = pages[Path("programmes") / str(offer["slug"]) / "index.html"]
        assert "The full phase plan" in page
        assert page.count("<tr>") == int(offer["phases"]) + 1
        assert "Hear the main phase" in page
        assert "data-preview-beat-hz" in page


def test_offer_page_without_a_preview_says_so() -> None:
    offer = validate_offers(offers_document())[0]
    plans = catalogue.validate_phase_plans(load_json(PHASE_PLANS_FIXTURE))

    html = catalogue.render_offer_page(offer, plans[str(offer["slug"])], None)

    assert "No preview has been rendered for this programme yet." in html
    assert "data-preview-src" not in html


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (lambda d: d.pop("plans"), "missing=..plans"),
        (lambda d: d.__setitem__("schema_id", "other"), "unsupported schema"),
        (lambda d: d.__setitem__("plans", {}), "non-empty object"),
        (
            lambda d: next(iter(d["plans"].values())).__setitem__("phases", []),
            "expected phases",
        ),
        (
            lambda d: next(iter(d["plans"].values()))["phases"][0].pop("role"),
            "missing=..role",
        ),
    ],
)
def test_phase_plan_faults_fail_closed(mutate: Any, match: str) -> None:
    document = load_json(PHASE_PLANS_FIXTURE)
    mutate(document)

    with pytest.raises(PublicationError, match=match):
        catalogue.validate_phase_plans(document)


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (lambda d: d.pop("previews"), "missing=..previews"),
        (lambda d: d.__setitem__("schema_id", "other"), "unsupported schema"),
        (lambda d: d.__setitem__("previews", []), "non-empty array"),
        (lambda d: d["previews"][0].pop("file"), "missing=..file"),
        (
            lambda d: d["previews"][0].__setitem__("measured_beat_hz", 99.0),
            "measured beat does not match",
        ),
    ],
)
def test_preview_manifest_faults_fail_closed(mutate: Any, match: str) -> None:
    document = load_json(PREVIEWS_FIXTURE)
    mutate(document)

    with pytest.raises(PublicationError, match=match):
        catalogue.validate_previews(document)


def test_offer_pages_refuse_approved_slug_collisions_and_missing_plans() -> None:
    publication = load_json(SITE / "data/public_catalogue.json")
    offers = validate_offers(offers_document())
    plans = catalogue.validate_phase_plans(load_json(PHASE_PLANS_FIXTURE))
    base = validate_inputs(publication, None, AT)

    colliding_publication = copy.deepcopy(publication)
    colliding_publication["programmes"] = [{"slug": offers[0]["slug"]}]
    collision = replace(base, publication=colliding_publication, offers=[offers[0]], plans=plans)
    with pytest.raises(PublicationError, match="collides with an approved programme"):
        expected_pages(collision)

    missing = replace(base, offers=[offers[0]], plans={})
    with pytest.raises(PublicationError, match="has no exported phase plan"):
        expected_pages(missing)


def test_programmes_index_renders_inline_previews_even_without_instant_calm() -> None:
    """Keep the preview dialog mounted whenever any offer card exposes a preview."""
    publication = load_json(SITE / "data/public_catalogue.json")
    offers = validate_offers(offers_document())
    all_previews = catalogue.validate_previews(load_json(PREVIEWS_FIXTURE))
    only_sleep = {"deep-sleep-induction": all_previews["deep-sleep-induction"]}
    inputs = replace(
        validate_inputs(publication, None, AT),
        offers=offers,
        previews=only_sleep,
        offer_state="preview",
    )

    html = render_index(inputs, "programmes")

    assert 'id="preview-dialog"' in html
    assert 'src="../js/preview.js"' in html
    assert 'class="catalogue-demo"' not in html
    assert html.count("offer-card-preview") == 1
    assert 'class="offer-price"' not in html
    assert "Read the full plan" in html
    assert "View programme and buy" not in html


def test_built_landing_rejects_changed_featured_plan_link(tmp_path: Path) -> None:
    """Reject a built landing page whose featured plan link differs from the catalogue."""
    publication, projection = approved_publication()
    inputs = validate_inputs(publication, projection, AT)
    site = tmp_path / "site"
    shutil.copytree(SITE, site)
    build(inputs, site)
    validate_output(inputs, site)
    landing = site / "index.html"
    html = landing.read_text(encoding="utf-8")
    expected = 'data-sample-plan href="/sessions/"'
    assert html.count(expected) == 1
    landing.write_text(
        html.replace(expected, 'data-sample-plan href="/pricing/"'), encoding="utf-8"
    )

    with pytest.raises(PublicationError, match="featured sample plan link differs from catalogue"):
        validate_output(inputs, site)


@pytest.fixture
def measured_catalogue_args(tmp_path: Path) -> Namespace:
    """Load the same source manifests as Pages and isolate mutable release data."""
    offers = tmp_path / OFFERS_FIXTURE.name
    shutil.copyfile(OFFERS_FIXTURE, offers)
    release = OFFERS_FIXTURE.with_name("offer_releases.json")
    shutil.copyfile(release, tmp_path / release.name)
    return Namespace(
        publication=SITE / "data/public_catalogue.json",
        projection=None,
        offers=offers,
        phase_plans=PHASE_PLANS_FIXTURE,
        previews=PREVIEWS_FIXTURE,
        skus=ROOT / "operations/catalogue/offer_skus.json",
        at="2026-12-01T00:00:00Z",
    )


@pytest.mark.parametrize(
    ("field", "value", "error"),
    [
        ("minutes", 999, "do not match the programme"),
        ("measured_beat_hz", 999, "differs from the phase plan"),
        ("measured_beat_hz", "NaN", "differs from the phase plan"),
    ],
)
def test_build_rejects_mismatched_release_recapture(
    tmp_path: Path, measured_catalogue_args: Namespace, field: str, value: int | str, error: str
) -> None:
    manifest = tmp_path / "offer_releases.json"
    document = load_json(manifest)
    document["releases"][0][field] = value
    manifest.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(PublicationError, match=error):
        build(load_inputs(measured_catalogue_args), tmp_path / "site")


def test_catalogue_refuses_duplicate_audio_release(
    tmp_path: Path, measured_catalogue_args: Namespace
) -> None:
    manifest = tmp_path / "offer_releases.json"
    document = load_json(manifest)
    document["releases"].append(document["releases"][0])
    manifest.write_text(json.dumps(document), encoding="utf-8")
    with pytest.raises(PublicationError, match="duplicate audio release"):
        load_inputs(measured_catalogue_args)


def test_edition_record_only_attributes_a_digest_to_the_file_it_identifies(
    tmp_path: Path, measured_catalogue_args: Namespace
) -> None:
    previews = load_json(PREVIEWS_FIXTURE)
    item = previews["previews"][0]
    sample_digest = item.pop("sha256")
    path = tmp_path / "previews.json"
    path.write_text(json.dumps(previews), encoding="utf-8")
    measured_catalogue_args.previews = path
    inputs = load_inputs(measured_catalogue_args)
    site = tmp_path / "site"
    build(inputs, site)
    validate_output(inputs, site)
    slug = item["slug"]
    html = (site / "programmes" / slug / "index.html").read_text(encoding="utf-8")
    assert inputs.releases[slug]["formats"]["mp3_320_cbr"]["sha256"] in html
    assert sample_digest not in html
    assert "Public preview MP3</dt>" not in html


def test_catalogue_refuses_nonfinite_sample_measurement(
    tmp_path: Path, measured_catalogue_args: Namespace
) -> None:
    document = load_json(PREVIEWS_FIXTURE)
    document["previews"][0]["measured_beat_hz"] = "NaN"
    path = tmp_path / "previews.json"
    path.write_text(json.dumps(document), encoding="utf-8")
    measured_catalogue_args.previews = path
    with pytest.raises(PublicationError, match="measured beat does not match"):
        load_inputs(measured_catalogue_args)
