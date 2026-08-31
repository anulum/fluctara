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
from dataclasses import replace
from datetime import UTC, datetime
from html import escape
from pathlib import Path
from typing import Any, cast

import pytest
import tools.public_catalogue_site as catalogue
from jsonschema import Draft202012Validator, FormatChecker
from tools.public_catalogue_site import (
    PublicationError,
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
    assert "form-action 'self' https://api.fluctara.com" in html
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
        child.validator == "required" and "downloadable_artifact_sha256s" in child.validator_value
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


def test_landing_cta_replacement_requires_two_marker_pairs() -> None:
    fragment = "<!-- catalogue-cta:start -->actions<!-- catalogue-cta:end -->"
    template = f"before{fragment}middle{fragment}after"

    assert replace_landing_ctas(template, fragment) == template
    with pytest.raises(PublicationError, match="two catalogue CTA marker pairs"):
        replace_landing_ctas(fragment, fragment)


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
    invalid_values: list[tuple[object, str]] = [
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
            calculate_projection_digest(value)  # type: ignore[arg-type]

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

    mixed_assets = [None, {"role": "artwork", "artifact_sha256": "0" * 64}, *assets]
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
    site = tmp_path / "site"
    shutil.copytree(SITE, site)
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

    assert any("purchase form must POST once" in error for error in errors)


def test_public_site_gate_rejects_purchase_csp_without_api_origin(tmp_path: Path) -> None:
    publication, projection = approved_publication()
    site = tmp_path / "site"
    shutil.copytree(SITE, site)
    build(validate_inputs(publication, projection, AT), site)
    programme = site / "programmes/alpha-focus/index.html"
    programme.write_text(
        programme.read_text(encoding="utf-8").replace(
            "form-action 'self' https://api.fluctara.com",
            "form-action 'self'",
        ),
        encoding="utf-8",
    )

    errors = validate_public_site(site)

    assert any("CSP must authorise the exact public API form origin" in error for error in errors)


# --- build offers: what the page may say a session can be built from ---------

OFFERS_FIXTURE = ROOT / "operations/catalogue/build_offers.json"
PHASE_PLANS_FIXTURE = ROOT / "operations/catalogue/offer_phase_plans.json"
PREVIEWS_FIXTURE = ROOT / "operations/catalogue/offer_previews.json"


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


# --- opening the catalogue for sale ------------------------------------------
#
# The flip from ``preview`` to ``on_sale`` changes what fifteen pages assert
# about themselves, so the interesting tests here are the refusals: the ones
# that make a dishonest flip impossible rather than merely discouraged.

SKUS_FIXTURE = ROOT / "operations/catalogue/offer_skus.json"


def skus_document() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(SKUS_FIXTURE.read_text(encoding="utf-8")))


def approve_notices(monkeypatch: pytest.MonkeyPatch) -> None:
    """Stand in for the review that drops the ``-draft`` suffix."""

    monkeypatch.setattr(catalogue, "TERMS_VERSION", "2026-09-01")
    monkeypatch.setattr(catalogue, "STATUTORY_RIGHTS_NOTICE_VERSION", "2026-09-01")


def on_sale_inputs(monkeypatch: pytest.MonkeyPatch) -> catalogue.CatalogueInputs:
    approve_notices(monkeypatch)
    publication, projection = approved_publication()
    return replace(
        validate_inputs(publication, projection, AT),
        offers=catalogue.validate_offers(offers_document()),
        plans=catalogue.validate_phase_plans(
            json.loads(PHASE_PLANS_FIXTURE.read_text(encoding="utf-8"))
        ),
        previews=catalogue.validate_previews(
            json.loads(PREVIEWS_FIXTURE.read_text(encoding="utf-8"))
        ),
        offer_state="on_sale",
        skus=catalogue.validate_offer_skus(skus_document()),
    )


def test_every_shipped_offer_has_exactly_one_sellable_unit() -> None:
    """A catalogue that could be opened for sale with a gap would take orders it cannot fill."""

    skus = catalogue.validate_offer_skus(skus_document())
    slugs = {str(offer["slug"]) for offer in catalogue.validate_offers(offers_document())}

    assert set(skus) == slugs
    assert {sku["sku_id"] for sku in skus.values()} == {f"{slug}-audio" for slug in slugs}


def test_on_sale_is_refused_while_a_notice_is_still_a_draft() -> None:
    """Asking a buyer to waive withdrawal against an unapproved document is the failure."""

    offers = catalogue.validate_offers(offers_document())
    skus = catalogue.validate_offer_skus(skus_document())

    with pytest.raises(catalogue.PublicationError, match="not a draft"):
        catalogue.require_sale_preconditions(offers, skus)


def test_on_sale_is_refused_when_an_offer_has_no_sellable_unit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    approve_notices(monkeypatch)
    offers = catalogue.validate_offers(offers_document())
    skus = catalogue.validate_offer_skus(skus_document())
    skus.pop("zen-meditation")

    with pytest.raises(catalogue.PublicationError, match="zen-meditation"):
        catalogue.require_sale_preconditions(offers, skus)


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (lambda d: d.__setitem__("schema_id", "other"), "unsupported schema"),
        (lambda d: d.__setitem__("skus", []), "non-empty array"),
        (lambda d: d.__setitem__("skus", {}), "non-empty array"),
        (lambda d: d["skus"].append(copy.deepcopy(d["skus"][0])), "duplicate slug"),
        (lambda d: d["skus"][0].__setitem__("amount_minor", 0), "positive minor amount"),
        (lambda d: d["skus"][0].__setitem__("amount_minor", "700"), "positive minor amount"),
        (lambda d: d["skus"][0].__setitem__("entitles", []), "entitle a file"),
        (lambda d: d["skus"][0].__setitem__("entitles", "one"), "entitle a file"),
    ],
)
def test_offer_sku_faults_fail_closed(mutate: Any, match: str) -> None:
    """A sellable unit is what the checkout bills against, so every fault refuses."""

    document = skus_document()
    mutate(document)

    with pytest.raises(catalogue.PublicationError, match=match):
        catalogue.validate_offer_skus(document)


def test_preview_offer_page_carries_no_purchase_control() -> None:
    page = (SITE / "programmes/deep-sleep-induction/index.html").read_text(encoding="utf-8")

    assert "<!-- fluctara-offer-state: preview -->" in page
    assert "Nothing is on sale yet" in page
    assert 'class="purchase-form"' not in page


def test_on_sale_offer_page_sells_the_exact_unit_and_stops_saying_otherwise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pages = catalogue.expected_pages(on_sale_inputs(monkeypatch))
    page = pages[Path("programmes/deep-sleep-induction/index.html")]

    assert "<!-- fluctara-offer-state: on_sale -->" in page
    assert "Nothing is on sale yet" not in page
    assert page.count('class="purchase-form"') == 1
    assert 'action="https://api.fluctara.com/api/v1/public-purchases/checkout"' in page
    assert 'name="sku_id" value="deep-sleep-induction-audio"' in page
    # The price the page shows is the one the sellable unit carries, not a
    # second copy typed beside it.
    assert 'content="7.00"' in page
    for field in (
        "email",
        "locale",
        "terms_version",
        "media_licence_version",
        "statutory_rights_notice_version",
        "immediate_digital_delivery_requested",
        "statutory_rights_notice_acknowledged",
    ):
        assert f'name="{field}"' in page
    # A draft version must never reach a live control, even by rendering.
    assert "-draft" not in page


def test_on_sale_pages_pass_the_public_site_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    site = tmp_path / "site"
    shutil.copytree(SITE, site)
    for relative, html in catalogue.expected_pages(on_sale_inputs(monkeypatch)).items():
        target = site / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html, encoding="utf-8")

    assert validate_public_site(site) == []


def test_gate_refuses_an_offer_page_that_declares_no_sale_state(tmp_path: Path) -> None:
    site = tmp_path / "site"
    shutil.copytree(SITE, site)
    page = site / "programmes/deep-sleep-induction/index.html"
    page.write_text(
        page.read_text(encoding="utf-8").replace("<!-- fluctara-offer-state: preview -->", ""),
        encoding="utf-8",
    )

    assert any("exactly one sale state" in error for error in validate_public_site(site))


def test_gate_refuses_an_on_sale_offer_with_no_purchase_control(tmp_path: Path) -> None:
    """A page that says it is for sale and offers no way to buy is the quiet failure."""

    site = tmp_path / "site"
    shutil.copytree(SITE, site)
    page = site / "programmes/deep-sleep-induction/index.html"
    page.write_text(
        page.read_text(encoding="utf-8").replace(
            "<!-- fluctara-offer-state: preview -->",
            "<!-- fluctara-offer-state: on_sale -->",
        ),
        encoding="utf-8",
    )

    errors = validate_public_site(site)

    assert any("must carry its purchase control" in error for error in errors)
    assert any("still says nothing is on sale" in error for error in errors)


def test_published_media_licence_version_matches_the_package() -> None:
    """The Pages job runs a bare interpreter, so this constant is authored twice."""

    from fluctara.licensing.personal_use import LICENCE_VERSION

    assert catalogue.MEDIA_LICENCE_VERSION == LICENCE_VERSION
