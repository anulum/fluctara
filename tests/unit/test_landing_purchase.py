# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Landing-to-programme publication tests
"""Exercise the generated landing journey against the shipped offer registries."""

from __future__ import annotations

import shutil
from argparse import Namespace
from collections.abc import Callable
from dataclasses import replace
from html import escape
from pathlib import Path

import pytest
from tools import public_catalogue_site as catalogue
from tools.public_offer_skus import PublicationError
from tools.public_purchase_controls import PUBLIC_PURCHASE_ENDPOINT
from tools.public_site_gate import validate as validate_public_site

ROOT = Path(__file__).parents[2]
SITE = ROOT / "docs/site"


def shipped_inputs() -> catalogue.CatalogueInputs:
    """Load current reviewed prices and notices without replacing their values."""

    return catalogue.load_inputs(
        Namespace(
            publication=SITE / "data/public_catalogue.json",
            projection=None,
            at=None,
            offers=ROOT / "operations/catalogue/build_offers.json",
            phase_plans=ROOT / "operations/catalogue/offer_phase_plans.json",
            previews=ROOT / "operations/catalogue/offer_previews.json",
            skus=ROOT / "operations/catalogue/offer_skus.json",
        )
    )


@pytest.mark.parametrize("state", ["preview", "on_sale"])
def test_generated_landing_reaches_exact_purchase_forms(tmp_path: Path, state: str) -> None:
    inputs = replace(shipped_inputs(), offer_state=state)
    site = tmp_path / "site"
    shutil.copytree(SITE, site)
    catalogue.build(inputs, site)
    catalogue.validate_output(inputs, site)
    assert validate_public_site(site) == []
    landing = (site / "index.html").read_text(encoding="utf-8")
    assert "before anything is on sale" not in landing
    # The app remains the primary product; the shelf never bypasses buyer consent.
    assert "https://app.fluctara.com/session" in landing
    assert '<form class="purchase-form"' not in landing
    if state == "preview":
        assert "First release in preparation" in landing
        assert "View programme and buy" not in landing
        assert "Browse direct downloads" not in landing
        assert 'class="catalogue-feature-tax"' not in landing
    else:
        assert "First release in preparation" not in landing
        assert "Join the first-release list" not in landing
        assert landing.count("View programme and buy") == 3
        assert landing.count("Browse direct downloads") == 1
        prebuilt_pos = landing.index('id="prebuilt-programmes"')
        cta_pos = landing.index("Browse direct downloads")
        shelf_pos = landing.index("<!-- catalogue-feature:start -->")
        assert prebuilt_pos < cta_pos < shelf_pos
        assert landing.count("catalogue-card-preview") == 3
        assert (
            landing.count(
                '<p class="catalogue-feature-tax">'
                "plus VAT where applicable, calculated at checkout</p>"
            )
            == 3
        )
        for offer in inputs.offers[:3]:
            slug = offer["slug"]
            assert f'href="/programmes/{slug}/"' in landing
            assert escape(offer["name"]) in landing
            assert escape(str(inputs.previews[slug]["file"]), quote=True) in landing
            for variant in inputs.skus[slug].values():
                assert escape(variant["price_label"]) in landing
    for offer in inputs.offers:
        page = (site / "programmes" / offer["slug"] / "index.html").read_text(encoding="utf-8")
        if state == "preview":
            assert PUBLIC_PURCHASE_ENDPOINT not in page
            assert 'class="price-tax-note"' not in page
        else:
            assert page.count(f'action="{PUBLIC_PURCHASE_ENDPOINT}"') == 2
            assert (
                page.count(
                    '<p class="price-tax-note">'
                    "plus VAT where applicable, calculated at checkout</p>"
                )
                == 2
            )
            for variant in inputs.skus[offer["slug"]].values():
                assert f'name="sku_id" value="{variant["sku_id"]}"' in page
            assert page.count('name="immediate_digital_delivery_requested"') == 2
            assert page.count('name="statutory_rights_notice_acknowledged"') == 2
            assert "No account is required" in page


@pytest.mark.parametrize(
    "renderer", [catalogue.render_landing_catalogue, catalogue.render_landing_cta]
)
def test_landing_cannot_sell_without_complete_skus(
    renderer: Callable[[catalogue.CatalogueInputs], str],
) -> None:
    inputs = replace(shipped_inputs(), offer_state="on_sale", skus={})
    with pytest.raises(PublicationError, match="sellable unit"):
        renderer(inputs)


def test_on_sale_without_offers_does_not_invent_inventory() -> None:
    inputs = replace(shipped_inputs(), offer_state="on_sale", offers=[], skus={})
    assert "First release in preparation" in catalogue.render_landing_catalogue(inputs)
    assert "Browse direct downloads" not in catalogue.render_landing_cta(inputs)


def test_featured_labels_are_escaped() -> None:
    inputs = replace(shipped_inputs(), offer_state="on_sale")
    inputs.offers[0]["name"] = "Focus <study> & rest"
    html = catalogue.render_landing_catalogue(inputs)
    assert "Focus &lt;study&gt; &amp; rest" in html
    assert "Focus <study>" not in html


def test_featured_downloads_omit_preview_button_when_preview_absent() -> None:
    """Featured cards stay valid with their purchase link when preview metadata is absent."""
    inputs = replace(shipped_inputs(), offer_state="on_sale", previews={})
    html = catalogue.render_landing_catalogue(inputs)
    assert html.count("View programme and buy") == 3
    assert "catalogue-card-preview" not in html


@pytest.mark.parametrize(
    "malformed_html",
    [
        "<section id='prebuilt-programmes'>no markers here</section>",
        (
            "<!-- catalogue-cta:start -->a<!-- catalogue-cta:end -->"
            "<!-- catalogue-cta:start -->b<!-- catalogue-cta:end -->"
        ),
    ],
)
def test_replace_landing_ctas_rejects_zero_or_duplicate_marker_pairs(
    malformed_html: str,
) -> None:
    """Zero or duplicate landing CTA marker pairs fail closed with PublicationError."""
    fragment = "<!-- catalogue-cta:start -->cta<!-- catalogue-cta:end -->"
    with pytest.raises(PublicationError, match="expected one catalogue CTA marker pair"):
        catalogue.replace_landing_ctas(malformed_html, fragment)
