# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public ready-made offer storefront tests
"""Fail-closed sale and purchase-control evidence for ready-made offers."""

from __future__ import annotations

import copy
import json
import shutil
from dataclasses import replace
from pathlib import Path
from typing import Any, cast

import pytest
from tools import public_catalogue_site as catalogue
from tools import public_offer_skus as sku_catalogue
from tools.public_catalogue_site import validate_inputs
from tools.public_site_gate import validate as validate_public_site

from tests.unit.test_public_catalogue_site import (
    AT,
    PHASE_PLANS_FIXTURE,
    PREVIEWS_FIXTURE,
    ROOT,
    SITE,
    approved_publication,
    offers_document,
)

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

    monkeypatch.setattr(catalogue, "TERMS_VERSION", "2026-09-04")
    monkeypatch.setattr(catalogue, "STATUTORY_RIGHTS_NOTICE_VERSION", "2026-09-04")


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
        skus=sku_catalogue.validate_offer_skus(skus_document()),
    )


def test_every_shipped_offer_has_audio_and_audiovisual_sellable_units() -> None:
    """A catalogue that could be opened for sale with a gap would take orders it cannot fill."""

    skus = sku_catalogue.validate_offer_skus(skus_document())
    slugs = {str(offer["slug"]) for offer in catalogue.validate_offers(offers_document())}

    assert set(skus) == slugs
    assert all(set(variants) == {"audio", "audiovisual"} for variants in skus.values())
    assert {sku["sku_id"] for variants in skus.values() for sku in variants.values()} == {
        f"{slug}-{kind}" for slug in slugs for kind in ("audio", "audiovisual")
    }


def test_on_sale_is_refused_while_a_notice_is_still_a_draft(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Asking a buyer to waive withdrawal against an unapproved document is the failure."""

    monkeypatch.setattr(catalogue, "TERMS_VERSION", "2026-09-04-draft")
    offers = catalogue.validate_offers(offers_document())
    skus = sku_catalogue.validate_offer_skus(skus_document())

    with pytest.raises(sku_catalogue.PublicationError, match="not a draft"):
        catalogue.require_sale_preconditions(offers, skus)


def test_on_sale_is_refused_when_an_offer_has_no_sellable_unit(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    approve_notices(monkeypatch)
    offers = catalogue.validate_offers(offers_document())
    skus = sku_catalogue.validate_offer_skus(skus_document())
    skus.pop("zen-meditation")

    with pytest.raises(sku_catalogue.PublicationError, match="zen-meditation"):
        catalogue.require_sale_preconditions(offers, skus)


@pytest.mark.parametrize(
    ("mutate", "match"),
    [
        (lambda d: d.pop("schema_id"), "missing"),
        (lambda d: d.__setitem__("schema_id", "other"), "unsupported schema"),
        (lambda d: d.__setitem__("skus", []), "non-empty array"),
        (lambda d: d.__setitem__("skus", {}), "non-empty array"),
        (lambda d: d["skus"].append(copy.deepcopy(d["skus"][0])), "duplicate audio"),
        (lambda d: d["skus"][0].__setitem__("kind", "other"), "unsupported product kind"),
        (lambda d: d["skus"][0].__setitem__("amount_minor", 0), "positive minor amount"),
        (lambda d: d["skus"][0].__setitem__("amount_minor", "700"), "positive minor amount"),
        (lambda d: d["skus"][0].__setitem__("entitles", []), "entitlements do not match"),
        (lambda d: d["skus"][0].__setitem__("entitles", "one"), "entitlements do not match"),
        (lambda d: d["skus"].pop(0), "both variants required"),
    ],
)
def test_offer_sku_faults_fail_closed(mutate: Any, match: str) -> None:
    """A sellable unit is what the checkout bills against, so every fault refuses."""

    document = skus_document()
    mutate(document)

    with pytest.raises(sku_catalogue.PublicationError, match=match):
        sku_catalogue.validate_offer_skus(document)


def test_offer_sku_refuses_non_object_entries() -> None:
    document = skus_document()
    document["skus"] = [None]

    with pytest.raises(sku_catalogue.PublicationError, match="expected an object"):
        sku_catalogue.validate_offer_skus(document)


def test_offer_sku_identity_and_currency_are_not_interchangeable() -> None:
    document = skus_document()
    document["currency"] = "USD"
    with pytest.raises(sku_catalogue.PublicationError, match="expected EUR"):
        sku_catalogue.validate_offer_skus(document)

    document = skus_document()
    document["skus"][0]["sku_id"] = "another-product"
    with pytest.raises(sku_catalogue.PublicationError, match="sku_id does not match"):
        sku_catalogue.validate_offer_skus(document)

    document = skus_document()
    document["skus"][0]["currency"] = "CHF"
    with pytest.raises(sku_catalogue.PublicationError, match="currency does not match"):
        sku_catalogue.validate_offer_skus(document)


def test_offer_sku_duration_and_price_must_match_the_canonical_band() -> None:
    document = skus_document()
    document["skus"][0]["minutes"] = True
    with pytest.raises(sku_catalogue.PublicationError, match="minutes must be an integer"):
        sku_catalogue.validate_offer_skus(document)

    document = skus_document()
    document["skus"][0]["minutes"] = 120
    with pytest.raises(sku_catalogue.PublicationError, match="no published price band"):
        sku_catalogue.validate_offer_skus(document)

    document = skus_document()
    document["skus"][0]["amount_minor"] += 1
    with pytest.raises(sku_catalogue.PublicationError, match="price does not match"):
        sku_catalogue.validate_offer_skus(document)

    document = skus_document()
    document["skus"][0]["price_label"] = "1 EUR"
    with pytest.raises(sku_catalogue.PublicationError, match="price does not match"):
        sku_catalogue.validate_offer_skus(document)


def test_offer_sku_entitlements_are_exact_and_ordered() -> None:
    document = skus_document()
    document["skus"][0]["entitles"] = list(reversed(document["skus"][0]["entitles"]))

    with pytest.raises(sku_catalogue.PublicationError, match="entitlements do not match"):
        sku_catalogue.validate_offer_skus(document)


def test_on_sale_refuses_a_sku_duration_that_drifted_from_its_offer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    approve_notices(monkeypatch)
    offers = catalogue.validate_offers(offers_document())
    skus = sku_catalogue.validate_offer_skus(skus_document())
    skus["deep-sleep-induction"]["audio"]["minutes"] = 44

    with pytest.raises(sku_catalogue.PublicationError, match="duration differs"):
        catalogue.require_sale_preconditions(offers, skus)


@pytest.fixture
def preview_site(tmp_path: Path) -> Path:
    """Build the real catalogue in preview independently of the deployed sale state."""
    site = tmp_path / "site"
    shutil.copytree(SITE, site)
    inputs = replace(
        validate_inputs(catalogue.load_json(SITE / "data/public_catalogue.json"), None, AT),
        offers=catalogue.validate_offers(offers_document()),
        plans=catalogue.validate_phase_plans(catalogue.load_json(PHASE_PLANS_FIXTURE)),
        previews=catalogue.validate_previews(catalogue.load_json(PREVIEWS_FIXTURE)),
        offer_state="preview",
    )
    catalogue.build(inputs, site)
    catalogue.validate_output(inputs, site)
    assert validate_public_site(site) == []
    return site


def test_preview_offer_page_carries_no_purchase_control(preview_site: Path) -> None:
    """Preview remains non-purchasable after the live catalogue opens for sale."""
    page = (preview_site / "programmes/deep-sleep-induction/index.html").read_text(encoding="utf-8")

    assert "<!-- fluctara-offer-state: preview -->" in page
    assert "Nothing is on sale yet" in page
    assert 'class="purchase-form"' not in page
    assert 'class="price-tax-note"' not in page
    assert "css/storefront.css" not in page


def test_on_sale_offer_page_sells_the_exact_unit_and_stops_saying_otherwise(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    pages = catalogue.expected_pages(on_sale_inputs(monkeypatch))
    page = pages[Path("programmes/deep-sleep-induction/index.html")]

    assert "<!-- fluctara-offer-state: on_sale -->" in page
    assert "Nothing is on sale yet" not in page
    assert page.count('class="purchase-form"') == 2
    assert (
        page.count(
            '<p class="price-tax-note">plus VAT where applicable, calculated at checkout</p>'
        )
        == 2
    )
    assert 'href="../../css/storefront.css"' in page
    assert 'action="https://api.fluctara.com/api/v1/public-purchases/checkout"' in page
    assert 'name="sku_id" value="deep-sleep-induction-audio"' in page
    assert 'name="sku_id" value="deep-sleep-induction-audiovisual"' in page
    # The price the page shows is the one the sellable unit carries, not a
    # second copy typed beside it.
    assert 'content="7.00"' in page
    assert 'content="14.00"' in page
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


def test_gate_refuses_an_on_sale_offer_missing_one_purchase_variant(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    site = tmp_path / "site"
    shutil.copytree(SITE, site)
    for relative, html in catalogue.expected_pages(on_sale_inputs(monkeypatch)).items():
        target = site / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html, encoding="utf-8")
    page = site / "programmes/deep-sleep-induction/index.html"
    page.write_text(
        page.read_text(encoding="utf-8").replace(
            'data-conversion="purchase-programme"',
            'data-conversion="missing-purchase-variant"',
            1,
        ),
        encoding="utf-8",
    )

    errors = validate_public_site(site)

    assert any("needs audio and audiovisual controls" in error for error in errors)


def test_gate_refuses_duplicate_variant_sku_bindings(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    site = tmp_path / "site"
    shutil.copytree(SITE, site)
    for relative, html in catalogue.expected_pages(on_sale_inputs(monkeypatch)).items():
        target = site / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(html, encoding="utf-8")
    page = site / "programmes/deep-sleep-induction/index.html"
    page.write_text(
        page.read_text(encoding="utf-8").replace(
            'value="deep-sleep-induction-audiovisual"',
            'value="deep-sleep-induction-audio"',
        ),
        encoding="utf-8",
    )

    errors = validate_public_site(site)

    assert any("exact two variant SKUs" in error for error in errors)


def test_gate_refuses_an_offer_page_that_declares_no_sale_state(preview_site: Path) -> None:
    """Removing the sale-state declaration invalidates an otherwise valid site."""
    site = preview_site
    page = site / "programmes/deep-sleep-induction/index.html"
    page.write_text(
        page.read_text(encoding="utf-8").replace("<!-- fluctara-offer-state: preview -->", ""),
        encoding="utf-8",
    )

    assert any("exactly one sale state" in error for error in validate_public_site(site))


def test_gate_refuses_an_on_sale_offer_with_no_purchase_control(preview_site: Path) -> None:
    """A page that says it is for sale and offers no way to buy is the quiet failure."""

    site = preview_site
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


def test_programmes_index_shows_exact_prices_only_when_on_sale(
    preview_site: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Keep catalogue index cards priced from SKUs on sale and unpriced in preview."""
    preview_index = (preview_site / "programmes/index.html").read_text(encoding="utf-8")
    assert 'class="offer-price"' not in preview_index
    assert 'class="offer-price-tax"' not in preview_index
    assert preview_index.count("offer-card-preview") == 15
    assert "Read the full plan" in preview_index
    assert "View programme and buy" not in preview_index

    inputs = on_sale_inputs(monkeypatch)
    on_sale_index = catalogue.expected_pages(inputs)[Path("programmes/index.html")]
    assert on_sale_index.count('class="offer-price"') == len(inputs.offers)
    assert on_sale_index.count(
        '<p class="offer-price-tax">plus VAT where applicable, calculated at checkout</p>'
    ) == len(inputs.offers)
    assert on_sale_index.count("offer-card-preview") == len(inputs.offers)
    assert on_sale_index.count("View programme and buy") == len(inputs.offers)
    assert "<form" not in on_sale_index
    for offer in inputs.offers:
        variants = inputs.skus[str(offer["slug"])]
        audio = variants["audio"]["price_label"]
        video = variants["audiovisual"]["price_label"]
        assert f"Audio {audio} &middot; Audio + video {video}" in on_sale_index
        escaped_name = offer["name"].replace("&", "&amp;")
        assert f'aria-label="30s preview of {escaped_name}"' in on_sale_index
    assert on_sale_index.count('<span aria-hidden="true">&#9654;</span> 30s preview') == len(
        inputs.offers
    )
