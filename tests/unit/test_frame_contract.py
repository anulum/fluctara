# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Measurement Frame Contract Tests
"""Cross-runtime fixtures, bounds, extension preservation, and legacy migration."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pytest
from pydantic import ValidationError

from fluctara.contracts.frames import (
    FRAME_SCHEMA_V1,
    MAX_EXTENSION_DEPTH,
    AuthorizationReference,
    EventFrame,
    FeatureFrame,
    PrivacyClass,
    SignalFrame,
    TimeOrigin,
    TimePoint,
    TimeRole,
    adapt_legacy_sensor_reading,
    parse_frame,
)

ROOT = Path(__file__).parents[2]
FIXTURE_PATH = ROOT / "tests/fixtures/frame_contract_v1_examples.json"
SCHEMA_PATH = ROOT / "schemas/fluctara.frame.v1.schema.json"


@dataclass
class LegacyReading:
    """Test double matching the structural legacy sensor protocol."""

    device: str
    metric: str
    value: float
    timestamp: float = 0.0
    confidence: float | None = None


def _fixtures() -> list[dict[str, Any]]:
    """Load representative shared wire fixtures."""
    value = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    assert isinstance(value, list)
    return value


def _host_time() -> TimePoint:
    """Build an explicit host-receive point for adapter tests."""
    return TimePoint(
        schema="fluctara.scientific-time.v1",
        role=TimeRole.HOST_RECEIVE,
        origin=TimeOrigin.HOST_OBSERVED,
        domain_id="host-monotonic",
        epoch_id="host-boot-1",
        ticks=123,
        sequence=1,
        uncertainty_ns=1_000_000,
    )


def _authorization() -> list[AuthorizationReference]:
    """Build one purpose-bound authorization reference."""
    return [
        AuthorizationReference(
            authority_id="consent-1",
            purpose_id="self-regulation",
            basis="consent",
            policy_version="2026-07",
        )
    ]


def test_representative_shared_fixtures_parse_and_round_trip() -> None:
    """EEG, ECG, watch, environment, HRV, and subjective fixtures round trip."""
    frames = [parse_frame(item) for item in _fixtures()]
    assert [type(frame) for frame in frames] == [
        SignalFrame,
        SignalFrame,
        SignalFrame,
        SignalFrame,
        FeatureFrame,
        EventFrame,
    ]
    assert [frame.schema_id for frame in frames] == [FRAME_SCHEMA_V1] * 6
    for frame in frames:
        wire = frame.model_dump_json(by_alias=True)
        assert parse_frame(wire).model_dump(by_alias=True) == frame.model_dump(by_alias=True)


def test_unknown_extension_survives_python_and_rust_fixture_shape() -> None:
    """A future top-level field is preserved rather than silently discarded."""
    frame = parse_frame(_fixtures()[0])
    assert isinstance(frame, SignalFrame)
    assert frame.__pydantic_extra__ == {"vendor_gain": 24}
    wire = frame.model_dump(by_alias=True)
    assert wire["vendor_gain"] == 24


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (lambda value: value["samples"].update(values=[1.0]), "payload shape"),
        (lambda value: value["sampling_rate"].update(denominator=0), "greater than 0"),
        (
            lambda value: (
                value["channels"].append(value["channels"][0]),
                value["samples"]["values"].extend([3.0, 3.5]),
            ),
            "indices",
        ),
        (lambda value: value.update(schema="fluctara.frame.v2"), "literal_error"),
    ],
)
def test_wire_shape_and_version_bounds_fail_closed(mutate: Any, message: str) -> None:
    """Malformed signal shape, rate, indices, and schema never enter the system."""
    value = _fixtures()[0]
    mutate(value)
    with pytest.raises(ValidationError, match=message):
        parse_frame(value)


def test_nonfinite_and_extension_depth_fail_closed() -> None:
    """NaN and recursively excessive future data are rejected."""
    value = _fixtures()[0]
    value["samples"]["values"][0] = float("nan")
    with pytest.raises(ValidationError, match="finite"):
        parse_frame(value)

    value = _fixtures()[0]
    nested: object = 0
    for _ in range(MAX_EXTENSION_DEPTH + 1):
        nested = {"nested": nested}
    value["future"] = nested
    with pytest.raises(ValidationError, match="complexity"):
        parse_frame(value)


def test_synthetic_time_cannot_be_device_measured() -> None:
    """Synthetic timestamps cannot be relabelled as a device observation."""
    value = _fixtures()[0]
    value["source"]["simulated"] = True
    value["time"]["origin"] = "synthetic"
    with pytest.raises(ValidationError, match="incompatible"):
        parse_frame(value)


def test_feature_window_must_be_ordered_in_one_clock_epoch() -> None:
    """Feature windows cannot silently cross a reset or run backwards."""
    value = _fixtures()[4]
    value["window_end"]["epoch_id"] = "session-2"
    with pytest.raises(ValidationError, match="one clock epoch"):
        parse_frame(value)


def test_legacy_adapter_preserves_ambiguous_timestamp_as_metadata() -> None:
    """Legacy unix-or-monotonic floats stay unverified host-receive metadata."""
    reading = LegacyReading(
        device="watch-legacy",
        metric="heart_rate",
        value=62.0,
        timestamp=1234.5,
        confidence=0.8,
    )
    frame = adapt_legacy_sensor_reading(
        reading,
        frame_id="legacy-frame-1",
        stream_id="legacy-stream-1",
        unit_ucum="/min",
        host_receive_time=_host_time(),
        authorization_refs=_authorization(),
    )
    assert frame.time.role is TimeRole.HOST_RECEIVE
    assert frame.__pydantic_extra__ == {
        "legacy_timestamp_value": 1234.5,
        "legacy_timestamp_clock": "unknown",
        "legacy_confidence": 0.8,
    }
    assert frame.quality[0].code == "legacy_clock_unverified"
    assert frame.channels[0].unit_ucum == "/min"


def test_legacy_adapter_accepts_only_explicit_verified_source_time() -> None:
    """A caller may opt into device time only by supplying a valid source point."""
    source_time = TimePoint(
        schema="fluctara.scientific-time.v1",
        role=TimeRole.SOURCE_DEVICE,
        origin=TimeOrigin.DEVICE_MEASURED,
        domain_id="watch-clock",
        epoch_id="watch-boot-1",
        ticks=50,
        sequence=2,
        uncertainty_ns=500_000,
    )
    frame = adapt_legacy_sensor_reading(
        LegacyReading(device="watch", metric="heart_rate", value=60.0),
        frame_id="legacy-frame-2",
        stream_id="legacy-stream-1",
        unit_ucum="/min",
        host_receive_time=_host_time(),
        authorization_refs=_authorization(),
        verified_source_time=source_time,
    )
    assert frame.time.role is TimeRole.SOURCE_DEVICE
    assert frame.quality == []


def test_static_json_schema_names_all_frames_and_contract_version() -> None:
    """The checked-in discovery schema exposes the exact v1 frame union."""
    schema = json.loads(SCHEMA_PATH.read_text(encoding="utf-8"))
    assert schema["$id"] == "https://schemas.fluctara.com/fluctara.frame.v1.schema.json"
    assert schema["x-fluctara-schema"] == FRAME_SCHEMA_V1
    assert {item["properties"]["frame_type"]["const"] for item in schema["oneOf"]} == {
        "signal",
        "event",
        "feature",
    }
    assert schema["x-maximums"]["values"] == 1_048_576
    assert schema["x-boundary"] == "schema support does not imply measure validation"


def test_privacy_class_is_classification_not_validation() -> None:
    """Health classification remains visible without asserting clinical validity."""
    frame = parse_frame(_fixtures()[2])
    assert frame.privacy_class is PrivacyClass.HEALTH
    assert frame.quality[0].code == "motion_possible"
