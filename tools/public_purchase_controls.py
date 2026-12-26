# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public offer purchase-control renderer
"""Render the exact purchase controls for validated public offer variants."""

from __future__ import annotations

from decimal import Decimal
from html import escape
from typing import Any

from tools.public_topic_content import PRICE_TAX_NOTE

PUBLIC_PURCHASE_ENDPOINT = "https://api.fluctara.com/api/v1/public-purchases/checkout"
#: What a buyer accepts before paying. Every purchase form carries this one text.
CONSENT_CONTROLS = """\
    <label><input type="checkbox" name="immediate_digital_delivery_requested" value="true" \
required><span>I request delivery of the file immediately after payment.</span></label>
    <label><input type="checkbox" name="statutory_rights_notice_acknowledged" value="true" \
required><span>I have read the <a href="/statutory-rights/">statutory rights notice</a> and \
understand that my right to withdraw within fourteen days ends when I download a \
file.</span></label>
    <p>Sold under the <a href="/terms-of-sale/">terms of sale</a> and licensed under the \
<a href="/licence/">personal use licence</a>. Your statutory rights are otherwise \
unaffected.</p>
"""


def render_preview_button(
    offer: dict[str, Any],
    preview: dict[str, Any],
    *,
    extra_class: str = "",
) -> str:
    """Render an inline preview trigger button for one validated offer excerpt."""

    carrier = f"{float(preview['carrier_hz']):g}"
    beat = f"{float(preview['beat_hz']):g}"
    seconds = int(round(float(preview["seconds"])))
    phase_name = escape(str(preview["phase_name"]), quote=True)
    start_min = f"{float(preview['phase_starts_at_minute']):g}"
    classes = f"btn btn-outline preview-trigger {extra_class}".strip()
    escaped_name = escape(str(offer["name"]), quote=True)
    return (
        f'<button type="button" class="{classes}" '
        f'aria-label="{seconds}s preview of {escaped_name}" '
        f'data-preview-src="{escape(str(preview["file"]), quote=True)}" '
        f'data-preview-title="{escaped_name} &middot; {seconds}-second excerpt" '
        f'data-preview-meta="Rendered at the {phase_name} phase parameters '
        f'({start_min} min in). {carrier} Hz carrier, {beat} Hz beat." '
        f'data-preview-beat-hz="{beat}">'
        f'<span aria-hidden="true">&#9654;</span> {seconds}s preview</button>'
    )


def render_featured_downloads(
    offers: list[dict[str, Any]],
    skus: dict[str, Any],
    previews: dict[str, dict[str, Any]] | None = None,
) -> str:
    """Link three validated on-sale offers to their previews, details and consent forms."""

    cards = []
    for offer in offers[:3]:
        slug = str(offer["slug"])
        variants = skus[slug]
        audio = escape(str(variants["audio"]["price_label"]))
        video = escape(str(variants["audiovisual"]["price_label"]))
        preview = previews.get(slug) if previews else None
        preview_btn = (
            render_preview_button(offer, preview, extra_class="catalogue-card-preview")
            if preview is not None
            else ""
        )
        cards.append(
            '<article class="catalogue-feature-card">'
            '<span class="status-pill status-implemented">Ready-made downloads</span>'
            f"<h3>{escape(str(offer['name']))}</h3>"
            f"<p>{int(offer['minutes'])} minutes · "
            "Audio: WAV, FLAC and MP3. Audio + video adds 1080p MP4.</p>"
            f'<p class="catalogue-feature-price">Audio {audio} · Audio + video {video}</p>'
            f'<p class="catalogue-feature-tax">{escape(PRICE_TAX_NOTE)}</p>'
            '<div class="catalogue-card-actions">'
            f"{preview_btn}"
            f'<a class="text-link" href="/programmes/{escape(slug, quote=True)}/">'
            'View programme and buy <span aria-hidden="true">&rarr;</span></a>'
            "</div>"
            "</article>"
        )
    return "".join(cards)


def _render_purchase_variant(
    offer: dict[str, Any],
    sku: dict[str, Any],
    *,
    terms_version: str,
    media_licence_version: str,
    statutory_rights_notice_version: str,
) -> str:
    amount = Decimal(int(sku["amount_minor"])) / Decimal(100)
    audiovisual = sku["kind"] == "audiovisual"
    label = "Audio + video" if audiovisual else "Audio"
    contents = "WAV, FLAC, MP3, and 1080p MP4" if audiovisual else "WAV, FLAC, and MP3"
    return f"""<div class="purchase-panel" \
itemscope itemtype="https://schema.org/Offer">
  <meta itemprop="name" content="{escape(str(offer["name"]), quote=True)} — {label}">
  <meta itemprop="priceCurrency" content="{escape(str(sku["currency"]), quote=True)}">
  <meta itemprop="price" content="{amount:.2f}">
  <link itemprop="availability" href="https://schema.org/InStock">
  <h3>{label}</h3>
  <p class="programme-price">{escape(str(sku["price_label"]))}</p>
  <p class="price-tax-note">{escape(PRICE_TAX_NOTE)}</p>
  <p>{contents}. The files are rendered in advance to the plan above, so they are \
available immediately; Polar Software, Inc. is the seller and takes the payment, and Fluctara \
sends a one-use download link to the purchase email. No account is required.</p>
  <form class="purchase-form" action="{escape(PUBLIC_PURCHASE_ENDPOINT, quote=True)}" \
method="post">
    <input type="hidden" name="sku_id" value="{escape(str(sku["sku_id"]), quote=True)}">
    <input type="hidden" name="locale" value="en-GB">
    <input type="hidden" name="terms_version" value="{escape(terms_version, quote=True)}">
    <input type="hidden" name="media_licence_version" \
value="{escape(media_licence_version, quote=True)}">
    <input type="hidden" name="statutory_rights_notice_version" \
value="{escape(statutory_rights_notice_version, quote=True)}">
    <label>Purchase email<input type="email" name="email" autocomplete="email" \
maxlength="320" required></label>
{CONSENT_CONTROLS}    <button class="btn btn-primary" type="submit" \
data-conversion="purchase-programme">Continue to secure checkout</button>
  </form>
</div>
"""


def render_offer_purchase(
    offer: dict[str, Any],
    variants: dict[str, Any],
    *,
    terms_version: str,
    media_licence_version: str,
    statutory_rights_notice_version: str,
) -> str:
    """Render both priced variants without making the application a prerequisite."""

    arguments = {
        "terms_version": terms_version,
        "media_licence_version": media_licence_version,
        "statutory_rights_notice_version": statutory_rights_notice_version,
    }
    return (
        '<section class="container offer-purchase"><h2>Choose your download</h2>'
        '<div class="purchase-variants">'
        + _render_purchase_variant(offer, variants["audio"], **arguments)
        + _render_purchase_variant(offer, variants["audiovisual"], **arguments)
        + "</div></section>"
    )
