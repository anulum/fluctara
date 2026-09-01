# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sellable unit tests
"""That the price on the page is the price in the checkout, and that a sold unit
can actually be delivered.

Two copies of a price is the one duplication a shop cannot survive: the page says
one number, the checkout charges another, and the customer is right either way.
These bind the two together and refuse a unit whose bytes do not exist.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any

import pytest
from tools.export_offer_skus import AUDIO_FORMATS, SKUS_PATH, VIDEO_FORMAT, SkuError, project
from tools.public_topic_content import LENGTH_BANDS, band_for

ROOT = Path(__file__).resolve().parents[2]
PRICING_HTML = (ROOT / "docs/site/pricing/index.html").read_text(encoding="utf-8")


def offers() -> list[dict[str, Any]]:
    document: dict[str, Any] = json.loads(
        (ROOT / "operations/catalogue/build_offers.json").read_text(encoding="utf-8")
    )
    return list(document["offers"])


# --- the bands cover the catalogue, with no gap and no overlap ----------------


def test_the_bands_are_contiguous_and_leave_no_length_unpriced() -> None:
    """A session that falls between two bands has no price at all."""

    for earlier, later in zip(LENGTH_BANDS, LENGTH_BANDS[1:], strict=False):
        assert later.minutes_from == earlier.minutes_to + 1


def test_every_offer_falls_in_exactly_one_band() -> None:
    for offer in offers():
        matches = [band for band in LENGTH_BANDS if band.holds(int(offer["minutes"]))]
        assert len(matches) == 1, f"{offer['slug']} at {offer['minutes']} minutes"


def test_a_length_outside_every_band_is_refused_rather_than_guessed() -> None:
    with pytest.raises(ValueError, match="no published price band"):
        band_for(120)


def test_video_costs_double_the_audio_price() -> None:
    """The page states the relation, so assert it rather than trusting the digits."""

    for band in LENGTH_BANDS:
        assert band.euro_video == band.euro_audio * 2


# --- and the page shows exactly those prices ----------------------------------


def test_the_published_page_shows_the_bands_it_is_generated_from() -> None:
    """The prices were prose. Now they are read from one place; this pins that."""

    for band in LENGTH_BANDS:
        assert band.label in PRICING_HTML, band.label
        assert band.audio_price in PRICING_HTML, band.audio_price
        assert band.video_price in PRICING_HTML, band.video_price


def test_no_price_appears_on_the_pricing_page_that_no_band_declares() -> None:
    """Catches a stray figure left behind by an edit to the prose around them."""

    declared = {band.audio_price for band in LENGTH_BANDS} | {
        band.video_price for band in LENGTH_BANDS
    }
    # The annual application membership price is stated separately.
    allowed = declared | {"99 EUR"}
    found = set(re.findall(r"\d+ EUR", PRICING_HTML))
    assert found <= allowed, f"unexplained prices on the pricing page: {sorted(found - allowed)}"


# --- a sellable unit has to be deliverable ------------------------------------


def test_two_sellable_variants_per_programme() -> None:
    document = project()
    assert len(document["skus"]) == len(offers()) * 2
    assert len({sku["sku_id"] for sku in document["skus"]}) == len(offers()) * 2


def test_each_unit_is_priced_by_its_own_length_band() -> None:
    for sku in project()["skus"]:
        band = band_for(int(sku["minutes"]))
        expected_amount = band.euro_video if sku["kind"] == "audiovisual" else band.euro_audio
        expected_label = band.video_price if sku["kind"] == "audiovisual" else band.audio_price
        assert sku["amount_minor"] == expected_amount * 100
        assert sku["price_label"] == expected_label
        assert sku["band"] == band.label


def test_each_audio_unit_entitles_all_three_formats_at_one_price() -> None:
    """The page says three formats at no difference in price, so one unit buys all."""

    for sku in (item for item in project()["skus"] if item["kind"] == "audio"):
        assert [entitled.rsplit("-", 1)[-1] for entitled in sku["entitles"]] == [
            fmt.rsplit("-", 1)[-1] for fmt in AUDIO_FORMATS
        ]
        assert len(sku["entitles"]) == 3


def test_audiovisual_variant_adds_mp4_beside_the_same_three_audio_files() -> None:
    """The pricing page says video arrives alongside audio, not instead of it."""

    for sku in (item for item in project()["skus"] if item["kind"] == "audiovisual"):
        assert len(sku["entitles"]) == 4
        assert sku["entitles"][-1].endswith(f"-{VIDEO_FORMAT}")
        assert [item.rsplit("-", 1)[-1] for item in sku["entitles"][:3]] == [
            item.rsplit("-", 1)[-1] for item in AUDIO_FORMATS
        ]


def test_a_unit_whose_objects_do_not_exist_is_refused() -> None:
    """A SKU promising bytes nobody rendered fails here, not at the download."""

    import tools.export_offer_skus as skus

    original = skus.AUDIO_FORMATS
    try:
        skus.AUDIO_FORMATS = (*original, "opus_128")
        with pytest.raises(SkuError, match="no rendered object"):
            skus.project()
    finally:
        skus.AUDIO_FORMATS = original


def test_an_audiovisual_unit_without_its_video_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Audio availability cannot silently stand in for the promised MP4."""

    import tools.export_offer_skus as skus

    original = skus.load

    def without_video(path: Path, key: str) -> list[dict[str, Any]]:
        items = original(path, key)
        if key == "assets":
            return [item for item in items if item["media_type"] != "video/mp4"]
        return items

    monkeypatch.setattr(skus, "load", without_video)
    with pytest.raises(SkuError, match="mp4_1080p30"):
        skus.project()


def test_the_committed_projection_is_current() -> None:
    """An offer whose length moved between bands must not sell at the old price."""

    committed = json.loads(SKUS_PATH.read_text(encoding="utf-8"))
    assert committed == project()


# --- the command line, and every refusal it can reach --------------------------


def test_check_passes_against_the_committed_projection(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import tools.export_offer_skus as skus

    monkeypatch.setattr(sys, "argv", ["export_offer_skus.py", "--check"])
    assert skus.main() == 0
    assert "PASS" in capsys.readouterr().out


def test_check_fails_when_the_committed_projection_is_stale(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An offer whose length moved between bands must not sell at the old price."""

    import tools.export_offer_skus as skus

    stale = tmp_path / "offer_skus.json"
    stale.write_text('{"schema_id": "wrong", "skus": []}\n', encoding="utf-8")
    monkeypatch.setattr(skus, "SKUS_PATH", stale)
    monkeypatch.setattr(sys, "argv", ["export_offer_skus.py", "--check"])
    assert skus.main() == 1


def test_check_fails_when_nothing_has_been_exported_yet(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import tools.export_offer_skus as skus

    monkeypatch.setattr(skus, "SKUS_PATH", tmp_path / "absent.json")
    monkeypatch.setattr(sys, "argv", ["export_offer_skus.py", "--check"])
    assert skus.main() == 1


def test_writing_the_projection_produces_the_bytes_that_belong_on_disk(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import tools.export_offer_skus as skus

    target = tmp_path / "offer_skus.json"
    monkeypatch.setattr(skus, "SKUS_PATH", target)
    monkeypatch.setattr(sys, "argv", ["export_offer_skus.py"])
    assert skus.main() == 0
    assert json.loads(target.read_text(encoding="utf-8")) == skus.project()
    assert "30 sellable units" in capsys.readouterr().out


def test_cli_reports_projection_errors_without_a_traceback(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import tools.export_offer_skus as skus

    def refuse() -> dict[str, Any]:
        raise SkuError("deliberate projection refusal")

    monkeypatch.setattr(skus, "project", refuse)
    monkeypatch.setattr(sys, "argv", ["export_offer_skus.py"])
    assert skus.main() == 1
    assert "deliberate projection refusal" in capsys.readouterr().err


def test_module_entry_point_returns_the_cli_status(monkeypatch: pytest.MonkeyPatch) -> None:
    import runpy

    import tools.export_offer_skus as skus

    monkeypatch.setattr(sys, "argv", ["export_offer_skus.py", "--check"])
    assert skus.__file__ is not None
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(skus.__file__, run_name="__main__")
    assert stopped.value.code == 0


def test_a_missing_catalogue_file_is_named_rather_than_traced(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The operator needs to know which file, not which line raised."""

    import tools.export_offer_skus as skus

    monkeypatch.setattr(skus, "ASSETS_PATH", tmp_path / "no-assets.json")
    with pytest.raises(SkuError, match="missing "):
        skus.project()


def test_an_offer_outside_every_band_is_reported_with_its_slug(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """ "No band covers 120 minutes" is useless without knowing which offer."""

    import tools.export_offer_skus as skus

    def one_long_offer(path: Path, key: str) -> list[dict[str, Any]]:
        if key == "offers":
            return [{"slug": "impossible", "name": "X", "minutes": 120}]
        return original(path, key)

    original = skus.load
    monkeypatch.setattr(skus, "load", one_long_offer)
    with pytest.raises(SkuError, match="impossible: no published price band"):
        skus.project()


def test_the_rendered_document_is_stable_across_calls() -> None:
    """It is committed, so a reordered render would show as a spurious diff."""

    import tools.export_offer_skus as skus

    assert skus.render(skus.project()) == skus.render(skus.project())
