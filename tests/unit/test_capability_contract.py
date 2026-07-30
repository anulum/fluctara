# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Capability Contract Tests
"""Validation and canonical round-trip tests for capability contracts."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from fluctara.contracts.capability import (
    CAPABILITY_DESCRIPTOR_SCHEMA_V1,
    CapabilityDescriptor,
    CapabilityNegotiationRequest,
    canonical_capability_json,
    parse_capability_contract,
)

FIXTURE = Path("tests/fixtures/capability_descriptor_v1_examples.json")
SCHEMA = Path("schemas/fluctara.capability.v1.schema.json")


@pytest.fixture(scope="module")
def examples() -> dict[str, object]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def test_descriptor_round_trips_canonical_json(examples: dict[str, object]) -> None:
    descriptor = CapabilityDescriptor.model_validate(examples["known"])
    reparsed = parse_capability_contract(canonical_capability_json(descriptor))
    assert reparsed == descriptor
    assert descriptor.schema_id == CAPABILITY_DESCRIPTOR_SCHEMA_V1
    assert descriptor.observed_at_ns > 9_007_199_254_740_991


def test_unknown_device_actuator_must_remain_unqualified(
    examples: dict[str, object],
) -> None:
    payload = dict(examples["unknown"])  # type: ignore[arg-type]
    channels = [dict(item) for item in payload["channels"]]  # type: ignore[union-attr]
    channels[0]["qualification_state"] = "qualified_output"
    payload["channels"] = channels
    with pytest.raises(ValidationError, match="unknown-device actuators"):
        CapabilityDescriptor.model_validate(payload)


def test_marketing_model_name_does_not_change_observed_capabilities(
    examples: dict[str, object],
) -> None:
    payload = dict(examples["known"])  # type: ignore[arg-type]
    identity = dict(payload["identity"])  # type: ignore[arg-type]
    identity["model_name"] = "Completely Different Marketing Name"
    payload["identity"] = identity
    descriptor = CapabilityDescriptor.model_validate(payload)
    original = CapabilityDescriptor.model_validate(examples["known"])
    assert descriptor.channels == original.channels
    assert descriptor.authority == original.authority


def test_unknown_schema_fails_closed() -> None:
    with pytest.raises(ValueError, match="unsupported capability schema"):
        parse_capability_contract({"schema": "fluctara.capability-descriptor.v2"})


def test_json_schema_declares_all_wire_contracts() -> None:
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    constants = {
        definition["properties"]["schema"]["const"]
        for definition in schema["$defs"].values()
        if "properties" in definition and "schema" in definition["properties"]
    }
    assert constants == {
        "fluctara.capability-descriptor.v1",
        "fluctara.capability-event.v1",
        "fluctara.capability-negotiation-request.v1",
        "fluctara.capability-negotiation-result.v1",
    }


def test_request_rejects_duplicate_requirement_ids(
    examples: dict[str, object],
) -> None:
    payload = dict(examples["requests"]["partial"])  # type: ignore[index]
    requirements = [dict(item) for item in payload["requirements"]]  # type: ignore[union-attr]
    requirements[1]["requirement_id"] = requirements[0]["requirement_id"]
    payload["requirements"] = requirements
    with pytest.raises(ValidationError, match="requirement_id values must be unique"):
        CapabilityNegotiationRequest.model_validate(payload)
