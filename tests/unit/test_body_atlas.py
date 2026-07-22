# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Body Atlas Engine
"""Tests for the body atlas engine (chakra system, TCM meridians, SCPN mapping).

Covers the seven-chakra catalogue with ascending frequencies and its complete
1–16 SCPN-layer partition, the twelve-meridian catalogue with yin/yang balance
and 24-hour peak-hour coverage, single-chakra and single-meridian lookup with
the invalid-id ``None`` returns, acupoint listing and per-meridian filtering,
the SCPN-layer→chakra reverse map at both poles and out of range, and the
active-meridian-by-hour lookup across the ordinary and midnight-wrapping bands.

Relocated from the dissolved test_new_modules.py bucket (the only cover of this
engine — there was no test_atlas_engine.py) and extended with the direct
get_chakra/get_meridian valid-and-invalid paths to reach full coverage.
"""

from __future__ import annotations

from typing import Any

from fluctara.atlas.body_atlas import BodyAtlas
from tests.unit._optional import must


class TestChakras:
    def setup_method(self) -> Any:
        self.engine = BodyAtlas()

    def test_seven_chakras(self) -> None:
        assert len(self.engine.get_chakras()) == 7

    def test_chakra_frequencies_ascending(self) -> None:
        freqs = [c["frequency_hz"] for c in self.engine.get_chakras()]
        assert freqs == sorted(freqs), "Chakra frequencies should ascend root→crown"

    def test_chakra_all_have_scpn_mapping(self) -> None:
        for ch in self.engine.get_chakras():
            assert len(ch["scpn_layers"]) > 0
            assert all(1 <= layer <= 16 for layer in ch["scpn_layers"])

    def test_chakra_scpn_layers_cover_all_16(self) -> None:
        all_layers: set[int] = set()
        for ch in self.engine.get_chakras():
            all_layers.update(ch["scpn_layers"])
        assert all_layers == set(range(1, 17)), f"Missing layers: {set(range(1, 17)) - all_layers}"

    def test_get_chakra_valid_and_invalid(self) -> None:
        root = self.engine.get_chakra("root")
        assert root is not None
        assert root["name"] == "Root"
        assert self.engine.get_chakra("no_such_chakra") is None

    def test_scpn_layer_to_chakra_root(self) -> None:
        ch = self.engine.scpn_layer_to_chakra(1)
        assert ch is not None
        assert ch["name"] == "Root"

    def test_scpn_layer_to_chakra_crown(self) -> None:
        ch = self.engine.scpn_layer_to_chakra(16)
        assert ch is not None
        assert ch["name"] == "Crown"

    def test_scpn_layer_invalid(self) -> None:
        assert self.engine.scpn_layer_to_chakra(99) is None


class TestMeridians:
    def setup_method(self) -> Any:
        self.engine = BodyAtlas()

    def test_twelve_meridians(self) -> None:
        assert len(self.engine.get_meridians()) == 12

    def test_meridian_yin_yang_balance(self) -> None:
        meridians = self.engine.get_meridians()
        yin = sum(1 for m in meridians if m["yin_yang"] == "yin")
        yang = sum(1 for m in meridians if m["yin_yang"] == "yang")
        assert yin == yang == 6

    def test_meridian_peak_hours_cover_24h(self) -> None:
        hours: set[int] = set()
        for m in self.engine.get_meridians():
            start, end = m["peak_hour_start"], m["peak_hour_end"]
            if start < end:
                hours.update(range(start, end))
            else:
                hours.update(range(start, 24))
                hours.update(range(0, end))
        assert len(hours) == 24

    def test_get_meridian_valid_and_invalid(self) -> None:
        lung = self.engine.get_meridian("lung")
        assert lung is not None
        assert lung["abbreviation"] == "LU"
        assert self.engine.get_meridian("no_such_meridian") is None

    def test_active_meridian_noon(self) -> None:
        m = self.engine.active_meridian_for_hour(12)
        assert m is not None
        assert m["name"] == "Heart"

    def test_active_meridian_midnight_wraps(self) -> None:
        # Hour 0 falls in the Gallbladder band (23→1), which wraps past midnight.
        m = self.engine.active_meridian_for_hour(0)
        assert m is not None
        assert m["name"] == "Gallbladder"

    def test_active_meridian_out_of_range_hour_is_normalised(self) -> None:
        # Hours are taken modulo 24, so 36 resolves like 12 (Heart).
        assert must(self.engine.active_meridian_for_hour(36))["name"] == "Heart"

    def test_active_meridian_after_wrapping_band(self) -> None:
        # Hour 2 makes the wrapping Gallbladder band (23→1) be tested and skipped
        # before the Liver band (1→3) matches — exercising the non-match branch
        # of the midnight-wrapping comparison.
        assert must(self.engine.active_meridian_for_hour(2))["name"] == "Liver"


class TestAcupoints:
    def setup_method(self) -> Any:
        self.engine = BodyAtlas()

    def test_acupoints_all_have_required_fields(self) -> None:
        points = self.engine.get_acupoints()
        assert len(points) >= 10
        for p in points:
            assert {"point_id", "name", "location", "indication", "meridian"} <= p.keys()

    def test_acupoints_filter_by_meridian(self) -> None:
        li_points = self.engine.get_acupoints("LI")
        assert li_points
        assert all(p["meridian"] == "LI" for p in li_points)

    def test_acupoints_filter_is_case_insensitive(self) -> None:
        assert self.engine.get_acupoints("li") == self.engine.get_acupoints("LI")
