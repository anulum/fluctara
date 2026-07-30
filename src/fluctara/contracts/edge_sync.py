# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Smartwatch Edge Sync Contracts
"""Versioned smartwatch edge-node and deterministic sync contracts.

The contract separates documented platform feasibility from runtime evidence.
It records permissions, buffering, relay, cursors, duplicates, corrections,
clock mappings and recovery without claiming provider entitlement, uniform raw
access, background guarantees, exact-device support or hardware qualification.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Mapping
from enum import StrEnum
from typing import Annotated, Any, Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

EDGE_SYNC_SUITE_SCHEMA_V1 = "fluctara.edge-sync-suite.v1"
EDGE_SYNC_RECEIPT_SCHEMA_V1 = "fluctara.edge-sync-receipt.v1"
EDGE_SYNC_QUALIFICATION_BOUNDARY = "documented_architecture_and_replay_only"
MAX_WIRE_INTEGER = 9_007_199_254_740_991
MAX_PLATFORMS = 16
MAX_EVENTS = 4_096
MAX_RECORD_IDS = 4_096
MAX_TEXT_ITEMS = 32
REQUIRED_PLATFORM_IDS = frozenset(
    {
        "apple_watch",
        "wear_os",
        "samsung_health",
        "garmin_connect",
        "fitbit_web",
        "oura_cloud",
        "polar_accesslink",
    }
)

Identifier = Annotated[
    str,
    Field(min_length=1, max_length=128, pattern=r"^[a-z0-9][a-z0-9._:/+-]*$"),
]
VersionString = Annotated[
    str,
    Field(min_length=1, max_length=96, pattern=r"^[A-Za-z0-9][A-Za-z0-9._+:-]*$"),
]
Digest = Annotated[str, Field(pattern=r"^sha256:[0-9a-f]{64}$")]
WireInteger = Annotated[int, Field(ge=0, le=MAX_WIRE_INTEGER)]
BoundedText = Annotated[str, Field(min_length=1, max_length=512)]


class StrictModel(BaseModel):
    """Closed v1 edge-sync record."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


class IntegrationMode(StrEnum):
    """Acquisition path between a wearable source and Fluctara."""

    DIRECT_LIVE = "direct_live"
    PLATFORM_STORE = "platform_store"
    VENDOR_CLOUD = "vendor_cloud"
    FILE_IMPORT = "file_import"


class ModeAvailability(StrEnum):
    """Evidence level for one platform and integration mode."""

    DOCUMENTED = "documented"
    CONDITIONAL = "conditional"
    UNAVAILABLE = "unavailable"


class BackgroundPolicy(StrEnum):
    """Declared background-execution envelope for an edge node."""

    FOREGROUND_ONLY = "foreground_only"
    USER_SESSION = "user_session"
    PERMISSION_GATED = "permission_gated"
    PROVIDER_MANAGED = "provider_managed"
    NOT_APPLICABLE = "not_applicable"


class EdgeNodeState(StrEnum):
    """Deterministic replay state of one edge node."""

    IDLE = "idle"
    READY = "ready"
    BUFFERING = "buffering"
    OFFLINE = "offline"
    RELAY_PENDING = "relay_pending"
    SYNCING = "syncing"
    PERMISSION_LOST = "permission_lost"
    DEGRADED = "degraded"


class RecordOperation(StrEnum):
    """Mutation represented by one source record."""

    UPSERT = "upsert"
    DELETE = "delete"


class ClockAuthority(StrEnum):
    """Evidence authority for mapping source ticks to host time."""

    MEASURED = "measured"
    PROVIDER_REPORTED = "provider_reported"
    REPLAY = "replay"
    UNKNOWN = "unknown"


class EdgeEventKind(StrEnum):
    """Input event understood by the deterministic replay engine."""

    GRANT_PERMISSION = "grant_permission"
    REVOKE_PERMISSION = "revoke_permission"
    CONNECT = "connect"
    DISCONNECT = "disconnect"
    INGEST = "ingest"
    BEGIN_RELAY = "begin_relay"
    ACKNOWLEDGE = "acknowledge"
    RESET_CURSOR = "reset_cursor"
    EXPIRE_BUFFER = "expire_buffer"


class ReplayOutcome(StrEnum):
    """Expected and observed result for one replay event."""

    PERMISSION_GRANTED = "permission_granted"
    PERMISSION_REVOKED = "permission_revoked"
    CONNECTED = "connected"
    DISCONNECTED = "disconnected"
    BUFFERED = "buffered"
    BUFFERED_OFFLINE = "buffered_offline"
    DUPLICATE_IGNORED = "duplicate_ignored"
    CORRECTION_BUFFERED = "correction_buffered"
    CLOCK_EPOCH_CHANGED = "clock_epoch_changed"
    REJECTED_PERMISSION = "rejected_permission"
    REJECTED_REORDER = "rejected_reorder"
    REJECTED_STALE_REVISION = "rejected_stale_revision"
    REJECTED_CAPACITY = "rejected_capacity"
    REJECTED_ACKNOWLEDGEMENT = "rejected_acknowledgement"
    RELAY_STARTED = "relay_started"
    ACKNOWLEDGED = "acknowledged"
    CURSOR_RESET_REQUIRED = "cursor_reset_required"
    BUFFER_EXPIRED = "buffer_expired"


class ModeFeasibility(StrictModel):
    """Officially documented status and constraints for one mode."""

    mode: IntegrationMode
    availability: ModeAvailability
    requirements: tuple[BoundedText, ...] = Field(min_length=1, max_length=MAX_TEXT_ITEMS)
    limitations: tuple[BoundedText, ...] = Field(min_length=1, max_length=MAX_TEXT_ITEMS)


class PlatformFeasibility(StrictModel):
    """As-of official-source evidence for one platform family."""

    platform_id: Identifier
    as_of_date: Annotated[str, Field(pattern=r"^20[0-9]{2}-[0-9]{2}-[0-9]{2}$")]
    official_sources: tuple[Annotated[str, Field(min_length=12, max_length=512)], ...] = Field(
        min_length=1,
        max_length=16,
    )
    modes: tuple[ModeFeasibility, ...] = Field(
        min_length=len(IntegrationMode),
        max_length=len(IntegrationMode),
    )
    emulator_available: bool
    uniform_raw_access: Literal[False]
    exact_hardware_qualified: Literal[False]

    @field_validator("official_sources")
    @classmethod
    def validate_official_sources(cls, values: tuple[str, ...]) -> tuple[str, ...]:
        """Require unique HTTPS source URLs without fragments or credentials."""

        if len(set(values)) != len(values):
            raise ValueError("official source URLs must be unique")
        for value in values:
            parsed = urlparse(value)
            if (
                parsed.scheme != "https"
                or not parsed.netloc
                or parsed.username is not None
                or parsed.password is not None
                or parsed.fragment
            ):
                raise ValueError("official sources must be credential-free HTTPS URLs")
        return values

    @model_validator(mode="after")
    def validate_modes(self) -> PlatformFeasibility:
        """Require every integration mode exactly once."""

        modes = [item.mode for item in self.modes]
        if len(set(modes)) != len(IntegrationMode) or set(modes) != set(IntegrationMode):
            raise ValueError("platform feasibility must declare every integration mode once")
        return self


class EdgeNodeDescriptor(StrictModel):
    """Versioned edge-node constraints, not a qualification claim."""

    node_id: Identifier
    platform_id: Identifier
    runtime_version: VersionString
    application_version: VersionString
    supported_modes: tuple[IntegrationMode, ...] = Field(min_length=1, max_length=4)
    permission_ids: tuple[Identifier, ...] = Field(min_length=1, max_length=32)
    background_policy: BackgroundPolicy
    phone_relay_required: bool
    buffer_capacity_records: Annotated[int, Field(ge=1, le=MAX_RECORD_IDS)]
    buffer_retention_ns: Annotated[int, Field(ge=1, le=MAX_WIRE_INTEGER)]
    constraints: tuple[BoundedText, ...] = Field(min_length=1, max_length=MAX_TEXT_ITEMS)
    exact_hardware_qualified: Literal[False]

    @model_validator(mode="after")
    def validate_unique_sets(self) -> EdgeNodeDescriptor:
        """Reject duplicate modes or permission identifiers."""

        if len(set(self.supported_modes)) != len(self.supported_modes):
            raise ValueError("edge-node supported modes must be unique")
        if len(set(self.permission_ids)) != len(self.permission_ids):
            raise ValueError("edge-node permission IDs must be unique")
        return self


class ClockMapping(StrictModel):
    """Explicit source-to-host clock mapping with bounded uncertainty."""

    source_domain: Identifier
    source_epoch: Identifier
    target_domain: Identifier
    offset_ns: Annotated[int, Field(ge=-(2**53 - 1), le=2**53 - 1)] | None
    drift_ppb: Annotated[int, Field(ge=-1_000_000_000, le=1_000_000_000)] | None
    uncertainty_ns: WireInteger
    authority: ClockAuthority

    @model_validator(mode="after")
    def validate_authority(self) -> ClockMapping:
        """Keep unknown mappings unbounded and without invented corrections."""

        if self.authority is ClockAuthority.UNKNOWN:
            if (
                self.offset_ns is not None
                or self.drift_ppb is not None
                or self.uncertainty_ns != MAX_WIRE_INTEGER
            ):
                raise ValueError("unknown clock mapping must remain unbounded")
        elif self.offset_ns is None or self.drift_ppb is None:
            raise ValueError("observed clock mapping requires offset and drift")
        return self


class SyncCursor(StrictModel):
    """Opaque provider/store position represented only by a digest."""

    cursor_id: Identifier
    mode: IntegrationMode
    position_sha256: Digest
    generation: Annotated[int, Field(ge=1, le=2**31 - 1)]
    issued_at_ns: WireInteger
    expires_at_ns: WireInteger | None = None

    @model_validator(mode="after")
    def validate_expiry(self) -> SyncCursor:
        """Require cursor expiry to follow issuance."""

        if self.expires_at_ns is not None and self.expires_at_ns <= self.issued_at_ns:
            raise ValueError("cursor expiry must follow issuance")
        return self


class EdgeRecord(StrictModel):
    """Digest-only wearable record metadata carried by replay."""

    record_id: Identifier
    stream_id: Identifier
    source_record_id: Identifier
    revision: Annotated[int, Field(ge=1, le=2**31 - 1)]
    supersedes_revision: Annotated[int, Field(ge=1, le=2**31 - 1)] | None = None
    operation: RecordOperation
    payload_schema: Identifier
    payload_sha256: Digest
    source_ticks: WireInteger
    source_sequence: WireInteger
    clock: ClockMapping
    observed_at_ns: WireInteger
    simulated: Literal[True]

    @model_validator(mode="after")
    def validate_revision(self) -> EdgeRecord:
        """Require exact adjacent correction lineage."""

        if self.revision == 1 and self.supersedes_revision is not None:
            raise ValueError("initial record cannot supersede a revision")
        if self.revision > 1 and self.supersedes_revision != self.revision - 1:
            raise ValueError("correction must supersede the immediately prior revision")
        return self


class EdgeSyncEvent(StrictModel):
    """One deterministic input and fixture-owned expected outcome."""

    event_id: Identifier
    sequence: Annotated[int, Field(ge=1, le=MAX_EVENTS)]
    kind: EdgeEventKind
    occurred_at_ns: WireInteger
    permission_id: Identifier | None = None
    record: EdgeRecord | None = None
    record_ids: tuple[Identifier, ...] = Field(default=(), max_length=MAX_RECORD_IDS)
    cursor: SyncCursor | None = None
    expected_outcome: ReplayOutcome

    @model_validator(mode="after")
    def validate_payload(self) -> EdgeSyncEvent:
        """Require exactly the payload owned by each event kind."""

        permission_event = self.kind in {
            EdgeEventKind.GRANT_PERMISSION,
            EdgeEventKind.REVOKE_PERMISSION,
        }
        if permission_event != (self.permission_id is not None):
            raise ValueError("permission event payload is invalid")
        if (self.kind is EdgeEventKind.INGEST) != (self.record is not None):
            raise ValueError("ingest event payload is invalid")
        acknowledgement = self.kind is EdgeEventKind.ACKNOWLEDGE
        if acknowledgement != bool(self.record_ids) or acknowledgement != (self.cursor is not None):
            raise ValueError("acknowledgement event payload is invalid")
        if self.record is not None and self.record.observed_at_ns > self.occurred_at_ns:
            raise ValueError("record observation cannot follow its ingest event")
        return self


class EdgeSyncSuite(StrictModel):
    """Complete deterministic smartwatch edge-sync replay input."""

    schema_id: Literal["fluctara.edge-sync-suite.v1"] = Field(alias="schema")
    suite_id: Identifier
    suite_version: Annotated[int, Field(ge=1, le=2**31 - 1)]
    authority: Literal["replay"]
    qualification_boundary: Literal["documented_architecture_and_replay_only"]
    node: EdgeNodeDescriptor
    platforms: tuple[PlatformFeasibility, ...] = Field(
        min_length=len(REQUIRED_PLATFORM_IDS),
        max_length=MAX_PLATFORMS,
    )
    events: tuple[EdgeSyncEvent, ...] = Field(min_length=1, max_length=MAX_EVENTS)

    @model_validator(mode="after")
    def validate_suite(self) -> EdgeSyncSuite:
        """Require complete platform evidence and monotonic replay inputs."""

        platform_ids = [item.platform_id for item in self.platforms]
        if len(set(platform_ids)) != len(platform_ids):
            raise ValueError("platform IDs must be unique")
        if set(platform_ids) != REQUIRED_PLATFORM_IDS:
            raise ValueError("suite must contain every required platform family exactly once")
        if self.node.platform_id not in set(platform_ids):
            raise ValueError("edge node platform must resolve in feasibility evidence")
        event_ids = [event.event_id for event in self.events]
        if len(set(event_ids)) != len(event_ids):
            raise ValueError("edge-sync event IDs must be unique")
        if [event.sequence for event in self.events] != list(range(1, len(self.events) + 1)):
            raise ValueError("edge-sync event sequences must be contiguous and ascending")
        event_times = [event.occurred_at_ns for event in self.events]
        if event_times != sorted(event_times):
            raise ValueError("edge-sync event times must be monotonic")
        if any(
            event.permission_id is not None and event.permission_id not in self.node.permission_ids
            for event in self.events
        ):
            raise ValueError("event permission must resolve in edge-node descriptor")
        if any(
            event.cursor is not None and event.cursor.mode not in self.node.supported_modes
            for event in self.events
        ):
            raise ValueError("cursor mode must be supported by the edge node")
        return self


class EdgeSyncFinding(StrictModel):
    """Observed replay disposition and resulting node state."""

    event_id: Identifier
    sequence: Annotated[int, Field(ge=1, le=MAX_EVENTS)]
    expected_outcome: ReplayOutcome
    observed_outcome: ReplayOutcome
    resulting_state: EdgeNodeState
    passed: bool
    detail: BoundedText

    @model_validator(mode="after")
    def validate_passed(self) -> EdgeSyncFinding:
        """Derive pass state from expected and observed outcomes."""

        if self.passed != (self.expected_outcome is self.observed_outcome):
            raise ValueError("finding passed flag disagrees with outcomes")
        return self


class EdgeSyncReceipt(StrictModel):
    """Hash-bound deterministic replay result."""

    schema_id: Literal["fluctara.edge-sync-receipt.v1"] = Field(alias="schema")
    receipt_id: Identifier
    suite_id: Identifier
    authority: Literal["replay"]
    qualification_boundary: Literal["documented_architecture_and_replay_only"]
    suite_sha256: Digest
    platform_matrix_sha256: Digest
    findings: tuple[EdgeSyncFinding, ...] = Field(min_length=1, max_length=MAX_EVENTS)
    final_state: EdgeNodeState
    buffered_record_ids: tuple[Identifier, ...] = Field(max_length=MAX_RECORD_IDS)
    cursor_position_sha256: Digest | None
    accepted_records: WireInteger
    duplicate_records: WireInteger
    corrected_records: WireInteger
    rejected_records: WireInteger
    expired_records: WireInteger
    passed: bool
    limitations: tuple[BoundedText, ...] = Field(min_length=1, max_length=MAX_TEXT_ITEMS)
    receipt_sha256: Digest

    @model_validator(mode="after")
    def validate_receipt(self) -> EdgeSyncReceipt:
        """Verify decision truth, buffered identity and canonical digest."""

        if self.passed != all(finding.passed for finding in self.findings):
            raise ValueError("receipt passed flag disagrees with findings")
        if len(set(self.buffered_record_ids)) != len(self.buffered_record_ids):
            raise ValueError("buffered record IDs must be unique")
        if self.receipt_sha256 != edge_sync_receipt_digest(self):
            raise ValueError("edge-sync receipt digest is invalid")
        return self


EdgeSyncContract = EdgeSyncSuite | EdgeSyncReceipt


def canonical_edge_sync_json(contract: EdgeSyncContract) -> str:
    """Return recursively sorted compact UTF-8 JSON."""

    return json.dumps(
        contract.model_dump(mode="json", by_alias=True),
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


def edge_sync_suite_digest(suite: EdgeSyncSuite) -> str:
    """Return the canonical replay-suite digest."""

    return _digest(canonical_edge_sync_json(suite))


def platform_matrix_digest(platforms: tuple[PlatformFeasibility, ...]) -> str:
    """Return a canonical digest over platform evidence ordered by platform ID."""

    payload = [
        platform.model_dump(mode="json")
        for platform in sorted(platforms, key=lambda item: item.platform_id)
    ]
    return _digest(json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True))


def edge_sync_receipt_digest(receipt: EdgeSyncReceipt) -> str:
    """Return the receipt digest with its own digest field blanked."""

    payload = receipt.model_dump(mode="json", by_alias=True)
    payload["receipt_sha256"] = "sha256:" + ("0" * 64)
    return _digest(json.dumps(payload, ensure_ascii=False, separators=(",", ":"), sort_keys=True))


def parse_edge_sync_contract(
    payload: str | bytes | Mapping[str, Any],
) -> EdgeSyncContract:
    """Parse one supported edge-sync suite or receipt."""

    decoded = json.loads(payload) if isinstance(payload, (str, bytes)) else payload
    if not isinstance(decoded, Mapping):
        raise ValueError("edge-sync contract must be a JSON object")
    data = dict(decoded)
    schema = data.get("schema")
    if schema == EDGE_SYNC_SUITE_SCHEMA_V1:
        return EdgeSyncSuite.model_validate(data)
    if schema == EDGE_SYNC_RECEIPT_SCHEMA_V1:
        return EdgeSyncReceipt.model_validate(data)
    raise ValueError(f"unsupported edge-sync schema: {schema!r}")


def _digest(canonical: str) -> str:
    return f"sha256:{hashlib.sha256(canonical.encode('utf-8')).hexdigest()}"


__all__ = [
    "EDGE_SYNC_QUALIFICATION_BOUNDARY",
    "EDGE_SYNC_RECEIPT_SCHEMA_V1",
    "EDGE_SYNC_SUITE_SCHEMA_V1",
    "BackgroundPolicy",
    "ClockAuthority",
    "ClockMapping",
    "EdgeEventKind",
    "EdgeNodeDescriptor",
    "EdgeNodeState",
    "EdgeRecord",
    "EdgeSyncFinding",
    "EdgeSyncReceipt",
    "EdgeSyncSuite",
    "EdgeSyncEvent",
    "IntegrationMode",
    "ModeAvailability",
    "ModeFeasibility",
    "PlatformFeasibility",
    "RecordOperation",
    "ReplayOutcome",
    "SyncCursor",
    "canonical_edge_sync_json",
    "edge_sync_receipt_digest",
    "edge_sync_suite_digest",
    "parse_edge_sync_contract",
    "platform_matrix_digest",
]
