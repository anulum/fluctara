# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public offer SKU and sale-readiness contract
"""Validate the exact sellable units and prerequisites behind public offers."""

from __future__ import annotations

from typing import Any

from tools.export_offer_skus import AUDIO_FORMATS, CURRENCY, VIDEO_FORMAT
from tools.public_topic_content import band_for

SKUS_SCHEMA = "fluctara.public-offer-skus.v2"


class PublicationError(ValueError):
    """Raised when public catalogue authority or generated output is invalid."""


def _require_present(value: dict[str, Any], expected: set[str], field: str) -> None:
    missing = sorted(expected - set(value))
    if missing:
        raise PublicationError(f"{field}: missing={missing}")


def validate_offer_skus(document: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Return audio and audiovisual sellable units keyed by offer slug."""

    _require_present(document, {"schema_id", "currency", "skus"}, "skus")
    if document.get("schema_id") != SKUS_SCHEMA:
        raise PublicationError("skus.schema_id: unsupported schema")
    if document.get("currency") != CURRENCY:
        raise PublicationError(f"skus.currency: expected {CURRENCY}")
    entries = document.get("skus")
    if not isinstance(entries, list) or not entries:
        raise PublicationError("skus.skus: expected a non-empty array")
    keyed: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if not isinstance(entry, dict):
            raise PublicationError("skus.skus[]: expected an object")
        _require_present(
            entry,
            {
                "slug",
                "sku_id",
                "kind",
                "amount_minor",
                "currency",
                "price_label",
                "minutes",
                "entitles",
            },
            "skus.skus[]",
        )
        slug = str(entry["slug"])
        kind = str(entry["kind"])
        if kind not in {"audio", "audiovisual"}:
            raise PublicationError(f"skus.skus[{slug}]: unsupported product kind")
        if entry["sku_id"] != f"{slug}-{kind}":
            raise PublicationError(f"skus.skus[{slug}]: sku_id does not match its variant")
        if entry["currency"] != CURRENCY:
            raise PublicationError(f"skus.skus[{slug}]: currency does not match the catalogue")
        minutes = entry["minutes"]
        if not isinstance(minutes, int) or isinstance(minutes, bool):
            raise PublicationError(f"skus.skus[{slug}]: minutes must be an integer")
        try:
            band = band_for(minutes)
        except ValueError as error:
            raise PublicationError(f"skus.skus[{slug}]: {error}") from error
        amount = entry["amount_minor"]
        if not isinstance(amount, int) or isinstance(amount, bool) or amount <= 0:
            raise PublicationError(f"skus.skus[{slug}]: expected a positive minor amount")
        expected_amount = band.euro_video * 100 if kind == "audiovisual" else band.euro_audio * 100
        expected_label = band.video_price if kind == "audiovisual" else band.audio_price
        if amount != expected_amount or entry["price_label"] != expected_label:
            raise PublicationError(f"skus.skus[{slug}]: price does not match its length band")
        variants = keyed.setdefault(slug, {})
        if kind in variants:
            raise PublicationError(f"skus.skus[{slug}]: duplicate {kind} variant")
        expected_formats = (
            (*AUDIO_FORMATS, VIDEO_FORMAT) if kind == "audiovisual" else AUDIO_FORMATS
        )
        expected_entitles = [f"{slug}-{format_id}" for format_id in expected_formats]
        if entry["entitles"] != expected_entitles:
            raise PublicationError(f"skus.skus[{slug}]: entitlements do not match its variant")
        variants[kind] = entry
    incomplete = sorted(
        slug for slug, variants in keyed.items() if set(variants) != {"audio", "audiovisual"}
    )
    if incomplete:
        raise PublicationError(f"skus.skus: both variants required for {incomplete}")
    return keyed


def require_sale_preconditions(
    offers: list[dict[str, Any]],
    skus: dict[str, Any],
    *,
    terms_version: str,
    media_licence_version: str,
    statutory_rights_notice_version: str,
    draft_version_suffix: str,
) -> None:
    """Refuse sale when a product variant or approved notice is absent."""

    missing = sorted(
        str(offer["slug"])
        for offer in offers
        if set(skus.get(str(offer["slug"]), {})) != {"audio", "audiovisual"}
    )
    if missing:
        raise PublicationError(f"offers.offer_state: on_sale needs a sellable unit for {missing}")
    drifted = sorted(
        str(offer["slug"])
        for offer in offers
        if any(
            variant["minutes"] != offer["minutes"] for variant in skus[str(offer["slug"])].values()
        )
    )
    if drifted:
        raise PublicationError(f"offers.offer_state: sellable-unit duration differs for {drifted}")
    drafts = sorted(
        name
        for name, version in (
            ("terms", terms_version),
            ("media licence", media_licence_version),
            ("statutory rights notice", statutory_rights_notice_version),
        )
        if version.endswith(draft_version_suffix)
    )
    if drafts:
        raise PublicationError(
            f"offers.offer_state: on_sale needs an approved {', '.join(drafts)}, not a draft"
        )
