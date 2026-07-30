# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Replay Conformance Contract Tests
"""Shared fixture, schema, digest and replay-only boundary tests."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from types import MappingProxyType
from typing import Any, cast

import pytest
from pydantic import ValidationError

from fluctara.contracts.conformance import (
    CONFORMANCE_SUITE_SCHEMA_V1,
    AdapterConformanceReceipt,
    AdapterConformanceSuite,
    ConformanceFinding,
    canonical_conformance_json,
    conformance_suite_digest,
    parse_conformance_contract,
)
from fluctara.devices.conformance import run_conformance_suite

ROOT = Path(__file__).parents[2]
FIXTURE = ROOT / "tests/fixtures/conformance_suite_v1.json"
SCHEMA = ROOT / "schemas/fluctara.conformance.v1.schema.json"
SHARED_DIGEST = "sha256:a007a9007ad8defae4543e4df83e285f6f478a7edc769a471d20b4d80afcdaa7"


def _suite() -> AdapterConformanceSuite:
    contract = parse_conformance_contract(FIXTURE.read_text(encoding="utf-8"))
    assert isinstance(contract, AdapterConformanceSuite)
    return contract


def test_shared_suite_round_trips_with_rust_digest() -> None:
    suite = _suite()
    assert suite.schema_id == CONFORMANCE_SUITE_SCHEMA_V1
    assert conformance_suite_digest(suite) == SHARED_DIGEST
    reparsed = parse_conformance_contract(canonical_conformance_json(suite))
    assert reparsed == suite


def test_receipt_round_trips_and_detects_mutation() -> None:
    receipt = run_conformance_suite(_suite())
    reparsed = parse_conformance_contract(canonical_conformance_json(receipt))
    assert reparsed == receipt
    assert isinstance(reparsed, AdapterConformanceReceipt)

    changed = receipt.model_dump(mode="json", by_alias=True)
    changed["suite_id"] = "mutated-suite"
    with pytest.raises(ValidationError, match="digest is invalid"):
        AdapterConformanceReceipt.model_validate(changed)


def test_replay_authority_cannot_be_promoted() -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    payload["authority"] = "hardware_qualified"
    with pytest.raises(ValidationError, match="replay"):
        AdapterConformanceSuite.model_validate(payload)

    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    payload["capability"]["authority"] = "measured"
    with pytest.raises(ValidationError, match="authority must be replay"):
        AdapterConformanceSuite.model_validate(payload)


def test_suite_requires_every_signal_pathology_once() -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    payload["expectations"].pop()
    with pytest.raises(ValidationError, match="each required pathology"):
        AdapterConformanceSuite.model_validate(payload)


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (
            lambda payload: (
                payload.update(frames=[]),
                payload.update(delivery_receipts=[]),
            ),
            "requires frames or delivery receipts",
        ),
        (
            lambda payload: (
                payload["frames"][0]["source"].update(simulated=False),
                payload["frames"][0]["time"].update(
                    role="host_receive",
                    origin="host_observed",
                    domain_id="host.monotonic",
                ),
            ),
            "explicitly simulated replay",
        ),
        (
            lambda payload: payload["lifecycle_events"][0].update(device_id="other.device"),
            "must match the capability descriptor",
        ),
        (
            lambda payload: payload["expectations"][1].update(
                scenario_id=payload["expectations"][0]["scenario_id"]
            ),
            "scenario IDs must be unique",
        ),
        (
            lambda payload: payload.update(frames=[]),
            "receipt-only suites cannot declare signal pathologies",
        ),
    ],
)
def test_suite_rejects_incoherent_replay_evidence(
    mutate: Any,
    message: str,
) -> None:
    payload = json.loads(FIXTURE.read_text(encoding="utf-8"))
    mutate(payload)
    with pytest.raises(ValidationError, match=message):
        AdapterConformanceSuite.model_validate(payload)


def test_finding_and_receipt_pass_bits_are_derived() -> None:
    receipt = run_conformance_suite(_suite())
    finding = receipt.findings[0].model_dump(mode="json")
    finding["passed"] = not finding["passed"]
    with pytest.raises(ValidationError, match="passed flag disagrees"):
        ConformanceFinding.model_validate(finding)

    payload = receipt.model_dump(mode="json", by_alias=True)
    payload["passed"] = not payload["passed"]
    with pytest.raises(ValidationError, match="passed flag disagrees"):
        AdapterConformanceReceipt.model_validate(payload)


def test_parser_rejects_non_object_json() -> None:
    with pytest.raises(ValueError, match="must be a JSON object"):
        parse_conformance_contract("[]")
    suite = _suite()
    mapping = MappingProxyType(suite.model_dump(mode="json", by_alias=True))
    assert parse_conformance_contract(mapping) == suite


def test_unknown_schema_fails_closed() -> None:
    with pytest.raises(ValueError, match="unsupported conformance schema"):
        parse_conformance_contract({"schema": "fluctara.adapter-conformance-suite.v2"})


def test_draft_2020_12_schema_validates_shared_suite_and_receipt() -> None:
    jsonschema = importlib.import_module("jsonschema")
    referencing = importlib.import_module("referencing")
    validator_type = cast(Any, jsonschema.Draft202012Validator)
    registry_type = cast(Any, referencing.Registry)
    resource_type = cast(Any, referencing.Resource)
    schemas = [
        json.loads(path.read_text(encoding="utf-8"))
        for path in (
            SCHEMA,
            ROOT / "schemas/fluctara.frame.v1.schema.json",
            ROOT / "schemas/fluctara.capability.v1.schema.json",
            ROOT / "schemas/fluctara.delivery.v1.schema.json",
        )
    ]
    registry = registry_type().with_resources(
        (schema["$id"], resource_type.from_contents(schema)) for schema in schemas
    )
    validator_type.check_schema(schemas[0])
    validator = validator_type(schemas[0], registry=registry)
    validator.validate(json.loads(FIXTURE.read_text(encoding="utf-8")))
    validator.validate(run_conformance_suite(_suite()).model_dump(mode="json", by_alias=True))
