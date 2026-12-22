# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Every numeric API field states its unit
"""The OpenAPI document states a unit for every numeric field, and the registry stays exact."""

from __future__ import annotations

import json
import re
from collections import Counter
from typing import Any

import pytest

from fluctara.api.field_units import (
    REGISTRY_PATH,
    FieldUnits,
    UnknownUnitError,
    annotate_units,
    field_units,
    numeric_fields,
)
from fluctara.server import create_app


@pytest.fixture(scope="module")
def document() -> dict[str, Any]:
    """Build the application's annotated OpenAPI document once."""
    return create_app().openapi()


def test_every_numeric_field_and_parameter_is_annotated(document: dict[str, Any]) -> None:
    """Exactly one of a unit or a reason for its absence is present on each field."""
    fields = list(numeric_fields(document))
    assert len(fields) > 1_800
    for owner, name, field in fields:
        assert ("x-unit" in field) != ("x-unit-status" in field), f"{owner}.{name}"


def test_representative_units_are_stated(document: dict[str, Any]) -> None:
    """Suffix, name, owner, list and parameter lookups give the unit the code uses."""
    schemas = document["components"]["schemas"]
    expected = {
        ("BinauralRequest", "sample_rate"): "Hz",
        ("ANSMetricsInput", "heart_rate"): "/min",
        ("SpatialRequest", "azimuth"): "deg",
        ("StructuredProtocolRequest", "duration"): "min",
        ("SweatRequest", "sweat_rate_ml_h"): "mL/h",
        ("HRVUpdate", "rr_intervals"): "ms",
        ("ByteRange", "end"): "By",
        ("PACRequest", "signal"): "uV",
        ("StateResponse", "time"): "s",
    }
    for (owner, name), unit in expected.items():
        assert schemas[owner]["properties"][name]["x-unit"] == unit, (owner, name)
    assert schemas["PhysicalQuantity"]["properties"]["value"]["x-unit-status"] == "contextual"
    assert schemas["MbllRequest"]["properties"]["intensities"]["x-unit-status"] == "relative"
    assert schemas["PlayRecordRequest"]["properties"]["duration_listened"]["x-unit-status"] == (
        "uninterpreted"
    )


def test_the_registry_names_only_existing_fields_once(document: dict[str, Any]) -> None:
    """A renamed or removed field leaves no stale entry, and no field is assigned twice."""
    raw = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    qualified = {f"{owner}.{name}" for owner, name, _ in numeric_fields(document)}
    names = {name for _, name, _ in numeric_fields(document)}
    by_name = [name for group in raw["fields"].values() for name in group]
    by_name += raw["contextual"] + raw["dimensionless"]
    assert [name for name, count in Counter(by_name).items() if count > 1] == []
    assert set(by_name) - names == set()
    by_owner = [*raw["qualified"], *raw["relative"], *raw["uninterpreted"]]
    assert [key for key, count in Counter(by_owner).items() if count > 1] == []
    assert set(by_owner) - qualified == set()


def test_no_field_is_left_undeclared() -> None:
    """The mark stays readable for users of the module, and no field may carry it again."""
    assert field_units().undeclared == frozenset()
    units = FieldUnits({}, {}, (), frozenset(), undeclared=frozenset({"Old.value"}))
    assert units.annotation("Old", "value") == {"x-unit-status": "undeclared"}


def test_units_are_plain_ucum_terms() -> None:
    """Units hold only characters UCUM terms use, so a parser can read them."""
    raw = json.loads(REGISTRY_PATH.read_text(encoding="utf-8"))
    for unit in {*raw["suffixes"].values(), *raw["fields"], *raw["qualified"].values()}:
        assert re.fullmatch(r"[A-Za-z0-9/%'\[\]{} -]+", unit), unit


def test_an_unregistered_numeric_field_is_refused() -> None:
    """Numbers, lists and unions of numbers all need a unit; other fields do not."""
    for schema in (
        {"type": "integer"},
        {"type": "array", "items": {"type": "array", "items": {"type": "number"}}},
        {"anyOf": [{"type": "number"}, {"type": "null"}]},
    ):
        for new in (
            {"components": {"schemas": {"New": {"properties": {"mystery": schema}}}}, "paths": {}},
            {"paths": {"/new": {"get": {"parameters": [{"name": "mystery", "schema": schema}]}}}},
        ):
            with pytest.raises(UnknownUnitError, match=r"\.mystery has no unit"):
                annotate_units(json.loads(json.dumps(new)))
    text = {
        "paths": {"/new": {"get": {"parameters": [{"name": "q", "schema": {"type": "string"}}]}}}
    }
    assert annotate_units(json.loads(json.dumps(text))) == text
