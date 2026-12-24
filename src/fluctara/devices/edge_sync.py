# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Smartwatch Edge Sync Replay
"""Deterministic smartwatch edge-node sync emulator.

The emulator operates only on digest-bearing simulated metadata. It verifies
contract behavior for permissions, offline buffers, relay, acknowledgements,
duplicates, corrections, ordering, clock epochs and cursor recovery without
connecting to a provider or qualifying physical hardware.
"""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
from typing import cast

from pydantic import ValidationError

from fluctara.contracts.edge_sync import (
    EdgeEventKind,
    EdgeNodeState,
    EdgeRecord,
    EdgeSyncEvent,
    EdgeSyncFinding,
    EdgeSyncReceipt,
    EdgeSyncSuite,
    ReplayOutcome,
    SyncCursor,
    edge_sync_suite_digest,
    platform_matrix_digest,
)

_ZERO_DIGEST = "sha256:" + ("0" * 64)
_LIMITATIONS = (
    "Replay exercises metadata and state transitions, not a provider or physical device.",
    "Background delivery, data availability and raw access remain platform "
    "and permission specific.",
    "Exact hardware, firmware, operating system and account tuples require separate evidence.",
)


@dataclass
class _ReplayState:
    """Track permissions, connectivity, buffered records and cursor state during replay."""

    required_permissions: frozenset[str]
    buffer_capacity: int
    buffer_retention_ns: int
    connected: bool = False
    granted_permissions: set[str] = field(default_factory=set)
    node_state: EdgeNodeState = EdgeNodeState.IDLE
    buffer: OrderedDict[str, EdgeRecord] = field(default_factory=OrderedDict)
    latest_by_source: dict[tuple[str, str], EdgeRecord] = field(default_factory=dict)
    latest_order_by_stream: dict[str, tuple[str, int, int]] = field(default_factory=dict)
    cursor: SyncCursor | None = None
    accepted_records: int = 0
    duplicate_records: int = 0
    corrected_records: int = 0
    rejected_records: int = 0
    expired_records: int = 0

    @property
    def permission_ready(self) -> bool:
        """Return whether every node permission is currently granted."""
        return self.required_permissions <= self.granted_permissions


def run_edge_sync_suite(suite: EdgeSyncSuite) -> EdgeSyncReceipt:
    """Replay one suite and return a canonical hash-bound receipt."""
    state = _ReplayState(
        required_permissions=frozenset(suite.node.permission_ids),
        buffer_capacity=suite.node.buffer_capacity_records,
        buffer_retention_ns=suite.node.buffer_retention_ns,
    )
    findings = tuple(_apply_event(state, event) for event in suite.events)
    provisional = EdgeSyncReceipt.model_construct(
        schema="fluctara.edge-sync-receipt.v1",
        receipt_id=f"{suite.suite_id}:receipt",
        suite_id=suite.suite_id,
        authority="replay",
        qualification_boundary="documented_architecture_and_replay_only",
        suite_sha256=edge_sync_suite_digest(suite),
        platform_matrix_sha256=platform_matrix_digest(suite.platforms),
        findings=findings,
        final_state=state.node_state,
        buffered_record_ids=tuple(state.buffer),
        cursor_position_sha256=(state.cursor.position_sha256 if state.cursor is not None else None),
        accepted_records=state.accepted_records,
        duplicate_records=state.duplicate_records,
        corrected_records=state.corrected_records,
        rejected_records=state.rejected_records,
        expired_records=state.expired_records,
        passed=all(finding.passed for finding in findings),
        limitations=_LIMITATIONS,
        receipt_sha256=_ZERO_DIGEST,
    )
    payload = provisional.model_dump(mode="json", by_alias=True)
    payload["receipt_sha256"] = _receipt_digest(payload)
    return EdgeSyncReceipt.model_validate(payload)


def verify_edge_sync_receipt(receipt: EdgeSyncReceipt) -> bool:
    """Return whether a receipt remains internally valid and hash-consistent."""
    try:
        EdgeSyncReceipt.model_validate(receipt.model_dump(mode="json", by_alias=True))
    except ValidationError:
        return False
    return True


def _apply_event(state: _ReplayState, event: EdgeSyncEvent) -> EdgeSyncFinding:
    """Dispatch an edge event and compare the observed outcome with the expected one."""
    observed, detail = {
        EdgeEventKind.GRANT_PERMISSION: _grant_permission,
        EdgeEventKind.REVOKE_PERMISSION: _revoke_permission,
        EdgeEventKind.CONNECT: _connect,
        EdgeEventKind.DISCONNECT: _disconnect,
        EdgeEventKind.INGEST: _ingest,
        EdgeEventKind.BEGIN_RELAY: _begin_relay,
        EdgeEventKind.ACKNOWLEDGE: _acknowledge,
        EdgeEventKind.RESET_CURSOR: _reset_cursor,
        EdgeEventKind.EXPIRE_BUFFER: _expire_buffer,
    }[event.kind](state, event)
    return EdgeSyncFinding(
        event_id=event.event_id,
        sequence=event.sequence,
        expected_outcome=event.expected_outcome,
        observed_outcome=observed,
        resulting_state=state.node_state,
        passed=observed is event.expected_outcome,
        detail=detail,
    )


def _grant_permission(
    state: _ReplayState,
    event: EdgeSyncEvent,
) -> tuple[ReplayOutcome, str]:
    """Record the permission grant and update node readiness."""
    permission_id = _permission_id(event)
    state.granted_permissions.add(permission_id)
    if state.permission_ready:
        state.node_state = _connected_state(state)
    return ReplayOutcome.PERMISSION_GRANTED, f"permission {permission_id} granted"


def _revoke_permission(
    state: _ReplayState,
    event: EdgeSyncEvent,
) -> tuple[ReplayOutcome, str]:
    """Remove the permission grant and mark the node as having lost permission."""
    permission_id = _permission_id(event)
    state.granted_permissions.discard(permission_id)
    state.node_state = EdgeNodeState.PERMISSION_LOST
    return ReplayOutcome.PERMISSION_REVOKED, f"permission {permission_id} revoked"


def _connect(
    state: _ReplayState,
    event: EdgeSyncEvent,
) -> tuple[ReplayOutcome, str]:
    """Mark the transport connected and recompute node readiness."""
    del event
    state.connected = True
    state.node_state = _connected_state(state)
    return ReplayOutcome.CONNECTED, "transport connected"


def _disconnect(
    state: _ReplayState,
    event: EdgeSyncEvent,
) -> tuple[ReplayOutcome, str]:
    """Mark the transport offline while preserving the buffer for later relay."""
    del event
    state.connected = False
    state.node_state = EdgeNodeState.OFFLINE
    return ReplayOutcome.DISCONNECTED, "transport disconnected; bounded buffering remains explicit"


def _ingest(
    state: _ReplayState,
    event: EdgeSyncEvent,
) -> tuple[ReplayOutcome, str]:
    """Check permissions and record identity before admitting data to the bounded buffer."""
    record = _record(event)
    if not state.permission_ready:
        state.rejected_records += 1
        state.node_state = EdgeNodeState.PERMISSION_LOST
        return ReplayOutcome.REJECTED_PERMISSION, "record rejected because permission is incomplete"

    source_key = (record.stream_id, record.source_record_id)
    latest = state.latest_by_source.get(source_key)
    if latest is not None:
        if (
            latest.revision == record.revision
            and latest.operation is record.operation
            and latest.payload_sha256 == record.payload_sha256
        ):
            state.duplicate_records += 1
            return ReplayOutcome.DUPLICATE_IGNORED, "stable source identity and digest already seen"
        if record.revision <= latest.revision:
            state.rejected_records += 1
            return (
                ReplayOutcome.REJECTED_STALE_REVISION,
                "record revision does not advance exact source lineage",
            )
        if record.supersedes_revision != latest.revision:
            state.rejected_records += 1
            return (
                ReplayOutcome.REJECTED_STALE_REVISION,
                "correction does not supersede the current source revision",
            )
        if not _has_capacity(state):
            state.rejected_records += 1
            return ReplayOutcome.REJECTED_CAPACITY, "bounded edge buffer is full"
        state.buffer[record.record_id] = record
        state.latest_by_source[source_key] = record
        state.accepted_records += 1
        state.corrected_records += 1
        state.node_state = EdgeNodeState.BUFFERING if state.connected else EdgeNodeState.OFFLINE
        return ReplayOutcome.CORRECTION_BUFFERED, "adjacent correction retained with lineage"

    order = state.latest_order_by_stream.get(record.stream_id)
    if (
        order is not None
        and record.clock.source_epoch == order[0]
        and (
            record.source_ticks < order[1]
            or (record.source_ticks == order[1] and record.source_sequence <= order[2])
        )
    ):
        state.rejected_records += 1
        return (
            ReplayOutcome.REJECTED_REORDER,
            "tick or sequence regressed inside one source epoch",
        )
    if not _has_capacity(state):
        state.rejected_records += 1
        return ReplayOutcome.REJECTED_CAPACITY, "bounded edge buffer is full"

    epoch_changed = order is not None and record.clock.source_epoch != order[0]
    state.buffer[record.record_id] = record
    state.latest_by_source[source_key] = record
    state.latest_order_by_stream[record.stream_id] = (
        record.clock.source_epoch,
        record.source_ticks,
        record.source_sequence,
    )
    state.accepted_records += 1
    state.node_state = EdgeNodeState.BUFFERING if state.connected else EdgeNodeState.OFFLINE
    if epoch_changed:
        return ReplayOutcome.CLOCK_EPOCH_CHANGED, "clock regression retained under a new epoch"
    if state.connected:
        return ReplayOutcome.BUFFERED, "record buffered for an explicit relay"
    return ReplayOutcome.BUFFERED_OFFLINE, "record buffered while transport is offline"


def _begin_relay(
    state: _ReplayState,
    event: EdgeSyncEvent,
) -> tuple[ReplayOutcome, str]:
    """Start a relay without removing records that still await acknowledgement."""
    del event
    if not state.permission_ready:
        state.rejected_records += 1
        state.node_state = EdgeNodeState.PERMISSION_LOST
        return ReplayOutcome.REJECTED_PERMISSION, "relay rejected because permission is incomplete"
    if not state.connected or not state.buffer:
        state.rejected_records += 1
        state.node_state = EdgeNodeState.DEGRADED
        return (
            ReplayOutcome.REJECTED_ACKNOWLEDGEMENT,
            "relay requires a connected transport and buffered records",
        )
    state.node_state = EdgeNodeState.SYNCING
    return ReplayOutcome.RELAY_STARTED, "relay started with records still unacknowledged"


def _acknowledge(
    state: _ReplayState,
    event: EdgeSyncEvent,
) -> tuple[ReplayOutcome, str]:
    """Validate the cursor and remove only explicitly acknowledged records."""
    cursor = _cursor(event)
    if cursor.expires_at_ns is not None and cursor.expires_at_ns <= event.occurred_at_ns:
        state.cursor = None
        state.rejected_records += 1
        state.node_state = EdgeNodeState.DEGRADED
        return ReplayOutcome.CURSOR_RESET_REQUIRED, "acknowledgement cursor is expired"
    if state.node_state is not EdgeNodeState.SYNCING:
        state.rejected_records += 1
        state.node_state = EdgeNodeState.DEGRADED
        return (
            ReplayOutcome.REJECTED_ACKNOWLEDGEMENT,
            "acknowledgement requires an active relay",
        )
    if state.cursor is not None and cursor.generation <= state.cursor.generation:
        state.rejected_records += 1
        state.node_state = EdgeNodeState.DEGRADED
        return (
            ReplayOutcome.REJECTED_ACKNOWLEDGEMENT,
            "cursor generation must advance the acknowledged position",
        )
    if any(record_id not in state.buffer for record_id in event.record_ids):
        state.rejected_records += 1
        state.node_state = EdgeNodeState.DEGRADED
        return (
            ReplayOutcome.REJECTED_ACKNOWLEDGEMENT,
            "acknowledgement references a record outside the current buffer",
        )
    for record_id in event.record_ids:
        del state.buffer[record_id]
    state.cursor = cursor
    state.node_state = EdgeNodeState.RELAY_PENDING if state.buffer else EdgeNodeState.READY
    return ReplayOutcome.ACKNOWLEDGED, "only explicitly acknowledged records left the buffer"


def _reset_cursor(
    state: _ReplayState,
    event: EdgeSyncEvent,
) -> tuple[ReplayOutcome, str]:
    """Discard the cursor and require a bounded reread with duplicate detection."""
    del event
    state.cursor = None
    state.node_state = EdgeNodeState.DEGRADED
    return (
        ReplayOutcome.CURSOR_RESET_REQUIRED,
        "cursor reset requires bounded reread and deduplication",
    )


def _expire_buffer(
    state: _ReplayState,
    event: EdgeSyncEvent,
) -> tuple[ReplayOutcome, str]:
    """Remove unacknowledged records whose retention interval has elapsed."""
    expired = [
        record_id
        for record_id, record in state.buffer.items()
        if event.occurred_at_ns - record.observed_at_ns > state.buffer_retention_ns
    ]
    for record_id in expired:
        record = state.buffer.pop(record_id)
        source_key = (record.stream_id, record.source_record_id)
        if state.latest_by_source.get(source_key) == record:
            del state.latest_by_source[source_key]
    state.expired_records += len(expired)
    state.node_state = _connected_state(state)
    return ReplayOutcome.BUFFER_EXPIRED, f"expired {len(expired)} unacknowledged records"


def _connected_state(state: _ReplayState) -> EdgeNodeState:
    """Derive node state from permission readiness, transport and buffered records."""
    if not state.permission_ready:
        return EdgeNodeState.IDLE
    if not state.connected:
        return EdgeNodeState.OFFLINE
    if state.buffer:
        return EdgeNodeState.RELAY_PENDING
    return EdgeNodeState.READY


def _has_capacity(state: _ReplayState) -> bool:
    """Check whether the buffer has room for another record."""
    return len(state.buffer) < state.buffer_capacity


def _permission_id(event: EdgeSyncEvent) -> str:
    """Read the permission identifier from a validated permission event."""
    return cast(str, event.permission_id)


def _record(event: EdgeSyncEvent) -> EdgeRecord:
    """Extract the record carried by a validated ingestion event."""
    return cast(EdgeRecord, event.record)


def _cursor(event: EdgeSyncEvent) -> SyncCursor:
    """Extract the sync cursor from a validated acknowledgement event."""
    return cast(SyncCursor, event.cursor)


def _receipt_digest(payload: dict[str, object]) -> str:
    """Hash the canonical JSON replay receipt and prefix the digest with its algorithm."""
    import hashlib
    import json

    canonical = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
    return f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"


__all__ = [
    "run_edge_sync_suite",
    "verify_edge_sync_receipt",
]
