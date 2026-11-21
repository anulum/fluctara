# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Every refusal of the v1 capability contracts
"""Each capability contract rule refuses one precise mutation of a valid record.

The valid records are the committed examples; every case changes exactly one thing and
names the rule's own message, so a rule that stops refusing, or refuses for another
reason, fails here.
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

from fluctara.contracts.capability import (
    CapabilityDescriptor,
    CapabilityNegotiationRequest,
    CapabilityNegotiationResult,
    CapabilityRequirement,
    ClockDescriptor,
    DiscoveryEvent,
    RateRange,
    parse_capability_contract,
)

EXAMPLES: dict[str, Any] = json.loads(
    Path("tests/fixtures/capability_descriptor_v1_examples.json").read_text(encoding="utf-8")
)

Edit = Callable[[dict[str, Any]], None]


def _sensor(edit: Callable[[dict[str, Any]], None]) -> Edit:
    """Apply ``edit`` to the known descriptor's sensor channel."""

    def apply(descriptor: dict[str, Any]) -> None:
        edit(descriptor["channels"][0])

    return apply


def _set(path: str, value: object) -> Edit:
    """Set a dotted path of the known descriptor (list indexes as numbers)."""

    def apply(descriptor: dict[str, Any]) -> None:
        *parents, leaf = path.split(".")
        node: Any = descriptor
        for part in parents:
            node = node[int(part)] if part.isdigit() else node[part]
        node[int(leaf) if leaf.isdigit() else leaf] = value

    return apply


DESCRIPTOR_REFUSALS: list[tuple[str, Edit, str]] = [
    (
        "ascending rates",
        _set("channels.0.rate.supported_hz", [256.0, 128.0]),
        "unique and ascending",
    ),
    ("inverted interval", _set("channels.0.rate.minimum_hz", 300.0), "maximum_hz must be greater"),
    (
        "preferred outside",
        _set("channels.0.rate.preferred_hz", 512.0),
        "preferred_hz must lie inside",
    ),
    (
        "discrete outside",
        _set("channels.0.rate.supported_hz", [64.0, 128.0]),
        "supported_hz values must lie inside",
    ),
    (
        "unavailable clock",
        _set("channels.0.clock.authority", "unavailable"),
        "unknown unbounded alignment",
    ),
    (
        "available telemetry without authority",
        _set("channels.0.telemetry.0.authority", "unavailable"),
        "available telemetry cannot have unavailable authority",
    ),
    (
        "unavailable telemetry with authority",
        _set("channels.0.telemetry.0.available", False),
        "unavailable telemetry requires unavailable authority",
    ),
    (
        "current calibration without source",
        _set("channels.0.calibration.source_ref", None),
        "current calibration requires",
    ),
    (
        "expiry before observation",
        _set("channels.0.calibration.expires_at_ns", 1_600_000_000_000_000_000),
        "calibration expiry cannot precede observation",
    ),
    (
        "infinite limit",
        _set("channels.0.limits.0.maximum", math.inf),
        "physical limit bounds must be finite",
    ),
    (
        "limit without bounds",
        _sensor(lambda channel: channel["limits"][0].update(minimum=None, maximum=None)),
        "physical limit requires a minimum or maximum",
    ),
    (
        "inverted limit",
        _set("channels.0.limits.0.minimum", 900.0),
        "physical limit maximum cannot be below minimum",
    ),
    (
        "qualified limit without source",
        _sensor(
            lambda channel: channel["limits"][0].update(
                certainty="qualified_device_profile", source_ref=None
            )
        ),
        "qualified device limits require a source reference",
    ),
    (
        "sensor not read-only",
        _set("channels.0.qualification_state", "unqualified_output"),
        "sensor channels require",
    ),
    (
        "actuator read-only",
        _set("channels.1.qualification_state", "passive_read_only"),
        "actuator channels cannot",
    ),
    (
        "unknown permission",
        _set("channels.0.permission_ids", ["camera.read"]),
        "references an unknown permission",
    ),
    (
        "unknown transport",
        _set("channels.0.transport_ids", ["usb.secondary"]),
        "references an unknown transport",
    ),
    (
        "unknown degraded mode",
        _set("channels.0.degraded_mode_ids", ["low.power"]),
        "references an unknown degraded mode",
    ),
    (
        "degraded mode over an unknown channel",
        _set(
            "degraded_modes",
            [{"mode_id": "low.power", "reason": "battery", "disabled_channel_ids": ["gone"]}],
        ),
        "degraded mode low.power references an unknown channel",
    ),
    (
        "descriptor id",
        _set("descriptor_id", "device_beta"),
        "descriptor_id must equal identity.runtime_device_id",
    ),
    (
        "present without channels",
        _set("channels", []),
        "present or degraded descriptors require observed channels",
    ),
    (
        "unavailable authority with channels",
        lambda descriptor: descriptor.update(state="firmware_drift", authority="unavailable"),
        "unavailable authority requires unavailable state and no channels",
    ),
    (
        "permission lost while granted",
        _set("state", "permission_lost"),
        "permission_lost state requires a denied permission",
    ),
]


@pytest.mark.parametrize(
    ("case", "edit", "message"),
    DESCRIPTOR_REFUSALS,
    ids=[case for case, _, _ in DESCRIPTOR_REFUSALS],
)
def test_each_descriptor_rule_refuses_its_mutation(case: str, edit: Edit, message: str) -> None:
    """The known descriptor is valid; each single mutation is refused by its own rule."""
    del case
    CapabilityDescriptor.model_validate(EXAMPLES["known"])
    payload = copy.deepcopy(EXAMPLES["known"])
    edit(payload)
    with pytest.raises(ValidationError, match=message):
        CapabilityDescriptor.model_validate(payload)


def _event(**fields: object) -> dict[str, Any]:
    """Return a discovery event for the known device with ``fields`` applied."""
    event: dict[str, Any] = {
        "schema": "fluctara.capability-event.v1",
        "event_id": "event.one",
        "device_id": "device_alpha",
        "revision": 1,
        "observed_at_ns": 1_700_000_000_000_000_000,
        "event_type": "reconnected",
        "descriptor": copy.deepcopy(EXAMPLES["known"]),
    }
    event.update(fields)
    return event


EVENT_REFUSALS: list[tuple[dict[str, Any], str]] = [
    (_event(descriptor=None), "reconnected requires a descriptor"),
    (_event(device_id="device_beta"), "event and descriptor device ids must match"),
    (_event(revision=2), "event and descriptor revisions must match"),
    (
        _event(event_type="disconnected", reason="unplugged"),
        "disconnected cannot carry a descriptor",
    ),
    (
        _event(event_type="permission_lost", descriptor=None),
        "permission_lost requires permission_id",
    ),
    (
        _event(event_type="firmware_drift", descriptor=None),
        "firmware_drift requires firmware_version",
    ),
    (_event(event_type="disconnected", descriptor=None), "disconnected requires a reason"),
]


@pytest.mark.parametrize(("payload", "message"), EVENT_REFUSALS)
def test_each_event_rule_refuses_its_mutation(payload: dict[str, Any], message: str) -> None:
    """A valid reconnection parses; each transition without its payload is refused."""
    assert isinstance(parse_capability_contract(_event()), DiscoveryEvent)
    with pytest.raises(ValidationError, match=message):
        DiscoveryEvent.model_validate(payload)


def test_requirement_intervals_and_negotiation_results_must_be_coherent() -> None:
    """An inverted requirement interval, and a result that contradicts itself, are refused."""
    request = copy.deepcopy(EXAMPLES["requests"]["complete"])
    assert isinstance(parse_capability_contract(json.dumps(request)), CapabilityNegotiationRequest)
    requirement = cast(dict[str, Any], request["requirements"][0])
    with pytest.raises(ValidationError, match="maximum_rate_hz must be greater"):
        CapabilityRequirement.model_validate({**requirement, "minimum_rate_hz": 300.0})

    result: dict[str, Any] = {
        "schema": "fluctara.capability-negotiation-result.v1",
        "negotiation_id": "negotiation.one",
        "request_id": "request.complete",
        "device_id": "device_alpha",
        "descriptor_id": "device_alpha",
        "descriptor_revision": 1,
        "descriptor_sha256": "0" * 64,
        "negotiated_at_ns": 1_700_000_000_000_000_000,
        "complete": True,
        "selections": [
            {
                "requirement_id": "eeg.required",
                "channel_id": "eeg.raw",
                "format_id": "f32.le",
                "rate_hz": 256.0,
                "transport_id": "ble.primary",
                "unqualified": False,
            }
        ],
    }
    assert isinstance(parse_capability_contract(result), CapabilityNegotiationResult)
    rejection = {"requirement_id": "eeg.required", "reason_code": "rate", "detail": "too fast"}
    with pytest.raises(ValidationError, match="cannot be selected and rejected"):
        CapabilityNegotiationResult.model_validate({**result, "rejections": [rejection]})
    with pytest.raises(ValidationError, match="complete must be true exactly when"):
        CapabilityNegotiationResult.model_validate({**result, "complete": False})


def test_a_contract_must_be_a_json_object() -> None:
    """A JSON array is refused before any schema is selected."""
    with pytest.raises(ValueError, match="capability contract must be a JSON object"):
        parse_capability_contract("[1]")


_CLOCK: dict[str, Any] = EXAMPLES["known"]["channels"][0]["clock"]
_REQUIREMENT: dict[str, Any] = EXAMPLES["requests"]["partial"]["requirements"][0]


@pytest.mark.parametrize(
    ("model", "payload"),
    [
        (RateRange, {"minimum_hz": 1.0, "maximum_hz": math.inf}),
        (RateRange, {"minimum_hz": math.nan, "maximum_hz": 2.0}),
        (RateRange, {"minimum_hz": 1.0, "maximum_hz": 2.0, "supported_hz": [1.0, math.inf]}),
        (RateRange, {"minimum_hz": 1.0, "maximum_hz": 2.0, "supported_hz": [math.nan]}),
        (ClockDescriptor, {**_CLOCK, "drift_ppm": math.nan}),
        (ClockDescriptor, {**_CLOCK, "drift_ppm": math.inf}),
        (CapabilityRequirement, {**_REQUIREMENT, "minimum_rate_hz": math.nan}),
        (CapabilityRequirement, {**_REQUIREMENT, "maximum_rate_hz": math.inf}),
    ],
)
def test_range_bounds_refuse_non_finite_rates_and_drift(
    model: type[RateRange | ClockDescriptor | CapabilityRequirement], payload: dict[str, Any]
) -> None:
    """An infinite or NaN rate or drift is refused by its range bound before any finite check."""
    with pytest.raises(ValidationError, match="less than or equal"):
        model.model_validate(payload)


def test_coherent_degraded_modes_and_unknown_devices_are_accepted() -> None:
    """A degraded mode over known channels, and an unknown device kept unqualified, both parse."""
    degraded = copy.deepcopy(EXAMPLES["known"])
    degraded["state"] = "degraded"
    degraded["degraded_modes"] = [
        {"mode_id": "low.power", "reason": "battery", "disabled_channel_ids": ["haptic.amplitude"]}
    ]
    degraded["channels"][0]["degraded_mode_ids"] = ["low.power"]
    assert CapabilityDescriptor.model_validate(degraded).degraded_modes[0].mode_id == "low.power"
    unknown = CapabilityDescriptor.model_validate(EXAMPLES["unknown"])
    assert unknown.identity.unknown_device is True
