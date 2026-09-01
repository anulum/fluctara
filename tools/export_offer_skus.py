#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Derive the sellable units from the offers and the published prices.
"""Name two sellable variants per programme, priced by the band the page publishes.

A purchase form posts a ``sku_id`` and nothing else about the price, so the SKU
is where the page and the checkout have to agree. It is derived here rather than
authored, from two things that already exist: the offers, and the length bands
written once in ``public_topic_content``. A price is therefore never typed twice.

**Two SKUs per programme rather than one per band.** Both would charge the same
amount, and the pricing page prices by length. What differs is the receipt: a
band SKU tells a buyer they bought "audio, 25 to 45 minutes", which is not the
thing they chose, and it makes every support question start with an
investigation. The programme is what was chosen, so the programme is what is
sold.

**One audio SKU and one audiovisual SKU, rather than one per format.** The page says all three
audio formats arrive at no difference in price. Splitting them would be a change
to the product, not to its naming. The audiovisual variant adds the MP4 beside
those same three files, exactly as the pricing page promises.

Each audio SKU carries the three asset ids it entitles and each audiovisual SKU
carries those three plus the MP4, so the link from a payment to the bytes is data
rather than a convention someone has to remember. The assets themselves come
from ``offer_assets.json`` and must already exist: a SKU that promises an object
nobody rendered is refused here rather than at the moment a buyer clicks
download.

``--check`` fails if the committed export has gone stale, so an offer whose
length moved between bands cannot be sold at the old price.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from tools.public_topic_content import LENGTH_BANDS, band_for  # noqa: E402

SKU_SCHEMA = "fluctara.public-offer-skus.v2"

OFFERS_PATH = REPO / "operations/catalogue/build_offers.json"
ASSETS_PATH = REPO / "operations/catalogue/offer_assets.json"
SKUS_PATH = REPO / "operations/catalogue/offer_skus.json"

CURRENCY = "EUR"

#: The formats one audio purchase entitles, in the order a buyer meets them.
AUDIO_FORMATS: tuple[str, ...] = ("wav_48000_24", "flac_48000_24", "mp3_320_cbr")
VIDEO_FORMAT = "mp4_1080p30"


class SkuError(ValueError):
    """A sellable unit that could not be priced or could not be delivered."""


def load(path: Path, key: str) -> list[dict[str, Any]]:
    """Return one list from a catalogue document."""

    if not path.is_file():
        # ``relative_to`` raises for a path outside the repository, so an
        # error path built from it can fail while reporting a failure.
        shown = path.relative_to(REPO) if path.is_relative_to(REPO) else path
        raise SkuError(f"missing {shown}")
    document: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return list(document[key])


def project() -> dict[str, Any]:
    """Return the sellable units for every published offer."""

    offers = load(OFFERS_PATH, "offers")
    assets = {str(asset["asset_id"]): asset for asset in load(ASSETS_PATH, "assets")}

    skus: list[dict[str, Any]] = []
    for offer in offers:
        slug = str(offer["slug"])
        minutes = int(offer["minutes"])
        try:
            band = band_for(minutes)
        except ValueError as error:
            raise SkuError(f"{slug}: {error}") from error

        entitles = [f"{slug}-{format_id}" for format_id in AUDIO_FORMATS]
        missing = [asset_id for asset_id in entitles if asset_id not in assets]
        if missing:
            raise SkuError(f"{slug}: no rendered object for {', '.join(missing)}")

        common = {
            "slug": slug,
            "name": str(offer["name"]),
            "minutes": minutes,
            "band": band.label,
            "currency": CURRENCY,
        }
        skus.append(
            {
                **common,
                "sku_id": f"{slug}-audio",
                "kind": "audio",
                "amount_minor": band.euro_audio * 100,
                "price_label": band.audio_price,
                "entitles": entitles,
                "byte_length": sum(int(assets[a]["byte_length"]) for a in entitles),
            }
        )
        video_asset = f"{slug}-{VIDEO_FORMAT}"
        if video_asset not in assets:
            raise SkuError(f"{slug}: no rendered object for {video_asset}")
        audiovisual_entitles = [*entitles, video_asset]
        skus.append(
            {
                **common,
                "sku_id": f"{slug}-audiovisual",
                "kind": "audiovisual",
                "amount_minor": band.euro_video * 100,
                "price_label": band.video_price,
                "entitles": audiovisual_entitles,
                "byte_length": sum(
                    int(assets[asset_id]["byte_length"]) for asset_id in audiovisual_entitles
                ),
            }
        )

    return {
        "schema_id": SKU_SCHEMA,
        "currency": CURRENCY,
        "bands": [
            {
                "label": band.label,
                "minutes_from": band.minutes_from,
                "minutes_to": band.minutes_to,
                "audio_amount_minor": band.euro_audio * 100,
                "video_amount_minor": band.euro_video * 100,
            }
            for band in LENGTH_BANDS
        ],
        "skus": skus,
    }


def render(document: dict[str, Any]) -> str:
    """Return the document as the bytes that belong on disk."""

    return json.dumps(document, indent=2, sort_keys=True) + "\n"


def main() -> int:
    """Command line entry point."""

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Fail if the committed file is stale")
    arguments = parser.parse_args()

    try:
        text = render(project())
    except SkuError as error:
        print(f"offer-skus: FAIL — {error}", file=sys.stderr)
        return 1

    if arguments.check:
        current = SKUS_PATH.read_text(encoding="utf-8") if SKUS_PATH.is_file() else ""
        if current != text:
            print("offer-skus: FAIL — committed projection is stale", file=sys.stderr)
            return 1
        print("offer-skus: PASS (projection matches the offers and the published prices)")
        return 0

    SKUS_PATH.write_text(text, encoding="utf-8")
    skus = json.loads(text)["skus"]
    total = sum(int(s["amount_minor"]) for s in skus)
    print(
        f"offer-skus: PASS ({len(skus)} sellable units, "
        f"{total / 100:.0f} {CURRENCY} if somebody bought every one)"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
