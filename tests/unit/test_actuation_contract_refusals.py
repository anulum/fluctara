# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Every refusal of the v1 actuation contracts
"""Each actuation rule refuses one precise mutation of the shared wire fixtures.

The intent and the intervention IR come from the fixtures Rust and Python share; every
case changes one thing and requires the rule's own message. Time points, optional
bounds, identifiers and extension data are reached through the parsed contracts, as a
producer sends them.
"""

from __future__ import annotations

import copy
import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from fluctara.contracts import actuation
from fluctara.contracts.actuation import (
    MAX_EXTENSION_DEPTH,
    MAX_WIRE_INTEGER,
    parse_actuation_contract,
)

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


def _edited(index: int, *edits: Edit) -> dict[str, Any]:
    """Return a copy of fixture ``index`` with ``edits`` applied."""
    payload = copy.deepcopy(FIXTURES[index])
    for edit in edits:
        edit(payload)
    return payload


@pytest.mark.parametrize("index", [0, 1])
def test_only_active_sensing_names_an_emitted_energy_modality(index: int) -> None:
    """An audio channel that claims an emitted-energy route is refused in intent and IR."""
    edit = _set("channels.0.emitted_energy_modality_id", "visual_display")
    with pytest.raises(ValidationError, match="valid only for active sensing"):
        parse_actuation_contract(_edited(index, edit))


@pytest.mark.parametrize("field", ["ticks", "uncertainty_ns", "sequence"])
@pytest.mark.parametrize(("index", "path"), [(0, "requested_start"), (1, "timing.start")])
def test_scientific_time_stays_exactly_representable_in_javascript(
    index: int, path: str, field: str
) -> None:
    """A time integer above 2**53 - 1 is refused; the largest exact integer parses."""
    too_large = _set(f"{path}.{field}", MAX_WIRE_INTEGER + 1)
    with pytest.raises(ValidationError, match="exceeds the cross-runtime exact-integer maximum"):
        parse_actuation_contract(_edited(index, too_large))
    parse_actuation_contract(_edited(index, _set(f"{path}.{field}", MAX_WIRE_INTEGER)))


def test_a_wall_clock_start_without_a_sequence_is_within_bounds() -> None:
    """An intent may request a UTC wall-clock start, which carries no sequence."""
    wall_clock = {
        "schema": "fluctara.scientific-time.v1",
        "role": "utc_wall",
        "origin": "wall_clock_observed",
        "domain_id": "browser.wall-clock.ms",
        "epoch_id": "unix",
        "ticks": 1_795_000_000_000,
        "sequence": None,
        "uncertainty_ns": 1_000_000,
    }
    intent = parse_actuation_contract(_edited(0, _set("requested_start", wall_clock)))
    assert intent.model_dump(by_alias=True)["requested_start"]["sequence"] is None


@pytest.mark.parametrize(
    ("index", "path", "minimum", "maximum", "message"),
    [
        (0, "constraints.0", None, None, "at least one bound is required"),
        (0, "constraints.0", 2.0, 1.0, "minimum cannot exceed maximum"),
        (0, "constraints.0", math.nan, 1.0, "finite number"),
        (1, "channels.0.limits.0", None, None, "at least one bound is required"),
        (1, "channels.0.limits.0", 0.05, 0.01, "minimum cannot exceed maximum"),
        (1, "channels.0.limits.0", 0.0, math.inf, "finite number"),
    ],
)
def test_constraints_and_limits_need_one_ordered_bound(
    index: int, path: str, minimum: float | None, maximum: float | None, message: str
) -> None:
    """An intent constraint or IR safety limit needs at least one bound, in order."""
    edits = (_set(f"{path}.minimum", minimum), _set(f"{path}.maximum", maximum))
    with pytest.raises(ValidationError, match=message):
        parse_actuation_contract(_edited(index, *edits))


def _repeat_segment_id(contract: dict[str, Any]) -> None:
    """Split the audio segment in two halves that keep one segment id."""
    segment = contract["channels"][0]["segments"][0]
    half = segment["duration_ns"] // 2
    contract["channels"][0]["segments"] = [
        {**segment, "duration_ns": half},
        {**segment, "offset_ns": half, "duration_ns": half},
    ]


def test_identifiers_must_be_unique() -> None:
    """Two segments sharing one id are refused with the field they repeat in."""
    with pytest.raises(ValidationError, match="duplicate identifier in segment_id"):
        parse_actuation_contract(_edited(1, _repeat_segment_id))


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
@pytest.mark.parametrize("index", [0, 1])
def test_extension_data_stays_bounded_and_json_compatible(
    index: int, extras: dict[str, Any], message: str
) -> None:
    """A contract at the trust boundary refuses unbounded, oddly keyed or non-JSON extras."""
    with pytest.raises(ValidationError, match=message):
        parse_actuation_contract({**copy.deepcopy(FIXTURES[index]), **extras})


@pytest.mark.parametrize("index", [0, 1])
def test_bounded_json_extensions_are_kept(index: int) -> None:
    """Scalars, finite floats, lists and objects within the bounds parse and survive."""
    note = {"label": "ok", "scale": 0.5, "flags": [True, None, 3, "s"]}
    contract = parse_actuation_contract({**copy.deepcopy(FIXTURES[index]), "x-note": note})
    assert contract.model_dump(by_alias=True)["x-note"] == note


def test_back_to_back_segments_are_accepted() -> None:
    """Two segments that meet exactly at their boundary parse."""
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
