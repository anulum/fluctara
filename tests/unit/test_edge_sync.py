# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Smartwatch Edge Sync Replay Tests
"""Public deterministic replay behavior and recovery tests."""

from __future__ import annotations

import json
from copy import deepcopy
from pathlib import Path
from typing import Any, cast

from fluctara.contracts.edge_sync import EdgeSyncSuite, ReplayOutcome
from fluctara.devices.edge_sync import run_edge_sync_suite, verify_edge_sync_receipt

FIXTURE = Path(__file__).parents[2] / "tests/fixtures/edge_sync_suite_v1.json"


def _payload() -> dict[str, Any]:
    return cast(dict[str, Any], json.loads(FIXTURE.read_text(encoding="utf-8")))


def _suite(events: list[dict[str, Any]] | None = None) -> EdgeSyncSuite:
    payload = _payload()
    if events is not None:
        for sequence, event in enumerate(events, start=1):
            event["sequence"] = sequence
        payload["events"] = events
    return EdgeSyncSuite.model_validate(payload)


def _event(payload: dict[str, Any], index: int) -> dict[str, Any]:
    event: dict[str, Any] = deepcopy(payload["events"][index])
    return event


def test_shared_fixture_is_deterministic_and_complete() -> None:
    receipt = run_edge_sync_suite(_suite())
    assert receipt == run_edge_sync_suite(_suite())
    assert receipt.passed is True
    assert receipt.final_state == "ready"
    assert receipt.accepted_records == 5
    assert receipt.duplicate_records == 1
    assert receipt.corrected_records == 1
    assert receipt.rejected_records == 2
    assert receipt.expired_records == 1
    assert receipt.buffered_record_ids == ()
    assert verify_edge_sync_receipt(receipt) is True
    assert {finding.observed_outcome for finding in receipt.findings} >= {
        ReplayOutcome.BUFFERED_OFFLINE,
        ReplayOutcome.CORRECTION_BUFFERED,
        ReplayOutcome.CLOCK_EPOCH_CHANGED,
        ReplayOutcome.REJECTED_REORDER,
        ReplayOutcome.CURSOR_RESET_REQUIRED,
        ReplayOutcome.REJECTED_PERMISSION,
    }


def test_receipt_verifier_rejects_unvalidated_mutation() -> None:
    receipt = run_edge_sync_suite(_suite())
    changed = receipt.model_copy(update={"suite_id": "mutated"})
    assert verify_edge_sync_receipt(changed) is False


def test_capacity_is_bounded_without_dropping_existing_record() -> None:
    payload = _payload()
    payload["node"]["buffer_capacity_records"] = 1
    second = _event(payload, 6)
    second["expected_outcome"] = "rejected_capacity"
    events = [_event(payload, index) for index in (0, 1, 2, 3)] + [second]
    payload["events"] = events
    for sequence, event in enumerate(events, start=1):
        event["sequence"] = sequence
    receipt = run_edge_sync_suite(EdgeSyncSuite.model_validate(payload))
    assert receipt.passed is True
    assert receipt.rejected_records == 1
    assert receipt.buffered_record_ids == ("record.alpha.r1",)


def test_changed_duplicate_revision_is_rejected_as_stale() -> None:
    payload = _payload()
    changed = _event(payload, 4)
    changed["record"]["record_id"] = "record.alpha.stale"
    changed["record"]["payload_sha256"] = "sha256:" + ("8" * 64)
    changed["expected_outcome"] = "rejected_stale_revision"
    receipt = run_edge_sync_suite(
        _suite([_event(payload, index) for index in (0, 1, 2, 3)] + [changed])
    )
    assert receipt.passed is True
    assert receipt.rejected_records == 1


def test_non_adjacent_correction_and_full_correction_buffer_are_rejected() -> None:
    payload = _payload()
    correction = _event(payload, 7)
    correction["record"]["stream_id"] = "stream.heart-rate"
    correction["record"]["source_record_id"] = "source.alpha"
    correction["record"]["revision"] = 3
    correction["record"]["supersedes_revision"] = 2
    correction["expected_outcome"] = "rejected_stale_revision"
    prefix = [_event(payload, index) for index in (0, 1, 2, 3)]
    receipt = run_edge_sync_suite(_suite(prefix + [correction]))
    assert receipt.passed is True
    assert receipt.rejected_records == 1

    payload["node"]["buffer_capacity_records"] = 1
    correction["record"]["revision"] = 2
    correction["record"]["supersedes_revision"] = 1
    correction["expected_outcome"] = "rejected_capacity"
    events = prefix + [correction]
    for sequence, event in enumerate(events, start=1):
        event["sequence"] = sequence
    payload["events"] = events
    receipt = run_edge_sync_suite(EdgeSyncSuite.model_validate(payload))
    assert receipt.passed is True
    assert receipt.buffered_record_ids == ("record.alpha.r1",)


def test_acknowledgement_rejects_unknown_record_and_expired_cursor() -> None:
    payload = _payload()
    prefix = [_event(payload, index) for index in (0, 1, 2, 3)]
    relay = _event(payload, 11)
    relay["occurred_at_ns"] = 190
    unknown = _event(payload, 12)
    unknown["record_ids"] = ["record.unknown"]
    unknown["expected_outcome"] = "rejected_acknowledgement"
    unknown["occurred_at_ns"] = 200
    unknown["cursor"]["issued_at_ns"] = 100
    receipt = run_edge_sync_suite(_suite(prefix + [relay, unknown]))
    assert receipt.passed is True
    assert receipt.buffered_record_ids == ("record.alpha.r1",)

    expired = _event(payload, 12)
    expired["record_ids"] = ["record.alpha.r1"]
    expired["expected_outcome"] = "cursor_reset_required"
    expired["occurred_at_ns"] = 200
    expired["cursor"]["issued_at_ns"] = 100
    expired["cursor"]["expires_at_ns"] = 150
    receipt = run_edge_sync_suite(_suite(prefix + [relay, expired]))
    assert receipt.passed is True
    assert receipt.cursor_position_sha256 is None
    assert receipt.buffered_record_ids == ("record.alpha.r1",)


def test_relay_requires_connection_buffer_and_permission() -> None:
    payload = _payload()
    relay = _event(payload, 11)
    relay["expected_outcome"] = "rejected_acknowledgement"
    receipt = run_edge_sync_suite(_suite([_event(payload, index) for index in (0, 1, 2)] + [relay]))
    assert receipt.passed is True
    assert receipt.final_state == "degraded"

    relay["expected_outcome"] = "rejected_permission"
    receipt = run_edge_sync_suite(_suite([_event(payload, 0), relay]))
    assert receipt.passed is True
    assert receipt.final_state == "permission_lost"


def test_acknowledgement_requires_relay_and_advancing_cursor() -> None:
    payload = _payload()
    second_record = _event(payload, 6)
    second_record["expected_outcome"] = "buffered"
    prefix = [_event(payload, index) for index in (0, 1, 2, 3)] + [second_record]
    acknowledgement = _event(payload, 12)
    acknowledgement["record_ids"] = ["record.alpha.r1"]
    acknowledgement["expected_outcome"] = "rejected_acknowledgement"
    receipt = run_edge_sync_suite(_suite(prefix + [acknowledgement]))
    assert receipt.passed is True
    assert receipt.buffered_record_ids == ("record.alpha.r1", "record.beta.r1")

    first_relay = _event(payload, 11)
    first_ack = _event(payload, 12)
    first_ack["record_ids"] = ["record.alpha.r1"]
    second_relay = _event(payload, 13)
    stale_ack = _event(payload, 14)
    stale_ack["record_ids"] = ["record.beta.r1"]
    stale_ack["cursor"]["generation"] = first_ack["cursor"]["generation"]
    stale_ack["expected_outcome"] = "rejected_acknowledgement"
    receipt = run_edge_sync_suite(
        _suite(prefix + [first_relay, first_ack, second_relay, stale_ack])
    )
    assert receipt.passed is True
    assert receipt.cursor_position_sha256 == first_ack["cursor"]["position_sha256"]
    assert receipt.buffered_record_ids == ("record.beta.r1",)


def test_empty_expiry_is_explicit_and_non_destructive() -> None:
    payload = _payload()
    expiry = _event(payload, 17)
    expiry["occurred_at_ns"] = 10
    receipt = run_edge_sync_suite(
        _suite([_event(payload, index) for index in (0, 1, 2)] + [expiry])
    )
    assert receipt.passed is True
    assert receipt.expired_records == 0
    assert receipt.final_state == "ready"

    expiry["occurred_at_ns"] = 3001
    receipt = run_edge_sync_suite(_suite([expiry]))
    assert receipt.passed is True
    assert receipt.final_state == "idle"


def test_expiry_preserves_latest_lineage_until_latest_revision_expires() -> None:
    payload = _payload()
    payload["node"]["buffer_retention_ns"] = 1
    initial = _event(payload, 6)
    initial["expected_outcome"] = "buffered"
    correction = _event(payload, 7)
    correction["expected_outcome"] = "correction_buffered"
    expiry = _event(payload, 17)
    expiry["occurred_at_ns"] = 300
    events = [_event(payload, index) for index in (0, 1, 2)] + [initial, correction, expiry]
    for sequence, event in enumerate(events, start=1):
        event["sequence"] = sequence
    payload["events"] = events
    receipt = run_edge_sync_suite(EdgeSyncSuite.model_validate(payload))
    assert receipt.passed is True
    assert receipt.expired_records == 2
    assert receipt.buffered_record_ids == ()
