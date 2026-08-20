# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Smartwatch Edge Sync Contract Tests
"""Shared fixture, digest and replay-only boundary tests."""

from __future__ import annotations

import importlib
import json
from pathlib import Path
from types import MappingProxyType
from typing import Any, cast

import pytest
from pydantic import ValidationError

from fluctara.contracts.edge_sync import (
    EDGE_SYNC_SUITE_SCHEMA_V1,
    MAX_WIRE_INTEGER,
    ClockAuthority,
    ClockMapping,
    EdgeSyncFinding,
    EdgeSyncReceipt,
    EdgeSyncSuite,
    canonical_edge_sync_json,
    edge_sync_suite_digest,
    parse_edge_sync_contract,
)
from fluctara.devices.edge_sync import run_edge_sync_suite

ROOT = Path(__file__).parents[2]
FIXTURE = ROOT / "tests/fixtures/edge_sync_suite_v1.json"
SCHEMA = ROOT / "schemas/fluctara.edge-sync.v1.schema.json"
SHARED_DIGEST = "sha256:96ce2ccb7f5ebd853c3aee63d0573bb23662e046a39b2d8695ff86a3f9944b63"


def _payload() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))


def _suite() -> EdgeSyncSuite:
    contract = parse_edge_sync_contract(FIXTURE.read_text(encoding="utf-8"))
    assert isinstance(contract, EdgeSyncSuite)
    return contract


def test_shared_suite_round_trips_with_rust_digest() -> None:
    suite = _suite()
    assert suite.schema_id == EDGE_SYNC_SUITE_SCHEMA_V1
    assert edge_sync_suite_digest(suite) == SHARED_DIGEST
    assert parse_edge_sync_contract(canonical_edge_sync_json(suite)) == suite


def test_receipt_round_trips_and_detects_mutation() -> None:
    receipt = run_edge_sync_suite(_suite())
    reparsed = parse_edge_sync_contract(canonical_edge_sync_json(receipt))
    assert reparsed == receipt
    assert isinstance(reparsed, EdgeSyncReceipt)

    changed = receipt.model_dump(mode="json", by_alias=True)
    changed["suite_id"] = "mutated-suite"
    with pytest.raises(ValidationError, match="digest is invalid"):
        EdgeSyncReceipt.model_validate(changed)


def test_replay_boundary_cannot_be_promoted() -> None:
    payload = _payload()
    payload["authority"] = "hardware_qualified"
    with pytest.raises(ValidationError, match="replay"):
        EdgeSyncSuite.model_validate(payload)

    payload = _payload()
    payload["qualification_boundary"] = "hardware_qualified"
    with pytest.raises(ValidationError, match="documented_architecture_and_replay_only"):
        EdgeSyncSuite.model_validate(payload)


def test_unknown_clock_mapping_remains_explicitly_unbounded() -> None:
    mapping = ClockMapping(
        source_domain="device_ticks",
        source_epoch="boot.1",
        target_domain="host_utc",
        offset_ns=None,
        drift_ppb=None,
        uncertainty_ns=MAX_WIRE_INTEGER,
        authority=ClockAuthority.UNKNOWN,
    )

    assert mapping.authority is ClockAuthority.UNKNOWN
    assert mapping.offset_ns is None
    assert mapping.drift_ppb is None


@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (
            lambda payload: payload["platforms"].pop(),
            "at least 7 items",
        ),
        (
            lambda payload: payload["platforms"][0]["modes"].pop(),
            "at least 4 items",
        ),
        (
            lambda payload: payload["platforms"][0]["modes"][1].update(
                mode=payload["platforms"][0]["modes"][0]["mode"]
            ),
            "every integration mode once",
        ),
        (
            lambda payload: payload["platforms"][0].update(
                official_sources=[
                    payload["platforms"][0]["official_sources"][0],
                    payload["platforms"][0]["official_sources"][0],
                ]
            ),
            "official source URLs must be unique",
        ),
        (
            lambda payload: payload["platforms"][0].update(
                official_sources=["http://example.test/provider"]
            ),
            "credential-free HTTPS",
        ),
        (
            lambda payload: payload["platforms"][0].update(uniform_raw_access=True),
            "Input should be False",
        ),
        (
            lambda payload: payload["node"].update(exact_hardware_qualified=True),
            "Input should be False",
        ),
        (
            lambda payload: payload["node"].update(
                supported_modes=[
                    payload["node"]["supported_modes"][0],
                    payload["node"]["supported_modes"][0],
                ]
            ),
            "supported modes must be unique",
        ),
        (
            lambda payload: payload["node"].update(
                permission_ids=[
                    payload["node"]["permission_ids"][0],
                    payload["node"]["permission_ids"][0],
                ]
            ),
            "permission IDs must be unique",
        ),
        (
            lambda payload: payload["events"][3]["record"]["clock"].update(drift_ppb=None),
            "requires offset and drift",
        ),
        (
            lambda payload: payload["events"][12]["cursor"].update(expires_at_ns=260),
            "cursor expiry must follow issuance",
        ),
        (
            lambda payload: payload["events"][3]["record"].update(supersedes_revision=1),
            "initial record cannot supersede",
        ),
        (
            lambda payload: payload["events"][0].update(permission_id=None),
            "permission event payload is invalid",
        ),
        (
            lambda payload: payload["events"][3].update(record=None),
            "ingest event payload is invalid",
        ),
        (
            lambda payload: payload["events"][12].update(record_ids=[]),
            "acknowledgement event payload is invalid",
        ),
        (
            lambda payload: payload["events"][3]["record"].update(observed_at_ns=101),
            "observation cannot follow",
        ),
        (
            lambda payload: payload["platforms"][1].update(
                platform_id=payload["platforms"][0]["platform_id"]
            ),
            "platform IDs must be unique",
        ),
        (
            lambda payload: payload["platforms"][0].update(platform_id="unknown_platform"),
            "every required platform family",
        ),
        (
            lambda payload: payload["node"].update(platform_id="unknown_platform"),
            "edge node platform must resolve",
        ),
        (
            lambda payload: payload["events"][1].update(event_id=payload["events"][0]["event_id"]),
            "event IDs must be unique",
        ),
        (
            lambda payload: payload["events"][1].update(sequence=3),
            "sequences must be contiguous",
        ),
        (
            lambda payload: payload["events"][1].update(occurred_at_ns=0),
            "event times must be monotonic",
        ),
        (
            lambda payload: payload["events"][0].update(permission_id="unknown.permission"),
            "permission must resolve",
        ),
        (
            lambda payload: payload["events"][12]["cursor"].update(mode="vendor_cloud"),
            "cursor mode must be supported",
        ),
        (
            lambda payload: payload["events"][7]["record"].update(supersedes_revision=None),
            "immediately prior revision",
        ),
        (
            lambda payload: payload["events"][3]["record"]["clock"].update(authority="unknown"),
            "unknown clock mapping must remain unbounded",
        ),
    ],
)
def test_suite_rejects_incoherent_architecture_or_replay(
    mutate: Any,
    message: str,
) -> None:
    payload = _payload()
    mutate(payload)
    with pytest.raises(ValidationError, match=message):
        EdgeSyncSuite.model_validate(payload)


def test_finding_and_receipt_pass_bits_are_derived() -> None:
    receipt = run_edge_sync_suite(_suite())
    finding = receipt.findings[0].model_dump(mode="json")
    finding["passed"] = not finding["passed"]
    with pytest.raises(ValidationError, match="passed flag disagrees"):
        EdgeSyncFinding.model_validate(finding)

    payload = receipt.model_dump(mode="json", by_alias=True)
    payload["passed"] = not payload["passed"]
    with pytest.raises(ValidationError, match="passed flag disagrees"):
        EdgeSyncReceipt.model_validate(payload)

    payload = receipt.model_dump(mode="json", by_alias=True)
    payload["buffered_record_ids"] = ["record.duplicate", "record.duplicate"]
    with pytest.raises(ValidationError, match="buffered record IDs must be unique"):
        EdgeSyncReceipt.model_validate(payload)


def test_parser_accepts_mapping_and_fails_closed() -> None:
    with pytest.raises(ValueError, match="must be a JSON object"):
        parse_edge_sync_contract("[]")
    with pytest.raises(ValueError, match="unsupported edge-sync schema"):
        parse_edge_sync_contract({"schema": "fluctara.edge-sync-suite.v2"})
    mapping = MappingProxyType(_suite().model_dump(mode="json", by_alias=True))
    assert parse_edge_sync_contract(mapping) == _suite()


def test_draft_2020_12_schema_validates_shared_suite_and_receipt() -> None:
    jsonschema = importlib.import_module("jsonschema")
    validator_type = cast(Any, jsonschema.Draft202012Validator)
    schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
    validator_type.check_schema(schema)
    validator = validator_type(schema)
    validator.validate(_payload())
    validator.validate(run_edge_sync_suite(_suite()).model_dump(mode="json", by_alias=True))
