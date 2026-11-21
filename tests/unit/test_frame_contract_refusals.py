# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Every refusal of the v1 frame contract
"""Each frame rule refuses one precise mutation of the shared wire fixtures.

Sample payloads, typed values, source/time agreement, missing spans, event field
counts and extension data each refuse their own fault and accept what they bound.
"""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from fluctara.contracts import frames
from fluctara.contracts.frames import ChannelDescriptor, SamplePayload, TypedValue, parse_frame

FIXTURES: list[dict[str, Any]] = json.loads(
    Path("tests/fixtures/frame_contract_v1_examples.json").read_text(encoding="utf-8")
)
SIGNAL = FIXTURES[0]
EVENT = next(frame for frame in FIXTURES if frame["frame_type"] == "event")


@pytest.mark.parametrize(
    ("encoding", "values", "message"),
    [
        ("float32", [1.0, True], "boolean is not a numeric sample"),
        ("int16", [False, 2], "boolean is not a numeric sample"),
        ("int16", [1, 2.5], "integer encoding requires integer values"),
        ("int16", [2**15], "int16 sample out of range"),
        ("int32", [-(2**31) - 1], "int32 sample out of range"),
    ],
)
def test_sample_payloads_refuse_values_their_encoding_cannot_hold(
    encoding: str, values: list[Any], message: str
) -> None:
    """Booleans, fractions in integer encodings and out-of-range integers are refused."""
    with pytest.raises(ValidationError, match=message):
        SamplePayload.model_validate({"encoding": encoding, "values": values})


def test_typed_values_match_their_kind() -> None:
    """Booleans and numeric vectors are accepted as tagged; a mismatch is refused."""
    assert TypedValue.model_validate({"kind": "boolean", "value": True}).value is True
    assert TypedValue.model_validate({"kind": "number_vector", "value": [1.0, 2]}).value == [1.0, 2]
    for kind, value in (
        ("boolean", 1),
        ("number_vector", [1.0, math.inf]),
        ("number_vector", "1.0"),
        ("number_vector", [True, 2.0]),
    ):
        with pytest.raises(ValidationError, match="typed value does not match kind or bounds"):
            TypedValue.model_validate({"kind": kind, "value": value})


def test_channels_need_unique_axes() -> None:
    """Two axes with one index are refused."""
    channel = copy.deepcopy(SIGNAL["channels"][0])
    channel["axes"] = [{"index": 0, "axis_id": "x"}, {"index": 0, "axis_id": "y"}]
    with pytest.raises(ValidationError, match="axis indices must be unique"):
        ChannelDescriptor.model_validate(channel)


@pytest.mark.parametrize(
    ("frame", "edit", "message"),
    [
        (
            SIGNAL,
            lambda frame: frame["source"].update(simulated=True),
            "source simulated flag and time role disagree",
        ),
        (
            SIGNAL,
            lambda frame: frame.update(missing=[{"offset": 1, "length": 5, "reason": "dropout"}]),
            "missing span exceeds sample count",
        ),
        (
            EVENT,
            lambda frame: frame.update(
                fields={
                    f"field_{index}": {"kind": "integer", "value": index}
                    for index in range(frames.MAX_EVENT_FIELDS + 1)
                }
            ),
            "too many event fields",
        ),
    ],
)
def test_each_frame_rule_refuses_its_mutation(
    frame: dict[str, Any], edit: Any, message: str
) -> None:
    """The fixture parses; each single mutation is refused by its own rule."""
    parse_frame(frame)
    payload = copy.deepcopy(frame)
    edit(payload)
    with pytest.raises(ValidationError, match=message):
        parse_frame(payload)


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
            {f"x-{index}": 1 for index in range(frames.MAX_EXTENSIONS + 1)},
            "too many extension fields",
        ),
        ({"x\u0007": 1}, "invalid extension key"),
        ({"x-map": {1: "one"}}, "extension object keys must be strings"),
        (
            {"x-deep": _nested(frames.MAX_EXTENSION_DEPTH)},
            "extension data exceeds complexity bounds",
        ),
        ({"x-bytes": [b"raw"]}, "extension values must be JSON-compatible"),
        ({"x-nan": [1.0, math.nan]}, "extension numbers must be finite"),
    ],
)
def test_extension_data_stays_bounded_and_json_compatible(
    extras: dict[str, Any], message: str
) -> None:
    """At the trust boundary a frame refuses unbounded, oddly keyed or non-JSON extras."""
    with pytest.raises(ValidationError, match=message):
        parse_frame({**copy.deepcopy(SIGNAL), **extras})


def test_bounded_extensions_are_kept_on_the_frame() -> None:
    """A frame's unknown fields within the bounds parse and survive."""
    payload = copy.deepcopy(SIGNAL)
    payload["x-vendor"] = {"gain": [24, 0.5, None, "high", True]}
    frame = parse_frame(payload)
    assert frame.model_dump(by_alias=True)["x-vendor"] == {"gain": [24, 0.5, None, "high", True]}


def test_a_wire_boolean_sample_is_refused_as_the_rust_contract_refuses_it() -> None:
    """A JSON ``true`` among the samples used to become the sample 1; both runtimes refuse it."""
    wire = json.dumps(
        {**SIGNAL, "samples": {"encoding": "float32", "values": [1.0, 2.0, 1.5, True]}}
    )
    assert '"values": [1.0, 2.0, 1.5, true]' in wire
    with pytest.raises(ValidationError, match="boolean is not a numeric sample"):
        parse_frame(wire)
