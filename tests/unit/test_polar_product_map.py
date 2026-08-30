# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Provider product map tests
"""That an unmapped sellable unit is found by a command, not by a buyer.

Without this check the first sign of a missing mapping is
``CommerceTransitionError("order SKU has no sandbox provider product mapping")``
raised at the moment somebody clicks pay. The failure is late, it is customer
facing, and it is entirely preventable by comparing two local files.
"""

from __future__ import annotations

import json

import pytest
from tools.check_polar_product_map import ENVIRONMENT_KEY, check, skeleton, sku_ids


def complete_map() -> str:
    return json.dumps({sku: "prod_test" for sku in sku_ids()})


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


def test_the_map_covers_exactly_the_fifteen_offers() -> None:
    ids = sku_ids()
    assert len(ids) == 15
    assert all(sku.endswith("-audio") for sku in ids)
