# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Fail-closed public catalogue page generator
"""Build and validate public programme pages from exact approved catalogue truth."""

from __future__ import annotations

import argparse
import contextlib
import copy
import hashlib
import json
import math
import re
import sys
import tempfile
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from decimal import Decimal
from html import escape
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from tools.public_offer_content import (
    BAND_NOTES,
    CARRIER_NOTES,
    CARRIER_PRINCIPLE,
    OFFER_COPY,
    OFFER_STATE_NOTICES,
    PHASE_SHAPE_PRINCIPLE,
)
from tools.public_offer_skus import (
    PublicationError,
    validate_offer_skus,
)
from tools.public_offer_skus import (
    require_sale_preconditions as _require_sale_preconditions,
)
from tools.public_purchase_controls import (
    PUBLIC_PURCHASE_ENDPOINT,
    render_featured_downloads,
    render_preview_button,
)
from tools.public_purchase_controls import (
    render_offer_purchase as _render_offer_purchase,
)
from tools.public_site_shell import footer, navigation, page_head, preview_dialog
from tools.public_topic_content import (
    DRAFT_VERSION_SUFFIX,
    PRICE_TAX_NOTE,
    STATUTORY_RIGHTS_NOTICE_VERSION,
    TERMS_VERSION,
)
from tools.public_topic_content import MEDIA_LICENCE_VERSION as MEDIA_LICENCE_VERSION

MARKER = "<!-- generated-by: fluctara-public-catalogue-v2 -->"
#: A build offer is not a product. The page says so in its own bytes so the
#: gate never has to infer it — a product page that lost its Product markup
#: must fail, not quietly pass as an offer.
OFFER_PAGE_MARKER = "<!-- fluctara-page-kind: build-offer -->"
#: An offer page declares its sale state in its own bytes, for the same
#: reason it declares its kind: the gate must read what a page *is* rather
#: than infer it from what the page happens to be missing.
OFFER_STATE_MARKER = "<!-- fluctara-offer-state: {state} -->"
#: ``preview`` publishes the range; ``on_sale`` sells it. Nothing else.
OFFER_STATES = ("preview", "on_sale")
LANDING_START = "<!-- catalogue-feature:start -->"
LANDING_END = "<!-- catalogue-feature:end -->"
LANDING_CTA_START = "<!-- catalogue-cta:start -->"
LANDING_CTA_END = "<!-- catalogue-cta:end -->"
PUBLICATION_SCHEMA = "fluctara.public-catalogue-publication.v3"
PROJECTION_SCHEMA = "fluctara.catalogue-projection.v1"
OFFERS_SCHEMA = "fluctara.public-build-offers.v1"
PHASE_PLANS_SCHEMA = "fluctara.public-offer-phase-plans.v1"
PREVIEWS_SCHEMA = "fluctara.public-offer-previews.v1"
OFFER_KEYS = {
    "slug",
    "name",
    "band",
    "category",
    "phases",
    "minutes",
    "difficulty",
    "beat_hz",
    "carrier_hz",
    "carrier_origin",
}
#: Half-open, in ascending order and without gaps, so every beat lands in
#: exactly one band and a mislabelled offer cannot pass unnoticed.
OFFER_BANDS = {
    "delta": (0.5, 4.0),
    "theta": (4.0, 8.0),
    "alpha": (8.0, 13.0),
    "beta": (13.0, 30.0),
}
#: Where a carrier pitch comes from. Most of these are tuning traditions, not
#: measurements, and the page says so rather than letting the number imply a
#: mechanism it does not have.
OFFER_CARRIER_ORIGINS = {
    "concert_pitch": "concert pitch",
    "scientific_pitch": "scientific pitch",
    "natural_tuning": "natural-tuning claim",
    "solfeggio": "Solfeggio tradition",
    "cosmic_octave": "cosmic-octave tradition",
}
OFFER_DIFFICULTIES = {"beginner", "intermediate", "advanced"}
CULTURAL_ORIGINS = {"solfeggio", "cosmic_octave", "natural_tuning"}
DIGEST = re.compile(r"^[0-9a-f]{64}$")
SLUG = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
PROGRAMME_KEYS = {
    "product_key",
    "source_content_sha256",
    "slug",
    "publication_status",
    "reviewed_at",
    "expires_at",
    "claim_owner",
    "duration_minutes",
    "safety_summary",
    "accessibility_summary",
    "faq",
    "price",
    "owner_approved",
}
COLLECTION_KEYS = {
    "collection_id",
    "slug",
    "publication_status",
    "reviewed_at",
    "expires_at",
    "claim_owner",
    "owner_approved",
}
PRICE_KEYS = {
    "currency",
    "unit_amount_minor",
    "tax_included",
    "territory",
    "valid_from",
    "valid_until",
    "purchase_endpoint",
    "sku_id",
    "provider",
    "checkout_kind",
    "delivery_mode",
    "delivery_custody",
    "delivery_verified",
    "downloadable_artifact_sha256s",
    "owner_approved",
    "provider_product_created",
    "provider_price_created",
    "consumer_terms_reviewed",
    "media_licence_reviewed",
    "tax_reviewed",
    "purchase_recovery_verified",
    "terms_version",
    "media_licence_version",
    "statutory_rights_notice_version",
}


@dataclass(frozen=True)
class CatalogueInputs:
    publication: dict[str, Any]
    projection: dict[str, Any] | None
    at: datetime
    offers: list[dict[str, Any]] = field(default_factory=list)
    plans: dict[str, Any] = field(default_factory=dict)
    previews: dict[str, Any] = field(default_factory=dict)
    offer_state: str = "preview"
    skus: dict[str, Any] = field(default_factory=dict)
    releases: dict[str, Any] = field(default_factory=dict)


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise PublicationError(f"{path}: root must be an object")
    return value


def parse_time(value: Any, field: str) -> datetime:
    if not isinstance(value, str):
        raise PublicationError(f"{field}: expected ISO date-time string")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as error:
        raise PublicationError(f"{field}: invalid ISO date-time") from error
    if parsed.tzinfo is None:
        raise PublicationError(f"{field}: timezone is required")
    return parsed.astimezone(UTC)


def require_keys(value: dict[str, Any], expected: set[str], field: str) -> None:
    missing = sorted(expected - set(value))
    extra = sorted(set(value) - expected)
    if missing or extra:
        raise PublicationError(f"{field}: missing={missing}, extra={extra}")


def require_present(value: dict[str, Any], expected: set[str], field: str) -> None:
    """Require these keys, and allow others.

    Used for documents this repository generates itself, where a later field
    added by the exporter must not break a validator that has not caught up.
    ``require_keys`` stays exact for documents an outside party supplies.
    """

    missing = sorted(expected - set(value))
    if missing:
        raise PublicationError(f"{field}: missing={missing}")


def require_string(value: Any, field: str, *, maximum: int = 1000) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise PublicationError(f"{field}: expected non-empty string up to {maximum} chars")
    return value.strip()


def require_digest(value: Any, field: str) -> str:
    if not isinstance(value, str) or not DIGEST.fullmatch(value):
        raise PublicationError(f"{field}: expected lowercase SHA-256")
    return value


def calculate_projection_digest(projection: dict[str, Any]) -> str:
    payload = copy.deepcopy(projection)
    payload.pop("projection_sha256", None)
    products = payload.get("products")
    if not isinstance(products, list):
        raise PublicationError("projection.products: expected array")
    for index, product in enumerate(products):
        if not isinstance(product, dict):
            raise PublicationError(f"projection.products[{index}]: expected object")
        structured = product.get("structured_data")
        if not isinstance(structured, dict):
            raise PublicationError(f"projection.products[{index}].structured_data: expected object")
        if "@context" not in structured or "@type" not in structured:
            raise PublicationError(
                f"projection.products[{index}].structured_data: aliases are missing"
            )
        structured["context"] = structured.pop("@context")
        structured["type"] = structured.pop("@type")
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode()).hexdigest()


def validate_review(value: dict[str, Any], field: str, at: datetime) -> None:
    if value.get("owner_approved") is not True:
        raise PublicationError(f"{field}.owner_approved: must be true")
    require_string(value.get("claim_owner"), f"{field}.claim_owner", maximum=256)
    reviewed = parse_time(value.get("reviewed_at"), f"{field}.reviewed_at")
    expires = parse_time(value.get("expires_at"), f"{field}.expires_at")
    if reviewed > at:
        raise PublicationError(f"{field}: review is in the future")
    if expires <= at:
        raise PublicationError(f"{field}: approval is stale or expired")


def validate_price(
    value: Any, field: str, at: datetime, assets: list[dict[str, Any]]
) -> dict[str, Any] | None:
    if value is None:
        return None
    if not isinstance(value, dict):
        raise PublicationError(f"{field}: expected object or null")
    require_keys(value, PRICE_KEYS, field)
    if not all(
        value.get(key) is True
        for key in (
            "owner_approved",
            "provider_product_created",
            "provider_price_created",
            "delivery_verified",
            "consumer_terms_reviewed",
            "media_licence_reviewed",
            "tax_reviewed",
            "purchase_recovery_verified",
        )
    ):
        raise PublicationError(
            f"{field}: owner, provider, legal, tax, recovery, and delivery reviews must all be true"
        )
    if value.get("provider") != "polar":
        raise PublicationError(f"{field}.provider: only the reviewed Polar flow is allowed")
    if value.get("checkout_kind") != "guest_session":
        raise PublicationError(f"{field}.checkout_kind: must be guest_session")
    if value.get("delivery_mode") != "owner_controlled_passwordless_download":
        raise PublicationError(
            f"{field}.delivery_mode: must be owner_controlled_passwordless_download"
        )
    if value.get("delivery_custody") != "private_digest_addressed_filesystem":
        raise PublicationError(
            f"{field}.delivery_custody: must be private_digest_addressed_filesystem"
        )
    require_string(value.get("sku_id"), f"{field}.sku_id", maximum=128)
    for version_field in (
        "terms_version",
        "media_licence_version",
        "statutory_rights_notice_version",
    ):
        version = require_string(value.get(version_field), f"{field}.{version_field}", maximum=64)
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", version):
            raise PublicationError(f"{field}.{version_field}: invalid contract version")
    currency = value.get("currency")
    if not isinstance(currency, str) or not re.fullmatch(r"[A-Z]{3}", currency):
        raise PublicationError(f"{field}.currency: expected ISO-style currency")
    amount = value.get("unit_amount_minor")
    if not isinstance(amount, int) or isinstance(amount, bool) or amount < 0:
        raise PublicationError(f"{field}.unit_amount_minor: expected non-negative integer")
    if not isinstance(value.get("tax_included"), bool):
        raise PublicationError(f"{field}.tax_included: expected boolean")
    if not isinstance(value.get("territory"), str) or not re.fullmatch(
        r"[A-Z]{2}", value["territory"]
    ):
        raise PublicationError(f"{field}.territory: expected country code")
    valid_from = parse_time(value.get("valid_from"), f"{field}.valid_from")
    valid_until = parse_time(value.get("valid_until"), f"{field}.valid_until")
    if valid_from > at or valid_until <= at:
        raise PublicationError(f"{field}: price is not currently valid")
    purchase_endpoint = require_string(value.get("purchase_endpoint"), f"{field}.purchase_endpoint")
    try:
        parsed = urlparse(purchase_endpoint)
        _ = parsed.port
    except ValueError as error:
        raise PublicationError(f"{field}.purchase_endpoint: invalid URL authority") from error
    if purchase_endpoint != PUBLIC_PURCHASE_ENDPOINT:
        raise PublicationError(
            f"{field}.purchase_endpoint: must be the exact Fluctara public purchase endpoint"
        )
    downloadable_digests = value.get("downloadable_artifact_sha256s")
    if not isinstance(downloadable_digests, list) or not 1 <= len(downloadable_digests) <= 32:
        raise PublicationError(f"{field}.downloadable_artifact_sha256s: expected 1 to 32 digests")
    verified_digests = [
        require_digest(digest, f"{field}.downloadable_artifact_sha256s[{index}]")
        for index, digest in enumerate(downloadable_digests)
    ]
    if len(set(verified_digests)) != len(verified_digests):
        raise PublicationError(f"{field}.downloadable_artifact_sha256s: duplicate digest")
    eligible_digests = [
        asset.get("artifact_sha256")
        for asset in assets
        if isinstance(asset, dict) and asset.get("role") in {"source_master", "encoded_variant"}
    ]
    if verified_digests != eligible_digests:
        raise PublicationError(
            f"{field}.downloadable_artifact_sha256s: must equal the complete ordered "
            "published audio asset set"
        )
    return value


def validate_offers(document: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the build offers, refusing any that misdescribes itself.

    These are not approved artefacts and are deliberately not routed through the
    catalogue approval path: nothing here is a file anyone can buy. What the
    page does assert about each one — its band, its length, the pitch it is
    built on — has to be true, so each claim is checked against the numbers
    beside it rather than trusted.
    """

    require_keys(
        document,
        {"schema_id", "generated_at", "offer_state", "offers"},
        "offers",
    )
    if document.get("schema_id") != OFFERS_SCHEMA:
        raise PublicationError("offers.schema_id: unsupported schema")
    parse_time(document.get("generated_at"), "offers.generated_at")
    if document.get("offer_state") not in OFFER_STATES:
        raise PublicationError(f"offers.offer_state: expected one of {list(OFFER_STATES)}")
    offers = document.get("offers")
    if not isinstance(offers, list) or not offers:
        raise PublicationError("offers.offers: expected a non-empty array")

    seen: set[str] = set()
    for index, offer in enumerate(offers):
        where = f"offers.offers[{index}]"
        if not isinstance(offer, dict):
            raise PublicationError(f"{where}: expected an object")
        require_keys(offer, OFFER_KEYS, where)
        slug = offer["slug"]
        if not isinstance(slug, str) or not SLUG.match(slug):
            raise PublicationError(f"{where}.slug: expected a lower-case slug")
        if slug in seen:
            raise PublicationError(f"{where}.slug: duplicate offer slug {slug}")
        seen.add(slug)
        if not isinstance(offer["name"], str) or not offer["name"].strip():
            raise PublicationError(f"{where}.name: expected a non-empty name")
        if not isinstance(offer["category"], str) or not offer["category"].strip():
            raise PublicationError(f"{where}.category: expected a non-empty category")
        if offer["difficulty"] not in OFFER_DIFFICULTIES:
            raise PublicationError(
                f"{where}.difficulty: expected one of {sorted(OFFER_DIFFICULTIES)}"
            )
        if offer["carrier_origin"] not in OFFER_CARRIER_ORIGINS:
            raise PublicationError(f"{where}.carrier_origin: unknown carrier origin")
        band = offer["band"]
        if band not in OFFER_BANDS:
            raise PublicationError(f"{where}.band: expected one of {sorted(OFFER_BANDS)}")
        for name in ("phases", "minutes"):
            value = offer[name]
            if not isinstance(value, int) or isinstance(value, bool) or value < 1:
                raise PublicationError(f"{where}.{name}: expected a positive integer")
        for name in ("beat_hz", "carrier_hz"):
            value = offer[name]
            if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
                raise PublicationError(f"{where}.{name}: expected a positive number")
        lower, upper = OFFER_BANDS[band]
        if not lower <= float(offer["beat_hz"]) < upper:
            raise PublicationError(
                f"{where}: a {offer['beat_hz']} Hz beat is not in the {band} band"
            )
        if float(offer["carrier_hz"]) <= float(offer["beat_hz"]):
            raise PublicationError(f"{where}: the carrier must sit above the beat")
    return offers


def validate_inputs(
    publication: dict[str, Any], projection: dict[str, Any] | None, at: datetime
) -> CatalogueInputs:
    require_keys(
        publication,
        {
            "schema_id",
            "publication_state",
            "generated_at",
            "source_projection_sha256",
            "programmes",
            "collections",
        },
        "publication",
    )
    if publication.get("schema_id") != PUBLICATION_SCHEMA:
        raise PublicationError("publication.schema_id: unsupported schema")
    parse_time(publication.get("generated_at"), "publication.generated_at")
    programmes = publication.get("programmes")
    collections = publication.get("collections")
    if not isinstance(programmes, list) or not isinstance(collections, list):
        raise PublicationError("publication programmes and collections must be arrays")
    state = publication.get("publication_state")
    if state == "disabled":
        if publication.get("source_projection_sha256") is not None:
            raise PublicationError("disabled publication must not bind a projection")
        if programmes or collections:
            raise PublicationError("disabled publication must contain zero objects")
        if projection is not None:
            raise PublicationError("disabled publication must not receive a projection")
        return CatalogueInputs(publication, None, at)
    if state != "approved":
        raise PublicationError("publication.publication_state: expected disabled or approved")
    if projection is None:
        raise PublicationError("approved publication requires a catalogue projection")
    if projection.get("schema_id") != PROJECTION_SCHEMA:
        raise PublicationError("projection.schema_id: unsupported schema")
    projection_digest = require_digest(projection.get("projection_sha256"), "projection.digest")
    if calculate_projection_digest(projection) != projection_digest:
        raise PublicationError("projection digest does not match canonical projection content")
    if publication.get("source_projection_sha256") != projection_digest:
        raise PublicationError("publication does not bind the exact projection digest")
    if any(
        projection.get(field) is not False
        for field in ("pricing_experiment_active", "personalized_pricing", "provider_mutation")
    ):
        raise PublicationError("projection contains prohibited active commercial/provider state")

    product_map: dict[str, dict[str, Any]] = {}
    for product in projection.get("products", []):
        key = f"{product.get('programme_id')}:{product.get('version')}"
        if key in product_map:
            raise PublicationError(f"projection.products: duplicate {key}")
        product_map[key] = product
    collection_map = {
        item.get("collection_id"): item
        for item in projection.get("collections", [])
        if isinstance(item, dict)
    }

    approved_keys: set[str] = set()
    approved_slugs: set[str] = set()
    for index, approval in enumerate(programmes):
        field = f"publication.programmes[{index}]"
        if not isinstance(approval, dict):
            raise PublicationError(f"{field}: expected object")
        require_keys(approval, PROGRAMME_KEYS, field)
        validate_review(approval, field, at)
        key = require_string(approval.get("product_key"), f"{field}.product_key", maximum=128)
        slug = require_string(approval.get("slug"), f"{field}.slug", maximum=96)
        if not SLUG.fullmatch(slug):
            raise PublicationError(f"{field}.slug: invalid")
        if key in approved_keys or slug in approved_slugs:
            raise PublicationError(f"{field}: duplicate key or slug")
        approved_keys.add(key)
        approved_slugs.add(slug)
        product = product_map.get(key)
        if product is None:
            raise PublicationError(f"{field}: product is missing from exact projection")
        if approval.get("source_content_sha256") != product.get("source_content_sha256"):
            raise PublicationError(f"{field}: source content digest mismatch")
        status = approval.get("publication_status")
        availability = product.get("availability")
        if status == "published" and (
            availability != "available"
            or product.get("eligibility", {}).get("eligible") is not True
        ):
            raise PublicationError(f"{field}: published product is not eligible and available")
        if status == "withdrawn" and availability != "withdrawn":
            raise PublicationError(f"{field}: withdrawn approval does not match projection")
        if status == "superseded" and availability != "superseded":
            raise PublicationError(f"{field}: superseded approval does not match projection")
        if status not in {"published", "withdrawn", "superseded"}:
            raise PublicationError(f"{field}.publication_status: invalid")
        duration = approval.get("duration_minutes")
        if not isinstance(duration, int) or isinstance(duration, bool) or not 1 <= duration <= 1440:
            raise PublicationError(f"{field}.duration_minutes: expected 1..1440")
        require_string(approval.get("safety_summary"), f"{field}.safety_summary")
        require_string(approval.get("accessibility_summary"), f"{field}.accessibility_summary")
        faq = approval.get("faq")
        if not isinstance(faq, list) or len(faq) > 12:
            raise PublicationError(f"{field}.faq: expected up to 12 entries")
        for faq_index, item in enumerate(faq):
            if not isinstance(item, dict):
                raise PublicationError(f"{field}.faq[{faq_index}]: expected object")
            require_keys(item, {"question", "answer"}, f"{field}.faq[{faq_index}]")
            require_string(item.get("question"), f"{field}.faq[{faq_index}].question", maximum=240)
            require_string(item.get("answer"), f"{field}.faq[{faq_index}].answer")
        assets = product.get("assets")
        if not isinstance(assets, list):
            raise PublicationError(f"{field}: product assets must be an array")
        price = validate_price(approval.get("price"), f"{field}.price", at, assets)
        if status != "published" and price is not None:
            raise PublicationError(f"{field}: non-published product cannot have a price")

    approved_collection_ids: set[str] = set()
    approved_collection_slugs: set[str] = set()
    for index, approval in enumerate(collections):
        field = f"publication.collections[{index}]"
        if not isinstance(approval, dict):
            raise PublicationError(f"{field}: expected object")
        require_keys(approval, COLLECTION_KEYS, field)
        validate_review(approval, field, at)
        collection_id = require_string(
            approval.get("collection_id"), f"{field}.collection_id", maximum=128
        )
        slug = require_string(approval.get("slug"), f"{field}.slug", maximum=96)
        if not SLUG.fullmatch(slug):
            raise PublicationError(f"{field}.slug: invalid")
        if collection_id in approved_collection_ids or slug in approved_collection_slugs:
            raise PublicationError(f"{field}: duplicate id or slug")
        approved_collection_ids.add(collection_id)
        approved_collection_slugs.add(slug)
        collection = collection_map.get(collection_id)
        if collection is None:
            raise PublicationError(f"{field}: collection missing from exact projection")
        status = approval.get("publication_status")
        if status == "published" and collection.get("availability") != "available":
            raise PublicationError(f"{field}: published collection is not fully available")
        if status == "withdrawn" and collection.get("availability") == "available":
            raise PublicationError(f"{field}: withdrawn collection conflicts with projection")
        if status not in {"published", "withdrawn"}:
            raise PublicationError(f"{field}.publication_status: invalid")
        members = collection.get("member_product_keys", [])
        if not isinstance(members, list) or any(member not in approved_keys for member in members):
            raise PublicationError(f"{field}: every collection member requires programme approval")
    return CatalogueInputs(publication, projection, at)


def status_label(status: str) -> str:
    labels = {
        "published": ("status-implemented", "Available"),
        "withdrawn": ("status-boundary", "Withdrawn"),
        "superseded": ("status-unavailable", "Superseded"),
    }
    css_class, label = labels[status]
    return f'<span class="status-pill {css_class}">{label}</span>'


def product_key(product: dict[str, Any]) -> str:
    return f"{product['programme_id']}:{product['version']}"


def format_price(price: dict[str, Any]) -> str:
    amount = Decimal(price["unit_amount_minor"]) / Decimal(100)
    return f"{price['currency']} {amount:.2f}"


def render_landing_catalogue(inputs: CatalogueInputs) -> str:
    """Render the landing catalogue shelf from the exact publication authority."""
    cards: list[str] = []
    if inputs.offer_state == "on_sale" and inputs.offers:
        require_sale_preconditions(inputs.offers, inputs.skus)
        cards.append(render_featured_downloads(inputs.offers, inputs.skus, inputs.previews))
    if inputs.projection is not None:
        products = {product_key(item): item for item in inputs.projection["products"]}
        for approval in inputs.publication["programmes"]:
            if approval["publication_status"] != "published":
                continue
            product = products[approval["product_key"]]
            price = approval["price"]
            price_line = (
                f'<p class="catalogue-feature-price">{escape(format_price(price))} '
                f"<span>&middot; {approval['duration_minutes']} min</span></p>"
                if price is not None
                else '<p class="catalogue-feature-price">Public price not approved</p>'
            )
            cards.append(
                '<article class="catalogue-feature-card">\n'
                '  <div class="catalogue-card-head">'
                f"{status_label(approval['publication_status'])}<span "
                f"""class="catalogue-version">v{escape(product["version"])}</span></div>\n"""
                f"  <h3>{escape(product['name'])}</h3>\n"
                f"  <p>{escape(product['description'])}</p>\n"
                f"  {price_line}\n"
                '  <a class="text-link" href="/programmes/'
                f"""{escape(approval["slug"], quote=True)}/">View files and purchase """
                'details <span aria-hidden="true">&rarr;</span></a>\n'
                "</article>"
            )
    if not cards:
        cards.append(
            '<article class="catalogue-feature-card catalogue-feature-empty">\n'
            '  <div class="release-preview-copy">\n'
            '    <span class="status-pill status-unavailable">First release in '
            "preparation</span>\n"
            "    <h3>The direct-download shelf opens only with an exact approved "
            "file</h3>\n"
            "    <p>Only reviewed programmes with a current price, tested guest "
            "checkout, verified private-object delivery, and matching file digest appear "
            "here. No draft product or invented price is substituted.</p>\n"
            '    <a class="text-link" '
            'href="mailto:protoscience@anulum.li?subject=Fluctara%20first%20release" '
            'data-conversion="programme-updates">Join the first-release list <span '
            'aria-hidden="true">&rarr;</span></a>\n'
            "  </div>\n"
            '  <dl class="release-preview" aria-label="Fields published for every '
            'approved release">\n'
            "    <div><dt>Version</dt><dd>Published at release</dd></div>\n"
            "    <div><dt>Format</dt><dd>Exact codec + container</dd></div>\n"
            "    <div><dt>File identity</dt><dd>Full SHA-256 digest</dd></div>\n"
            "    <div><dt>Delivery</dt><dd>Passwordless private download</dd></div>\n"
            "  </dl>\n"
            "</article>"
        )
    return f"{LANDING_START}\n{''.join(cards)}\n{LANDING_END}"


def render_landing_cta(inputs: CatalogueInputs) -> str:
    """Render landing actions without implying that an unavailable offer exists."""
    has_sale_offers = inputs.offer_state == "on_sale" and bool(inputs.offers)
    if has_sale_offers:
        require_sale_preconditions(inputs.offers, inputs.skus)
    has_published_programme = any(
        approval["publication_status"] == "published"
        for approval in inputs.publication["programmes"]
    )
    has_direct_offer = any(
        approval["publication_status"] == "published" and approval["price"] is not None
        for approval in inputs.publication["programmes"]
    )
    if has_direct_offer or has_sale_offers:
        primary = (
            '<a href="/programmes/" class="btn btn-primary" '
            'data-conversion="explore-programmes">Browse direct downloads</a>'
        )
        secondary = '<a href="/technology/" class="btn btn-outline">Review the technology</a>'
    elif has_published_programme:
        primary = (
            '<a href="/programmes/" class="btn btn-primary" '
            'data-conversion="explore-programmes">Review published programmes</a>'
        )
        secondary = (
            "<a "
            'href="mailto:protoscience@anulum.li?subject=Fluctara%20purchase%20availability" '
            'class="btn btn-outline" data-conversion="programme-updates">Ask when '
            "purchase opens</a>"
        )
    else:
        primary = (
            '<a href="mailto:protoscience@anulum.li?subject=Fluctara%20first%20release" '
            'class="btn btn-primary" data-conversion="programme-updates">Join the '
            "first-release list</a>"
        )
        secondary = (
            '<a href="#release-standard" class="btn btn-outline">Preview the release standard</a>'
        )
    return f"{LANDING_CTA_START}\n{primary}\n{secondary}\n{LANDING_CTA_END}"


def link_sample_plan(html: str, inputs: CatalogueInputs) -> str:
    """Point the hero to the featured edition only while that page is generated."""
    if any(offer["slug"] == "instant-calm" for offer in inputs.offers):
        href, label = "/programmes/instant-calm/", "Explore the session plan"
    else:
        href, label = "/sessions/", "How sessions work"
    return re.sub(
        r'data-sample-plan href="[^"]*">[^<]*',
        f'data-sample-plan href="{href}">{label} ',
        html,
    )


def _replace_marker_pair(
    html: str, start_marker: str, end_marker: str, fragment: str, name: str
) -> str:
    """Replace the region from ``start_marker`` through ``end_marker`` with ``fragment``.

    Raises ``PublicationError`` unless each marker occurs exactly once, the start
    before the end, so a damaged template never publishes a half-replaced page.
    """
    if html.count(start_marker) != 1 or html.count(end_marker) != 1:
        raise PublicationError(f"site/index.html: expected one {name} marker pair")
    start = html.index(start_marker)
    end = html.find(end_marker, start)
    if end < 0:
        raise PublicationError(f"site/index.html: the {name} end marker precedes its start marker")
    return html[:start] + fragment + html[end + len(end_marker) :]


def replace_landing_catalogue(html: str, fragment: str) -> str:
    """Replace exactly one generated landing shelf without touching editorial copy."""
    return _replace_marker_pair(html, LANDING_START, LANDING_END, fragment, "catalogue feature")


def replace_landing_ctas(html: str, fragment: str) -> str:
    """Replace the generated landing action group with one authority state."""
    return _replace_marker_pair(html, LANDING_CTA_START, LANDING_CTA_END, fragment, "catalogue CTA")


def render_build_offers(
    offers: list[dict[str, Any]],
    *,
    previews: dict[str, dict[str, Any]] | None = None,
    skus: dict[str, Any] | None = None,
    offer_state: str = "preview",
) -> str:
    """Render the starting points a build is configured from, one card each."""

    cards: list[str] = []
    for offer in offers:
        slug = str(offer["slug"])
        beat = f"{float(offer['beat_hz']):g}"
        carrier = f"{float(offer['carrier_hz']):g}"
        phases = offer["phases"]
        meta = " &middot; ".join(
            (
                escape(str(offer["category"])),
                f"{phases} phase" + ("" if phases == 1 else "s"),
                f"{offer['minutes']} min",
                escape(str(offer["difficulty"])),
            )
        )
        href = f"/programmes/{escape(slug, quote=True)}/"
        copy = OFFER_COPY.get(slug)
        context = f"<p>{escape(copy.lede)}</p>" if copy else ""
        variants = skus.get(slug) if offer_state == "on_sale" and skus else None
        price_line = ""
        more_label = "Read the full plan"
        if variants is not None:
            audio = escape(str(variants["audio"]["price_label"]))
            video = escape(str(variants["audiovisual"]["price_label"]))
            price_line = (
                f'<p class="offer-price">Audio {audio} &middot; Audio + video {video}</p>'
                f'<p class="offer-price-tax">{escape(PRICE_TAX_NOTE)}</p>'
            )
            more_label = "View programme and buy"
        preview = previews.get(slug) if previews else None
        preview_btn = (
            render_preview_button(offer, preview, extra_class="offer-card-preview")
            if preview is not None
            else ""
        )
        cards.append(
            f'''<article class="offer-card" data-minutes="{int(offer["minutes"])}"><div '''
            f'''class="offer-card-head"><h3><a href="{href}">{escape(str(offer["name"]))}'''
            f"""</a></h3><span class="offer-band">{escape(str(offer["band"]).title())}"""
            f'</span></div>{context}<p class="offer-meta">{meta}</p><p class="offer-freq">'
            f"{beat} Hz beat &middot; {carrier} Hz carrier</p>{price_line}<div "
            f'class="offer-card-actions">{preview_btn}<a class="offer-more" href="{href}">'
            f'{more_label} <span aria-hidden="true">&rarr;</span></a></div></article>'
        )
    cultural = sorted(
        {
            f"{float(offer['carrier_hz']):g} Hz"
            for offer in offers
            if offer["carrier_origin"] in CULTURAL_ORIGINS
        },
        key=lambda item: float(item.split(" ")[0]),
    )
    cultural_text = ", ".join(cultural)
    return (
        '<section class="container" aria-labelledby="offer-title">\n'
        '<header class="section-intro">\n'
        '<p class="eyebrow"><span>02</span> Starting points</p>\n'
        '<h2 id="offer-title">Fifteen ways in.</h2>\n'
        "<p>Programme names draw on listening occasions, contemplative imagery and modern "
        "tuning traditions. Each card explains what you will hear. Explore the phase plans "
        "and try their 30-second previews here. A preview is not an offer for sale: each "
        "programme page shows whether an exact prepared edition is available to buy. The "
        "band and beat describe the audio construction; the duration and phase plan "
        "distinguish the programmes. Custom duration and beat choices belong to the "
        "application, not to these fixed downloads. Nothing here claims an outcome, and none "
        "of it is a medical device.</p>\n"
        "</header>\n"
        '<script src="/js/catalogue-duration.js" defer></script>\n'
        '<div id="duration-filter" hidden>\n'
        '<label for="session-length">Session length</label>\n'
        '<select id="session-length"><option value="all">All durations</option><option '
        'value="short">Up to 15 minutes</option><option value="medium">16–30 '
        'minutes</option><option value="long">Over 30 minutes</option></select>\n'
        '<output for="session-length" aria-live="polite"></output>\n'
        "</div>\n"
        f"""<div class="intro-grid offer-grid">{"".join(cards)}</div>\n"""
        "<p>The carrier is the pitch you hear. The binaural difference lives between the "
        "ears and is set by the beat, so the carrier is a tonal choice rather than a "
        "functional one. Several of these carriers come from tuning traditions rather than "
        f"from measurement &mdash; {escape(cultural_text)} &mdash; and they are recorded here "
        "as cultural context because that is what they are.</p>\n"
        "</section>\n"
    )


def render_index(inputs: CatalogueInputs, kind: str) -> str:
    """Render a catalogue index with a manifest-backed programme preview.

    Parameters
    ----------
    inputs : CatalogueInputs
        Validated publication, offers and preview manifests.
    kind : str
        Catalogue family: ``programmes`` or ``collections``.

    Returns
    -------
    str
        Complete HTML; the player assets appear for programmes when any preview
        is present, and the hero demo appears when the Instant Calm preview is
        present.
    """
    is_programmes = kind == "programmes"
    approvals = inputs.publication["programmes" if is_programmes else "collections"]
    title = (
        "Programmes — Structured Audio Sessions to Download — Fluctara"
        if is_programmes
        else "Collections — Programme Bundles in Preparation — Fluctara"
    )
    noun = "programme" if is_programmes else "collection"
    description = (
        (
            "Review approved Fluctara programmes with exact versions, formats, "
            "direct-download availability, evidence, safety, and accessibility."
        )
        if is_programmes
        else "Review approved Fluctara collections and the exact programme versions they contain."
    )
    cards: list[str] = []
    if inputs.projection is not None:
        source = inputs.projection["products" if is_programmes else "collections"]
        source_key = "product_key" if is_programmes else "collection_id"
        source_map = {
            product_key(item) if is_programmes else item["collection_id"]: item for item in source
        }
        for approval in approvals:
            item = source_map[approval[source_key]]
            item_title = item["name"] if is_programmes else item["title"]
            summary = (
                item["description"]
                if is_programmes
                else (
                    f"{len(item['member_product_keys'])} exact programme version"
                    + ("" if len(item["member_product_keys"]) == 1 else "s")
                )
            )
            cards.append(
                '<article class="catalogue-card">\n'
                f"  {status_label(approval['publication_status'])}\n"
                f"""  <h2><a href="/{kind}/{escape(approval["slug"], quote=True)}/">"""
                f"{escape(item_title)}</a></h2>\n"
                f"  <p>{escape(summary)}</p>\n"
                f'  <a class="text-link" href="/{kind}/'
                f"""{escape(approval["slug"], quote=True)}/">Review exact {noun} details """
                '<span aria-hidden="true">&rarr;</span></a>\n'
                "</article>"
            )
    # Rendered before the grid: this page answers what a session can be built
    # from, and the shelf of approved files is the smaller half of it.
    offers_section = (
        render_build_offers(
            inputs.offers,
            previews=inputs.previews,
            skus=inputs.skus,
            offer_state=inputs.offer_state,
        )
        if is_programmes and inputs.offers
        else ""
    )
    # The empty-state card exists so a page with nothing on it says so rather
    # than looking broken. A page that leads with fifteen starting points is not
    # that page, and the notice contradicts what sits above it. The publication
    # boundary further down still states that nothing is approved.
    if not cards and not is_programmes and inputs.offer_state == "on_sale" and inputs.offers:
        description = (
            "Programme bundles are in preparation. Until they open, each Fluctara programme can be "
            "bought on its own, as Audio or Audio + video, after a 30-second preview."
        )
        cards.append(
            '<section class="catalogue-empty" aria-labelledby="empty-title">\n'
            '  <div><span class="status-pill status-unavailable">Collections in '
            "preparation</span>\n"
            '  <h2 id="empty-title">Start with an individual programme</h2>\n'
            "  <p>Programme bundles are not available yet. You can buy "
            f"{len(inputs.offers)} individual programmes now, each as Audio or Audio + "
            "video. Choose a programme to hear a preview, review its full plan, and see "
            "the download options and price.</p>\n"
            '  <a class="text-link" href="/programmes/">Browse all programmes <span '
            'aria-hidden="true">&rarr;</span></a></div>\n'
            '  <aside class="catalogue-empty-next" aria-label="About programme '
            'downloads"><strong>No subscription required</strong><p>Purchase a programme '
            "and receive a one-use download link by email. Already bought a "
            "download?</p><a "
            'href="https://api.fluctara.com/api/v1/public-purchases/recover">Access my '
            "purchases</a></aside>\n"
            "</section>"
        )
    elif not cards and not offers_section:
        cards.append(
            '<section class="catalogue-empty" aria-labelledby="empty-title">\n'
            '  <div><span class="status-pill status-unavailable">First release in '
            "preparation</span>\n"
            f'  <h2 id="empty-title">No public {noun}s are currently approved</h2>\n'
            "  <p>We publish only exact, reviewed catalogue objects. No draft, "
            "experiment, private record, future plan, price, or purchase action is "
            "presented as available.</p>\n"
            '  <a class="text-link" '
            f'href="mailto:protoscience@anulum.li?subject=Fluctara%20{noun}'
            '%20availability" data-conversion="programme-updates">Join the availability '
            'list <span aria-hidden="true">&rarr;</span></a></div>\n'
            '  <aside class="catalogue-empty-next" aria-label="Explore while publication '
            'is pending"><strong>While the shelf is preparing</strong><p>Review the '
            "release standard and the visual signal studies behind Fluctara.</p><a "
            'href="/#release-standard">Release standard</a><a '
            'href="/#signal-showcase">Signal showcase</a></aside>\n'
            "</section>"
        )
    canonical = f"https://fluctara.com/{kind}/"
    preview = inputs.previews.get("instant-calm") if is_programmes else None
    has_preview_player = is_programmes and bool(inputs.previews)
    demo = ""
    if preview is not None:
        seconds = f"{float(preview['seconds']):g}"
        carrier = f"{float(preview['carrier_hz']):g}"
        beat = f"{float(preview['beat_hz']):g}"
        demo = (
            '<div class="catalogue-demo"><h2>Hear it. See the signal.</h2>'
            f"<p>Try a {seconds}-second Instant Calm preview with interactive visualisations. "
            "Use headphones for the binaural effect and start at a low volume.</p>"
            '<button type="button" class="btn btn-outline preview-trigger" '
            f'data-preview-src="{escape(str(preview["file"]), quote=True)}" '
            f'data-preview-title="Instant Calm &middot; {seconds}-second preview" '
            'data-preview-meta="A short preview rendered at the main-phase parameters, '
            f'not the full paid programme. {carrier} Hz carrier, {beat} Hz beat." '
            f'data-preview-beat-hz="{beat}">Play the interactive demo</button>'
            "<noscript><p>The interactive visualisations need JavaScript. "
            f'<a href="{escape(str(preview["file"]), quote=True)}">Listen to the audio preview</a>'
            "</p></noscript></div>"
        )
    return (
        page_head(
            title,
            description,
            canonical,
            1,
            marker=MARKER,
            catalogue_forms=True,
            preview_player=has_preview_player,
        )
        + navigation(f"/{kind}/")
        + (
            '<main id="main-content" class="route-main catalogue-index-main">\n'
            '<nav class="breadcrumbs" aria-label="Breadcrumb"><ol itemscope '
            'itemtype="https://schema.org/BreadcrumbList"><li itemprop="itemListElement" '
            'itemscope itemtype="https://schema.org/ListItem"><a itemprop="item" '
            'href="/"><span itemprop="name">Home</span></a><meta itemprop="position" '
            'content="1"></li><li itemprop="itemListElement" itemscope '
            f'itemtype="https://schema.org/ListItem"><span itemprop="name">{kind.title()}'
            '</span><meta itemprop="position" content="2"></li></ol></nav>\n'
            '<section class="route-hero"><div class="container"><p '
            f'class="eyebrow"><span>01</span> Public catalogue</p><h1>{kind.title()}</h1><p>'
            f"{escape(description)}</p>{demo}</div></section>\n"
            f"""{offers_section}<div class="container catalogue-grid">{"".join(cards)}</div>\n"""
        )
        + (preview_dialog() + "\n" if has_preview_player else "")
        + footer(1, canonical)
    )


def render_programme(product: dict[str, Any], approval: dict[str, Any]) -> str:
    status = approval["publication_status"]
    canonical = f"https://fluctara.com/programmes/{approval['slug']}/"
    title = f"{product['name']} — Audio Programme — Fluctara"
    formats = sorted(
        {
            asset.get("codec") or asset["media_type"].split("/", 1)[-1].upper()
            for asset in product.get("assets", [])
            if asset.get("role") in {"source_master", "encoded_variant"}
        }
    )
    format_list = (
        "".join(f"<li>{escape(value)}</li>" for value in formats) or "<li>Not published</li>"
    )
    price = approval["price"]
    if status == "published" and price is not None:
        purchase = (
            '<div class="purchase-panel" itemprop="offers" itemscope '
            'itemtype="https://schema.org/Offer">\n'
            f'''  <meta itemprop="priceCurrency" content="{price["currency"]}">\n'''
            '  <meta itemprop="price" content="'
            f"""{Decimal(price["unit_amount_minor"]) / Decimal(100):.2f}">\n"""
            '  <link itemprop="availability" href="https://schema.org/InStock">\n'
            f'  <link itemprop="url" href="{escape(canonical, quote=True)}">\n'
            '  <span class="status-pill status-implemented">Passwordless download</span>\n'
            f'  <p class="programme-price">{escape(format_price(price))}</p>\n'
            "  <p>"
            f"{('Tax included' if price['tax_included'] else 'Tax treatment shown at purchase')}"
            f" &middot; Territory {escape(price['territory'])} &middot; valid until "
            f"{escape(price['valid_until'])}</p>\n"
            "  <h2>Buy the file directly</h2>\n"
            "  <p>Polar handles the secure payment. Fluctara sends a one-use access link to "
            "the purchase email and authorises only the complete purchased format set from "
            "protected storage. No app account is required; an account can be linked "
            "later.</p>\n"
            '  <form class="purchase-form" action="'
            f"""{escape(price["purchase_endpoint"], quote=True)}" method="post">\n"""
            '    <input type="hidden" name="sku_id" value="'
            f"""{escape(price["sku_id"], quote=True)}">\n"""
            '    <input type="hidden" name="locale" value="en-GB">\n'
            '    <input type="hidden" name="terms_version" value="'
            f"""{escape(price["terms_version"], quote=True)}">\n"""
            '    <input type="hidden" name="media_licence_version" value="'
            f"""{escape(price["media_licence_version"], quote=True)}">\n"""
            '    <input type="hidden" name="statutory_rights_notice_version" value="'
            f"""{escape(price["statutory_rights_notice_version"], quote=True)}">\n"""
            '    <label>Purchase email<input type="email" name="email" autocomplete="email" '
            'maxlength="320" required></label>\n'
            '    <label><input type="checkbox" name="immediate_digital_delivery_requested" '
            'value="true" required> I request immediate delivery of the digital file after '
            "payment.</label>\n"
            '    <label><input type="checkbox" name="statutory_rights_notice_acknowledged" '
            'value="true" required> I acknowledge the digital-delivery and statutory-rights '
            "notice.</label>\n"
            "    <p>The file is licensed under the reviewed Fluctara proprietary media "
            "licence. Statutory consumer rights remain unaffected. <a "
            'href="../../terms.html">Review the purchase terms</a>.</p>\n'
            '    <button class="btn btn-primary" type="submit" '
            'data-conversion="purchase-programme">Continue to secure Polar checkout</button>\n'
            "  </form>\n"
            '  <dl class="delivery-proof"><div><dt>Delivery</dt><dd>Passwordless private '
            "download</dd></div><div><dt>Files</dt><dd>"
            f"{len(price['downloadable_artifact_sha256s'])} verified "
            "formats</dd></div><div><dt>File SHA-256 set</dt><dd>"
            f"{'<br>'.join(escape(digest) for digest in price['downloadable_artifact_sha256s'])}"
            "</dd></div></dl>\n"
            "</div>"
        )
    else:
        purchase = (
            '<div class="purchase-panel purchase-disabled"><span class="status-pill '
            'status-unavailable">Purchase unavailable</span><p>No approved public price or '
            "purchase action exists for this programme state.</p></div>"
        )
    faq = (
        "".join(
            (
                f"<details><summary>{escape(item['question'])}</summary><p>"
                f"{escape(item['answer'])}</p></details>"
            )
            for item in approval["faq"]
        )
        or "<p>No programme-specific FAQ is published.</p>"
    )
    return (
        page_head(
            title,
            product["description"],
            canonical,
            2,
            marker=MARKER,
            catalogue_forms=True,
            extra_stylesheet="storefront.css",
        )
        + navigation("/programmes/")
        + (
            '<main id="main-content" class="route-main">\n'
            '<nav class="breadcrumbs" aria-label="Breadcrumb"><ol itemscope '
            'itemtype="https://schema.org/BreadcrumbList"><li itemprop="itemListElement" '
            'itemscope itemtype="https://schema.org/ListItem"><a itemprop="item" '
            'href="/"><span itemprop="name">Home</span></a><meta itemprop="position" '
            'content="1"></li><li itemprop="itemListElement" itemscope '
            'itemtype="https://schema.org/ListItem"><a itemprop="item" '
            'href="/programmes/"><span itemprop="name">Programmes</span></a><meta '
            'itemprop="position" content="2"></li><li itemprop="itemListElement" itemscope '
            'itemtype="https://schema.org/ListItem"><span itemprop="name">'
            f"""{escape(product["name"])}</span><meta itemprop="position" """
            'content="3"></li></ol></nav>\n'
            '<article class="programme-page" itemscope itemtype="https://schema.org/Product">'
            "\n"
            f'  <meta itemprop="sku" content="{escape(product_key(product), quote=True)}">\n'
            f'  <section class="route-hero"><div class="container">{status_label(status)}<p '
            f"""class="section-label">Programme &middot; version {escape(product["version"])}"""
            f"""</p><h1 itemprop="name">{escape(product["name"])}</h1><p itemprop="description">"""
            f"{escape(product['description'])}</p></div></section>\n"
            '  <div class="container programme-layout">\n'
            '    <div class="programme-content">\n'
            "      <section><h2>Exact programme details</h2><dl "
            f"""class="programme-facts"><div><dt>Version</dt><dd>{escape(product["version"])}"""
            f"</dd></div><div><dt>Duration</dt><dd>{approval['duration_minutes']} "
            "minutes</dd></div><div><dt>Evidence status</dt><dd>"
            f"{escape(product['evidence_state'].replace('_', ' '))}"
            "</dd></div><div><dt>Optional app status</dt><dd>"
            f"{escape(product['app_unlock_state'].replace('_', ' '))}"
            "</dd></div></dl></section>\n"
            f'      <section><h2>Published formats</h2><ul class="format-list">{format_list}'
            "</ul><p>Purchase delivers the approved pre-generated file. The Fluctara app is "
            "optional and provides a separate adaptive playback layer where "
            "supported.</p></section>\n"
            f"      <section><h2>Safety</h2><p>{escape(approval['safety_summary'])}"
            "</p></section>\n"
            "      <section><h2>Accessibility</h2><p>"
            f"{escape(approval['accessibility_summary'])}</p></section>\n"
            f'      <section><h2>Questions</h2><div class="programme-faq">{faq}</div><p><a '
            'class="text-link" '
            'href="mailto:protoscience@anulum.li?subject=Fluctara%20programme%20support">Contact '
            'support <span aria-hidden="true">&rarr;</span></a></p></section>\n'
            "    </div>\n"
            f'    <aside>{purchase}<div class="review-panel"><h2>Publication '
            f"record</h2><p>Claim owner: {escape(approval['claim_owner'])}</p><p>Reviewed: "
            f"{escape(approval['reviewed_at'])}</p><p>Expires: "
            f"{escape(approval['expires_at'])}</p></div></aside>\n"
            "  </div>\n"
            "</article>\n"
        )
        + footer(2, canonical)
    )


def render_collection(
    collection: dict[str, Any], approval: dict[str, Any], product_slugs: dict[str, str]
) -> str:
    canonical = f"https://fluctara.com/collections/{approval['slug']}/"
    members = "".join(
        (
            f'<li><a href="/programmes/{escape(product_slugs[key], quote=True)}/">'
            f"{escape(key)}</a></li>"
        )
        for key in collection["member_product_keys"]
    )
    return (
        page_head(
            f"{collection['title']} — Fluctara",
            "An exact reviewed Fluctara collection.",
            canonical,
            2,
            marker=MARKER,
            catalogue_forms=True,
        )
        + navigation("/collections/")
        + (
            '<main id="main-content" class="route-main">\n'
            '<nav class="breadcrumbs" aria-label="Breadcrumb"><ol itemscope '
            'itemtype="https://schema.org/BreadcrumbList"><li itemprop="itemListElement" '
            'itemscope itemtype="https://schema.org/ListItem"><a itemprop="item" '
            'href="/"><span itemprop="name">Home</span></a><meta itemprop="position" '
            'content="1"></li><li itemprop="itemListElement" itemscope '
            'itemtype="https://schema.org/ListItem"><a itemprop="item" '
            'href="/collections/"><span itemprop="name">Collections</span></a><meta '
            'itemprop="position" content="2"></li><li itemprop="itemListElement" itemscope '
            'itemtype="https://schema.org/ListItem"><span itemprop="name">'
            f"""{escape(collection["title"])}</span><meta itemprop="position" """
            'content="3"></li></ol></nav>\n'
            '<section class="route-hero"><div class="container">'
            f"{status_label(approval['publication_status'])}<p "
            f"""class="section-label">Collection &middot; revision {collection["revision"]}"""
            f"</p><h1>{escape(collection['title'])}</h1><p>This collection contains the exact "
            "programme versions listed below.</p></div></section>\n"
            '<section class="container collection-members"><h2>Included programme '
            f"versions</h2><ol>{members}</ol></section>\n"
            '<aside class="container catalogue-boundary"><h2>Collection boundary</h2><p>A '
            "collection does not broaden the evidence, safety, accessibility, availability, "
            "or purchase status of any member programme.</p></aside>\n"
        )
        + footer(2, canonical)
    )


def validate_phase_plans(document: dict[str, Any]) -> dict[str, Any]:
    """Return the projected phase plans, refusing a document that is not one."""

    require_present(document, {"schema_id", "plans"}, "phase_plans")
    if document.get("schema_id") != PHASE_PLANS_SCHEMA:
        raise PublicationError("phase_plans.schema_id: unsupported schema")
    plans = document.get("plans")
    if not isinstance(plans, dict) or not plans:
        raise PublicationError("phase_plans.plans: expected a non-empty object")
    for slug, plan in plans.items():
        phases = plan.get("phases")
        if not isinstance(phases, list) or not phases:
            raise PublicationError(f"phase_plans.plans[{slug}]: expected phases")
        for phase in phases:
            require_present(
                phase,
                {
                    "name",
                    "role",
                    "starts_at_minute",
                    "duration_minutes",
                    "beat_hz",
                    "carrier_hz",
                    "band",
                },
                f"phase_plans.plans[{slug}].phases[]",
            )
    return plans


def validate_previews(document: dict[str, Any]) -> dict[str, Any]:
    """Return the preview manifest keyed by slug, refusing an unmeasured one."""

    require_present(document, {"schema_id", "previews"}, "previews")
    if document.get("schema_id") != PREVIEWS_SCHEMA:
        raise PublicationError("previews.schema_id: unsupported schema")
    entries = document.get("previews")
    if not isinstance(entries, list) or not entries:
        raise PublicationError("previews.previews: expected a non-empty array")
    keyed: dict[str, Any] = {}
    for entry in entries:
        require_present(
            entry,
            {"slug", "file", "phase_name", "phase_starts_at_minute", "beat_hz", "measured_beat_hz"},
            "previews.previews[]",
        )
        difference = float(entry["measured_beat_hz"]) - float(entry["beat_hz"])
        if not math.isfinite(difference) or abs(difference) > 0.01:
            raise PublicationError(
                f"previews.previews[{entry['slug']}]: measured beat does not match the declared one"
            )
        keyed[str(entry["slug"])] = entry
    return keyed


def require_sale_preconditions(offers: list[dict[str, Any]], skus: dict[str, Any]) -> None:
    """Refuse sale unless every unit and every buyer-facing notice is ready."""

    _require_sale_preconditions(
        offers,
        skus,
        terms_version=TERMS_VERSION,
        media_licence_version=MEDIA_LICENCE_VERSION,
        statutory_rights_notice_version=STATUTORY_RIGHTS_NOTICE_VERSION,
        draft_version_suffix=DRAFT_VERSION_SUFFIX,
    )


def render_offer_purchase(offer: dict[str, Any], variants: dict[str, Any]) -> str:
    """Render the validated purchase variants with the current notice versions."""

    return _render_offer_purchase(
        offer,
        variants,
        terms_version=TERMS_VERSION,
        media_licence_version=MEDIA_LICENCE_VERSION,
        statutory_rights_notice_version=STATUTORY_RIGHTS_NOTICE_VERSION,
    )


def render_phase_table(plan: dict[str, Any]) -> str:
    """Render the real phase plan, which is the thing the headline numbers hide."""

    rows = []
    for phase in plan["phases"]:
        start = float(phase["starts_at_minute"])
        rows.append(
            "<tr>"
            f"<td>{escape(str(phase['name']))}</td>"
            f"<td>{escape(str(phase['role']))}</td>"
            f"<td>{start:g}&ndash;{start + float(phase['duration_minutes']):g} min</td>"
            f"<td>{float(phase['beat_hz']):g} Hz</td>"
            f"<td>{escape(str(phase['band']).title())}</td>"
            f"<td>{float(phase['carrier_hz']):g} Hz</td>"
            "</tr>"
        )
    return (
        '<div class="phase-table-scroll"><table class="phase-table">'
        "<thead><tr><th>Phase</th><th>Role</th><th>When</th><th>Beat</th>"
        "<th>Band</th><th>Carrier</th></tr></thead>"
        f"<tbody>{''.join(rows)}</tbody></table></div>"
    )


_INLINE_STRONG_RE = re.compile(r"\*\*(.+?)\*\*")


def _render_inline_emphasis(text: str) -> str:
    """Escape plain prose and convert paired Markdown ``**...**`` spans into ``<strong>``."""
    return _INLINE_STRONG_RE.sub(r"<strong>\1</strong>", escape(text))


def technical_record(
    offer: dict[str, Any], preview: dict[str, Any] | None, release: dict[str, Any] | None
) -> str:
    """Show the public sample and delivered audio as distinct measured artefacts."""
    if release is None:
        return ""
    if any(release[key] != offer[key] for key in ("slug", "minutes", "carrier_hz", "beat_hz")):
        raise PublicationError("release measurements do not match the programme")
    mp3 = release["formats"]["mp3_320_cbr"]
    delivery_digest = require_digest(mp3["sha256"], "release MP3 digest")
    measured = float(release["measured_beat_hz"])
    if not math.isfinite(measured) or abs(measured - float(offer["beat_hz"])) > 0.1:
        raise PublicationError("release measurement differs from the phase plan")
    sample = ""
    if preview is not None and "sha256" in preview:
        digest = require_digest(preview["sha256"], "preview digest")
        sample = (
            f"<dt>Public preview MP3</dt><dd>{preview['seconds']:g} seconds. "
            f"Measured beat: {float(preview['measured_beat_hz']):g} Hz. "
            f"SHA-256: <code>{digest}</code></dd>"
        )
    return (
        '<section class="container edition-record" id="technical-record"><h2>Edition record</h2>'
        "<p>The sample and the complete download are separate renders. These measurements "
        "describe the sound files.</p><dl>"
        f"{sample}<dt>Complete programme MP3</dt><dd>Measured beat in the main phase: "
        f"{measured:g} Hz. SHA-256: <code>{delivery_digest}</code></dd></dl></section>"
    )


def render_offer_page(
    offer: dict[str, Any],
    plan: dict[str, Any],
    preview: dict[str, Any] | None,
    state: str = "preview",
    sku: dict[str, Any] | None = None,
    release: dict[str, Any] | None = None,
) -> str:
    """Render one offer's own page: what it is, its real plan, and its refusals."""

    slug = str(offer["slug"])
    copy = OFFER_COPY[slug]
    name = str(offer["name"])
    band = str(offer["band"])
    beat = f"{float(offer['beat_hz']):g}"
    carrier = f"{float(offer['carrier_hz']):g}"
    carrier_note = CARRIER_NOTES[carrier]
    phases = offer["phases"]

    title = f"{name} — Audio Programme — Fluctara"
    description = copy.lede
    canonical = f"https://fluctara.com/programmes/{slug}/"

    if preview is not None:
        trigger = (
            '<button type="button" class="btn btn-outline preview-trigger" '
            f'data-preview-src="{escape(str(preview["file"]), quote=True)}" '
            f'data-preview-title="{escape(name, quote=True)} &middot; 30-second excerpt" '
            f'data-preview-meta="Rendered at the parameters of the '
            f"{escape(str(preview['phase_name']), quote=True)} phase, which begins "
            f'{float(preview["phase_starts_at_minute"]):g} minutes into the session." '
            f'data-preview-beat-hz="{beat}">Hear the main phase</button>'
            '<p><a href="'
            + escape(str(preview["file"]), quote=True)
            + '">Open the audio sample without visuals</a></p>'
        )
        preview_note = (
            "Thirty seconds rendered at the parameters of the phase named above — not an "
            "excerpt cut from the paid file, so the full deliverable never loads on a public "
            "page. The figures the player draws are computed from the audio or "
            "from plate mathematics; none of them is a measurement of your hearing."
        )
    else:
        trigger = ""
        preview_note = "No preview has been rendered for this programme yet."

    purchase = render_offer_purchase(offer, sku) if state == "on_sale" and sku else ""

    return (
        page_head(
            title,
            description,
            canonical,
            2,
            marker=MARKER,
            preview_player=bool(trigger),
            catalogue_forms=purchase != "",
            extra_stylesheet="storefront.css" if purchase else "",
        )
        + OFFER_PAGE_MARKER
        + OFFER_STATE_MARKER.format(state=state)
        + navigation("/programmes/")
        + (
            '<main id="main-content" class="route-main offer-main">\n'
            '<nav class="breadcrumbs" aria-label="Breadcrumb"><ol itemscope '
            'itemtype="https://schema.org/BreadcrumbList"><li itemprop="itemListElement" '
            'itemscope itemtype="https://schema.org/ListItem"><a itemprop="item" '
            'href="/"><span itemprop="name">Home</span></a><meta itemprop="position" '
            'content="1"></li><li itemprop="itemListElement" itemscope '
            'itemtype="https://schema.org/ListItem"><a itemprop="item" '
            'href="/programmes/"><span itemprop="name">Programmes</span></a><meta '
            'itemprop="position" content="2"></li><li itemprop="itemListElement" itemscope '
            f'itemtype="https://schema.org/ListItem"><span itemprop="name">{escape(name)}'
            '</span><meta itemprop="position" content="3"></li></ol></nav>\n'
            '<section class="route-hero"><div class="container">\n'
            f"""<p class="eyebrow"><span>{escape(str(offer["category"]))}</span> """
            f"{escape(band.title())} band</p>\n"
            f"<h1>{escape(name)}</h1>\n"
            f'<p class="offer-freq">{beat} Hz beat &middot; {carrier} Hz carrier &middot; '
            f"{phases} phases &middot; {offer['minutes']} min &middot; "
            f"{escape(str(offer['difficulty']))}</p>\n"
            f"<p>{escape(copy.lede)}</p>\n"
            f'<p class="offer-headline-note">{escape(PHASE_SHAPE_PRINCIPLE)}</p>\n'
            "</div></section>\n"
            '<section class="container offer-preview"><h2>Hear it</h2><p>'
            f"{escape(preview_note)}</p>{trigger}</section>\n"
            '<section class="container"><h2>What this actually is</h2><p>'
            f"{escape(copy.signal)}</p><p>{escape(BAND_NOTES[band])}</p></section>\n"
            '<section class="container offer-plan"><h2>The full phase plan</h2><p>'
            f"{escape(copy.phase_plan)}</p>{render_phase_table(plan)}</section>\n"
            f'<section class="container"><h2>Where the {carrier} Hz carrier comes '
            f"from</h2><p><strong>{escape(carrier_note.tradition)}.</strong> "
            f"{escape(carrier_note.account)}</p><p>{escape(carrier_note.standing)}</p><p>"
            f"{escape(CARRIER_PRINCIPLE)}</p></section>\n"
            '<section class="container offer-refusal"><h2>What this is</h2><p>'
            f"{_render_inline_emphasis(copy.not_claimed)}</p></section>\n"
            f'<section class="container"><h2>Who it is for</h2><p>{escape(copy.suited_to)}'
            f"</p><p>{escape(OFFER_STATE_NOTICES[state])}</p></section>\n"
            f"{technical_record(offer, preview, release)}\n"
            f'{purchase}<section class="container offer-onward"><h2>Continue</h2><ul><li><a '
            'href="/pricing/">What a ready-made programme costs</a></li><li><a '
            'href="/safety/">Listening safety in full</a></li><li><a href="/licence/">What '
            'you may do with a file you buy</a></li><li><a href="/evidence/">The evidence '
            "records behind these claims</a></li></ul></section>\n"
        )
        # The panel the button opens. Without it the player's script returns on
        # load and the control is inert, which is how all fifteen of these pages
        # shipped a "Hear the main phase" button that did nothing.
        + (preview_dialog() + "\n" if trigger else "")
        + footer(2, canonical)
    )


def expected_pages(inputs: CatalogueInputs) -> dict[Path, str]:
    pages = {
        Path("programmes/index.html"): render_index(inputs, "programmes"),
        Path("collections/index.html"): render_index(inputs, "collections"),
    }
    approved = {item["slug"] for item in inputs.publication["programmes"]}
    if inputs.offer_state == "on_sale":
        require_sale_preconditions(inputs.offers, inputs.skus)
    for offer in inputs.offers:
        slug = str(offer["slug"])
        if slug in approved:
            raise PublicationError(
                f"offer {slug} collides with an approved programme of the same slug"
            )
        if slug not in inputs.plans:
            raise PublicationError(f"offer {slug} has no exported phase plan")
        pages[Path("programmes") / slug / "index.html"] = render_offer_page(
            offer,
            inputs.plans[slug],
            inputs.previews.get(slug),
            inputs.offer_state,
            inputs.skus.get(slug),
            inputs.releases.get(slug),
        )
    if inputs.projection is None:
        return pages
    product_map = {product_key(item): item for item in inputs.projection["products"]}
    collection_map = {item["collection_id"]: item for item in inputs.projection["collections"]}
    product_slugs = {item["product_key"]: item["slug"] for item in inputs.publication["programmes"]}
    for approval in inputs.publication["programmes"]:
        pages[Path("programmes") / approval["slug"] / "index.html"] = render_programme(
            product_map[approval["product_key"]], approval
        )
    for approval in inputs.publication["collections"]:
        pages[Path("collections") / approval["slug"] / "index.html"] = render_collection(
            collection_map[approval["collection_id"]], approval, product_slugs
        )
    return pages


def generated_files(site: Path) -> set[Path]:
    found: set[Path] = set()
    for root in (site / "programmes", site / "collections"):
        if not root.exists():
            continue
        for path in root.rglob("index.html"):
            if MARKER in path.read_text(encoding="utf-8"):
                found.add(path.relative_to(site))
    return found


def build(inputs: CatalogueInputs, site: Path) -> None:
    pages = expected_pages(inputs)
    stale = generated_files(site) - set(pages)
    for relative in sorted(stale, reverse=True):
        path = site / relative
        path.unlink()
        with contextlib.suppress(OSError):
            path.parent.rmdir()
    for relative, content in pages.items():
        path = site / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
    landing = site / "index.html"
    if landing.is_file():
        html = landing.read_text(encoding="utf-8")
        html = link_sample_plan(html, inputs)
        html = replace_landing_catalogue(html, render_landing_catalogue(inputs))
        html = replace_landing_ctas(html, render_landing_cta(inputs))
        landing.write_text(
            html,
            encoding="utf-8",
        )


def validate_output(inputs: CatalogueInputs, site: Path) -> None:
    expected = expected_pages(inputs)
    found = generated_files(site)
    if found != set(expected):
        raise PublicationError(
            f"generated page set mismatch: missing={sorted(set(expected) - found)}, "
            f"stale={sorted(found - set(expected))}"
        )
    for relative, content in expected.items():
        if (site / relative).read_text(encoding="utf-8") != content:
            raise PublicationError(f"generated page differs from manifest: {relative}")
    landing = site / "index.html"
    if landing.is_file():
        html = landing.read_text(encoding="utf-8")
        if link_sample_plan(html, inputs) != html:
            raise PublicationError("featured sample plan link differs from catalogue")
        if replace_landing_catalogue(html, render_landing_catalogue(inputs)) != html:
            raise PublicationError("generated landing catalogue differs from manifest")
        if replace_landing_ctas(html, render_landing_cta(inputs)) != html:
            raise PublicationError("generated landing actions differ from manifest")


def load_inputs(args: argparse.Namespace) -> CatalogueInputs:
    publication = load_json(args.publication)
    projection = load_json(args.projection) if args.projection else None
    at = parse_time(args.at, "--at") if args.at else datetime.now(UTC)
    inputs = validate_inputs(publication, projection, at)
    offers_document = load_json(args.offers) if getattr(args, "offers", None) else None
    offers = validate_offers(offers_document) if offers_document is not None else []
    offer_state = str(offers_document["offer_state"]) if offers_document is not None else "preview"
    skus = validate_offer_skus(load_json(args.skus)) if getattr(args, "skus", None) else {}
    plans = (
        validate_phase_plans(load_json(args.phase_plans))
        if getattr(args, "phase_plans", None)
        else {}
    )
    previews = (
        validate_previews(load_json(args.previews)) if getattr(args, "previews", None) else {}
    )
    releases = {}
    if getattr(args, "offers", None):
        manifest = args.offers.with_name("offer_releases.json")
        if manifest.is_file():
            entries = load_json(manifest)["releases"]
            releases = {row["slug"]: row for row in entries}
            if len(entries) != len(releases):
                raise PublicationError("duplicate audio release")
    return replace(
        inputs,
        offers=offers,
        plans=plans,
        previews=previews,
        offer_state=offer_state,
        skus=skus,
        releases=releases,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subparsers = parser.add_subparsers(dest="command", required=True)
    for command in ("build", "validate"):
        sub = subparsers.add_parser(command)
        sub.add_argument("--publication", type=Path, required=True)
        sub.add_argument("--projection", type=Path)
        sub.add_argument("--offers", type=Path)
        sub.add_argument("--phase-plans", type=Path)
        sub.add_argument("--previews", type=Path)
        sub.add_argument("--skus", type=Path)
        sub.add_argument("--site", type=Path, required=True)
        sub.add_argument("--at")
    self_test = subparsers.add_parser("self-test")
    self_test.add_argument("--publication", type=Path, required=True)
    self_test.add_argument("--projection", type=Path, required=True)
    self_test.add_argument("--offers", type=Path)
    self_test.add_argument("--phase-plans", type=Path)
    self_test.add_argument("--previews", type=Path)
    self_test.add_argument("--skus", type=Path)
    self_test.add_argument("--at", required=True)
    args = parser.parse_args()
    try:
        if args.command == "self-test":
            inputs = load_inputs(args)
            with tempfile.TemporaryDirectory(prefix="fluctara-public-catalogue-") as temporary:
                site = Path(temporary)
                build(inputs, site)
                validate_output(inputs, site)
                print(f"public-catalogue-self-test: PASS ({len(expected_pages(inputs))} pages)")
            return 0
        inputs = load_inputs(args)
        if args.command == "build":
            build(inputs, args.site)
        else:
            validate_output(inputs, args.site)
        print(
            f"public-catalogue-{args.command}: PASS "
            f"({len(inputs.publication['programmes'])} programmes, "
            f"{len(inputs.publication['collections'])} collections)"
        )
        return 0
    except (OSError, json.JSONDecodeError, PublicationError) as error:
        print(f"FAIL: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
