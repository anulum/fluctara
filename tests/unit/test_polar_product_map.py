# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Provider product map tests
"""That an unmapped sellable unit is found by a command, not by a buyer.

Without this check the first sign of a missing mapping is
``CommerceTransitionError("order SKU has no provider product mapping")``
raised at the moment somebody clicks pay. The failure is late, it is customer
facing, and it is entirely preventable by comparing two local files.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest
from tools.check_polar_product_map import ENVIRONMENT_KEY, check, skeleton, sku_ids


def complete_map() -> str:
    return json.dumps({sku: f"prod_{index}" for index, sku in enumerate(sku_ids())})


def test_the_skeleton_names_every_sellable_unit_and_nothing_else() -> None:
    assert sorted(json.loads(skeleton())) == sorted(sku_ids())
    assert set(json.loads(skeleton()).values()) == {""}


def test_a_complete_map_passes(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENVIRONMENT_KEY, complete_map())
    assert check() == 0


def test_an_unset_map_fails_rather_than_defaulting_to_empty(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``config.py`` returns {} for an unset map, which reads as "no products".

    That is the right thing for the loader and the wrong thing for a deployment
    check: an empty map is not a configured shop, it is an unconfigured one.
    """

    monkeypatch.delenv(ENVIRONMENT_KEY, raising=False)
    assert check() == 1


@pytest.mark.parametrize("broken", ["not json", "[]", '"a string"', "{}"])
def test_a_malformed_map_fails(broken: str, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(ENVIRONMENT_KEY, broken)
    assert check() == 1


def test_a_missing_unit_is_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    partial = json.loads(complete_map())
    partial.pop(sku_ids()[0])
    monkeypatch.setenv(ENVIRONMENT_KEY, json.dumps(partial))
    assert check() == 1


def test_an_empty_product_id_is_caught(monkeypatch: pytest.MonkeyPatch) -> None:
    """A skeleton pasted in without being filled would otherwise pass as present."""

    partial = json.loads(complete_map())
    partial[sku_ids()[0]] = ""
    monkeypatch.setenv(ENVIRONMENT_KEY, json.dumps(partial))
    assert check() == 1


def test_a_unit_that_is_not_in_the_catalogue_is_caught(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Usually a SKU renamed on one side only, which would sell the wrong thing."""

    extra = json.loads(complete_map())
    extra["no-such-sku"] = "prod_orphan"
    monkeypatch.setenv(ENVIRONMENT_KEY, json.dumps(extra))
    assert check() == 1


def test_the_map_covers_exactly_fifteen_audio_and_audiovisual_pairs() -> None:
    ids = sku_ids()
    audio = {sku.removesuffix("-audio") for sku in ids if sku.endswith("-audio")}
    audiovisual = {sku.removesuffix("-audiovisual") for sku in ids if sku.endswith("-audiovisual")}

    assert len(ids) == 30
    assert len(audio) == 15
    assert audiovisual == audio


# --- the command line ----------------------------------------------------------


def test_skeleton_mode_prints_the_object_to_fill_in(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import tools.check_polar_product_map as tool

    monkeypatch.setattr(sys, "argv", ["check_polar_product_map.py", "--skeleton"])
    assert tool.main() == 0
    assert sorted(json.loads(capsys.readouterr().out)) == sorted(sku_ids())


def test_check_mode_reports_a_complete_map(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import tools.check_polar_product_map as tool

    monkeypatch.setenv(ENVIRONMENT_KEY, complete_map())
    monkeypatch.setattr(sys, "argv", ["check_polar_product_map.py", "--check"])
    assert tool.main() == 0
    assert "PASS" in capsys.readouterr().out


def test_check_mode_reports_an_incomplete_map(monkeypatch: pytest.MonkeyPatch) -> None:
    import tools.check_polar_product_map as tool

    monkeypatch.delenv(ENVIRONMENT_KEY, raising=False)
    monkeypatch.setattr(sys, "argv", ["check_polar_product_map.py", "--check"])
    assert tool.main() == 1


def test_a_product_id_that_is_absurdly_long_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``config.py`` caps it at 256; the check should not let a longer one past."""

    mapping = json.loads(complete_map())
    mapping[sku_ids()[0]] = "x" * 300
    monkeypatch.setenv(ENVIRONMENT_KEY, json.dumps(mapping))
    assert check() == 1


def test_missing_companion_settings_are_named_not_merely_implied(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """A complete map with no token is a shop that still cannot take a payment."""

    import tools.check_polar_product_map as tool

    for key in tool.COMPANION_KEYS:
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv(ENVIRONMENT_KEY, complete_map())
    assert check() == 0
    assert "also unset" in capsys.readouterr().err


def test_the_catalogue_must_exist_before_a_map_can_be_checked(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import tools.check_polar_product_map as tool

    monkeypatch.setattr(tool, "SKUS_PATH", tmp_path / "absent.json")
    with pytest.raises(SystemExit, match="run export_offer_skus"):
        tool.sku_ids()


@pytest.mark.parametrize("kind", ["shared_product", "duplicate_sku", "whitespace"])
def test_ambiguous_map_is_rejected(kind: str, monkeypatch: pytest.MonkeyPatch) -> None:
    mapping = json.loads(complete_map())
    first, second = sku_ids()[:2]
    if kind == "shared_product":
        mapping[second] = mapping[first]
    elif kind == "whitespace":
        mapping[first] = " " + mapping[first]
    raw = json.dumps(mapping)
    if kind == "duplicate_sku":
        raw = raw[:-1] + f', "{first}": "another-product"' + "}"
    monkeypatch.setenv(ENVIRONMENT_KEY, raw)
    assert check() == 1
