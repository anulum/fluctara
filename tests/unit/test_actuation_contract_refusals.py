# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Every refusal of the v1 actuation contracts
"""Each actuation rule refuses one precise mutation of the shared wire fixtures.

The intent and the intervention IR come from the fixtures Rust and Python share; every
case changes one thing and requires the rule's own message. The bounded helpers for
time points, optional bounds, identifiers and extension data are pinned directly.
"""

from __future__ import annotations

import copy
import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest
from pydantic import ValidationError

from fluctara.contracts import actuation
from fluctara.contracts.actuation import (
    MAX_EXTENSION_DEPTH,
    MAX_WIRE_INTEGER,
    parse_actuation_contract,
)
from fluctara.contracts.frames import TimePoint

FIXTURES: list[dict[str, Any]] = json.loads(
    Path("tests/fixtures/actuation_contract_v1_examples.json").read_text(encoding="utf-8")
)

Edit = Callable[[dict[str, Any]], None]


def _set(path: str, value: object) -> Edit:
    """Set a dotted path (list indexes as numbers) of a contract payload."""

    def apply(contract: dict[str, Any]) -> None:
        *parents, leaf = path.split(".")
        node: Any = contract
        for part in parents:
            node = node[int(part)] if part.isdigit() else node[part]
        node[int(leaf) if leaf.isdigit() else leaf] = value

    return apply


INTENT_REFUSALS: list[tuple[str, Edit, str]] = [
    (
        "unordered intensity",
        _set("channels.0.intensity.nominal.value", 0.05),
        "intensity bounds are unordered",
    ),
    (
        "envelope origin",
        _set("channels.0.envelope.points.0.offset_ns", 5),
        "envelope must start at offset zero",
    ),
    (
        "envelope order",
        _set("channels.0.envelope.points.1.offset_ns", 0),
        "envelope offsets must increase strictly",
    ),
    (
        "envelope length",
        _set("channels.0.envelope.points.2.offset_ns", 20_000_000_000),
        "envelope exceeds contract duration",
    ),
]


def _detach(contract: dict[str, Any]) -> None:
    """Take the audio channel out of every coupling group."""
    contract["coupling_groups"][0]["channel_ids"].remove("audio-main")


def _double(contract: dict[str, Any]) -> None:
    """Put the audio channel into a second coupling group as well."""
    contract["coupling_groups"][1]["channel_ids"].append("audio-main")


IR_REFUSALS: list[tuple[str, Edit, str]] = [
    (
        "electrical route",
        _set("channels.5.site.placement", "transthoracic_pads"),
        "electrical surface cannot use",
    ),
    (
        "artifact with a route",
        _set("channels.0.delivery_mode", "non_actuating_artifact"),
        "must be unqualified and route-free",
    ),
    (
        "segment length",
        _set("channels.0.segments.0.duration_ns", 20_000_000_000),
        "command segment exceeds intervention duration",
    ),
    (
        "unlimited target",
        _set("channels.0.segments.0.target.unit_ucum", "dB"),
        "lacks a same-unit safety limit",
    ),
    ("two coupling groups", _double, "channel belongs to more than one coupling group"),
    (
        "stop group",
        _set("channels.0.stop_group_id", "other-stop"),
        "channel stop group does not match coupling group",
    ),
    ("ungrouped channel", _detach, "every intervention channel must belong to one coupling group"),
]


@pytest.mark.parametrize(
    ("index", "edit", "message"),
    [(0, edit, message) for _, edit, message in INTENT_REFUSALS]
    + [(1, edit, message) for _, edit, message in IR_REFUSALS],
    ids=[case for case, _, _ in INTENT_REFUSALS + IR_REFUSALS],
)
def test_each_rule_refuses_its_mutation(index: int, edit: Edit, message: str) -> None:
    """The shared fixture parses; each single mutation is refused by its own rule."""
    parse_actuation_contract(FIXTURES[index])
    payload = copy.deepcopy(FIXTURES[index])
    edit(payload)
    with pytest.raises(ValidationError, match=message):
        parse_actuation_contract(payload)


def test_emitted_energy_and_exact_time_bounds() -> None:
    """Only active sensing names emitted energy; time integers stay exactly representable."""
    with pytest.raises(ValueError, match="valid only for active sensing"):
        actuation._validate_energy_modality("audio_air", "light")
    start = cast(dict[str, Any], FIXTURES[1]["timing"]["start"])
    for field in ("ticks", "uncertainty_ns", "sequence"):
        point = TimePoint.model_construct(**{**start, field: MAX_WIRE_INTEGER + 1})
        with pytest.raises(ValueError, match="exceeds the cross-runtime exact-integer maximum"):
            actuation._validate_time_point(point)


@pytest.mark.parametrize(
    ("minimum", "maximum", "message"),
    [
        (None, None, "at least one bound is required"),
        (math.inf, None, "minimum must be finite"),
        (None, math.nan, "maximum must be finite"),
        (2.0, 1.0, "minimum cannot exceed maximum"),
    ],
)
def test_optional_bounds_need_one_finite_ordered_bound(
    minimum: float | None, maximum: float | None, message: str
) -> None:
    """A bound pair needs at least one bound, finite values and order."""
    with pytest.raises(ValueError, match=message):
        actuation._validate_optional_bounds(minimum, maximum)


def test_identifiers_must_be_unique() -> None:
    """A repeated identifier is refused with the field it repeats in."""
    with pytest.raises(ValueError, match="duplicate identifier in segment_id"):
        actuation._require_unique("segment_id", ["a", "a"])


def _nested(depth: int) -> object:
    """Return a list nested ``depth`` levels deep."""
    value: object = 0
    for _ in range(depth):
        value = [value]
    return value


@pytest.mark.parametrize(
    ("extras", "message"),
    [
        (
            {f"x-{index}": 1 for index in range(actuation.MAX_EXTENSIONS + 1)},
            "too many extension fields",
        ),
        ({"x-deep": _nested(MAX_EXTENSION_DEPTH)}, "extension data exceeds complexity bounds"),
        (
            {"x-wide": list(range(actuation.MAX_EXTENSION_NODES))},
            "extension data exceeds complexity bounds",
        ),
        ({"x-nan": [1.0, math.nan]}, "extension number must be finite"),
        ({"x-object": {"note": {"\x07bell": 1}}}, "invalid extension key"),
        ({"x-bytes": b"raw"}, "extensions must contain JSON-compatible values"),
        ({"": 1}, "invalid extension key"),
    ],
)
def test_extension_data_stays_bounded_and_json_compatible(
    extras: dict[str, Any], message: str
) -> None:
    """Extensions are bounded in count, depth and size, finite, and JSON-shaped."""
    with pytest.raises(ValueError, match=message):
        actuation._validate_extensions(extras)


def test_bounded_json_extensions_are_accepted() -> None:
    """Scalars, finite floats, lists and objects within the bounds pass."""
    actuation._validate_extensions(
        {"x-note": {"label": "ok", "scale": 0.5, "flags": [True, None, 3, "s"]}}
    )


def test_ordered_segments_and_sequence_free_time_points_are_accepted() -> None:
    """Back-to-back segments parse, and a time point without a sequence is within bounds."""
    payload = copy.deepcopy(FIXTURES[1])
    segment = payload["channels"][0]["segments"][0]
    payload["channels"][0]["segments"] = [
        {**segment, "segment_id": "audio-segment-1", "duration_ns": 5_000_000_000},
        {
            **segment,
            "segment_id": "audio-segment-2",
            "offset_ns": 5_000_000_000,
            "duration_ns": 5_000_000_000,
        },
    ]
    parse_actuation_contract(payload)
    start = cast(dict[str, Any], FIXTURES[1]["timing"]["start"])
    actuation._validate_time_point(TimePoint.model_construct(**{**start, "sequence": None}))
