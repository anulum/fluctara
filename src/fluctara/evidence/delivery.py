# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Delivery Receipt Evidence Store
"""Owner-scoped append-only delivery receipts with authenticated chain heads.

The SQLite authority stores no waveform or open payload. An immutable receipt
header starts an HMAC-SHA256 event chain, and a separately authenticated
chain-head checkpoint binds the current event count and head. Replaying both
detects mutation, insertion, reordering, deletion and truncation.

Each event appended by this version also carries ``received_at``, the server time the
append was accepted, inside its authenticated link. The event's own ``observed_at`` is
the client's claim; ``received_at`` is the only time on the receipt that the server
measured. Events stored before the column existed have no ``received_at`` and keep
verifying under the original link format.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import sqlite3
import threading
import uuid
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fluctara.config import is_production, privacy_hmac_key
from fluctara.contracts.delivery import (
    DELIVERY_RECEIPT_SCHEMA_V1,
    DeliveryCheckpoint,
    DeliveryEvent,
    DeliveryReceipt,
    EvidenceAvailability,
)
from fluctara.platform.sqlite_paths import close_with_owner, ensure_sqlite_parent

_DEV_KEY = b"fluctara-delivery-development-only-key-v1"
_LIFECYCLE = {
    DeliveryCheckpoint.REQUESTED: 1,
    DeliveryCheckpoint.COMPILED: 2,
    DeliveryCheckpoint.SCHEDULED: 3,
    DeliveryCheckpoint.ACKNOWLEDGED: 4,
    DeliveryCheckpoint.DELIVERED: 5,
    DeliveryCheckpoint.MEASURED: 6,
    DeliveryCheckpoint.STOPPED: 7,
}
_DELIVERY_EVIDENCE = {
    DeliveryCheckpoint.DELIVERED,
    DeliveryCheckpoint.MEASURED,
}

_CREATE_RECEIPTS = """
CREATE TABLE IF NOT EXISTS delivery_receipts (
    receipt_id TEXT PRIMARY KEY,
    owner_id TEXT NOT NULL,
    owner_ref TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    request_digest TEXT NOT NULL,
    ir_id TEXT NOT NULL,
    ir_digest TEXT NOT NULL,
    expected_channel_ids_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    integrity_key_id TEXT NOT NULL,
    receipt_mac TEXT NOT NULL,
    event_count INTEGER NOT NULL,
    head_event_mac TEXT NOT NULL,
    checkpoint_mac TEXT NOT NULL,
    UNIQUE(owner_id, idempotency_key)
)
"""

_CREATE_EVENTS = """
CREATE TABLE IF NOT EXISTS delivery_events (
    receipt_id TEXT NOT NULL,
    sequence INTEGER NOT NULL,
    event_id TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    event_json TEXT NOT NULL,
    event_digest TEXT NOT NULL,
    previous_mac TEXT NOT NULL,
    event_mac TEXT NOT NULL,
    integrity_key_id TEXT NOT NULL,
    received_at TEXT,
    PRIMARY KEY(receipt_id, sequence),
    UNIQUE(receipt_id, event_id),
    UNIQUE(receipt_id, idempotency_key),
    FOREIGN KEY(receipt_id) REFERENCES delivery_receipts(receipt_id)
)
"""


class IdempotencyConflict(ValueError):
    """An idempotency key was reused with different canonical content."""


class UnknownDeliveryChannel(ValueError):
    """An appended delivery event named a channel outside the receipt header."""


class DeliveryIntegrityError(RuntimeError):
    """A stored receipt no longer verifies, so it is not exported as if it did."""


@dataclass(frozen=True)
class DeliveryIntegrity:
    """Result of verifying one owner-scoped receipt and its complete event chain."""

    valid: bool
    verified_events: int
    event_count: int
    head_event_mac: str | None
    first_invalid_sequence: int | None = None


def derive_delivery_integrity_key(material: str | None = None) -> bytes:
    """Derive the domain-separated delivery key from privacy HMAC material.

    Production requires the existing dedicated privacy key. Development uses a
    stable non-secret key so a file-backed test receipt survives process restart.
    """
    configured = material if material is not None else privacy_hmac_key()
    if not configured:
        if is_production():
            raise RuntimeError(
                "FLUCTARA_PRIVACY_HMAC_KEY must be explicit for delivery evidence "
                "when FLUCTARA_PRODUCTION=true"
            )
        source = _DEV_KEY
    else:
        source = configured.encode("utf-8")
    if is_production() and len(source) < 32:
        raise RuntimeError("FLUCTARA_PRIVACY_HMAC_KEY must contain at least 32 bytes")
    return hmac.new(
        source,
        b"fluctara-delivery-receipt-integrity-v1",
        hashlib.sha256,
    ).digest()


def _canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), default=str)


def _digest(value: object) -> str:
    return hashlib.sha256(_canonical(value).encode("utf-8")).hexdigest()


def _mac(key: bytes, label: bytes, value: object) -> str:
    return hmac.new(
        key,
        label + b"\0" + _canonical(value).encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _event_mac(key: bytes, record: dict[str, Any], received_at: str | None) -> str:
    """Authenticate one event link, binding ``received_at`` when the event has one.

    Links written before ``received_at`` existed use the original ``receipt-event-v1``
    format. A link with a server receive time uses ``receipt-event-v2``, so removing or
    changing that time fails verification instead of turning into an older link.
    """
    if received_at is None:
        return _mac(key, b"receipt-event-v1", record)
    return _mac(key, b"receipt-event-v2", {**record, "received_at": received_at})


class DeliveryReceiptStore:
    """SQLite authority for immutable headers and append-only delivery events."""

    def __init__(
        self,
        path: str | Path,
        *,
        integrity_key: bytes | None = None,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        """Open or create the authority at ``path``.

        ``clock`` returns the current aware time and defaults to the UTC system clock;
        it stamps receipt creation and every event's ``received_at``.
        """
        self.path = str(path)
        self._clock = clock or (lambda: datetime.now(UTC))
        self._in_memory = self.path == ":memory:"
        self._key = bytes(integrity_key or derive_delivery_integrity_key())
        if len(self._key) < 32:
            raise RuntimeError("delivery receipt integrity key must be at least 32 bytes")
        self._key_id = hashlib.sha256(b"fluctara-delivery-key-id-v1\0" + self._key).hexdigest()[:16]
        self._lock = threading.RLock()
        ensure_sqlite_parent(self.path)
        self._shared: sqlite3.Connection | None = None
        if self._in_memory:
            self._shared = sqlite3.connect(":memory:", check_same_thread=False)
            close_with_owner(self, self._shared)
            self._configure(self._shared)
        with self._connection() as conn:
            conn.execute(_CREATE_RECEIPTS)
            conn.execute(_CREATE_EVENTS)
            columns = {
                str(row["name"]) for row in conn.execute("PRAGMA table_info(delivery_events)")
            }
            if "received_at" not in columns:
                conn.execute("ALTER TABLE delivery_events ADD COLUMN received_at TEXT")
            conn.execute(
                "CREATE INDEX IF NOT EXISTS idx_delivery_owner_created "
                "ON delivery_receipts(owner_id, created_at DESC)"
            )
            conn.commit()

    @staticmethod
    def _configure(conn: sqlite3.Connection) -> None:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA foreign_keys=ON")

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        if self._shared is not None:
            yield self._shared
            return
        conn = sqlite3.connect(self.path, timeout=5.0)
        self._configure(conn)
        try:
            yield conn
        finally:
            conn.close()

    def close(self) -> None:
        """Close the shared in-memory connection, if one exists."""
        with self._lock:
            if self._shared is not None:
                self._shared.close()
                self._shared = None

    def _owner_ref(self, owner_id: str) -> str:
        return hmac.new(
            self._key,
            b"fluctara-delivery-owner-v1\0" + owner_id.encode("utf-8"),
            hashlib.sha256,
        ).hexdigest()[:32]

    def create_receipt(
        self,
        owner_id: str,
        idempotency_key: str,
        ir_id: str,
        ir_digest: str,
        expected_channel_ids: Sequence[str],
    ) -> dict[str, Any]:
        """Create or idempotently replay one immutable receipt header."""
        provisional = DeliveryReceipt(
            schema="fluctara.delivery-receipt.v1",
            receipt_id="delivery-provisional",
            ir_id=ir_id,
            ir_digest=ir_digest,
            expected_channel_ids=list(expected_channel_ids),
            events=[],
        )
        request = {
            "idempotency_key": idempotency_key,
            "ir_id": provisional.ir_id,
            "ir_digest": provisional.ir_digest,
            "expected_channel_ids": provisional.expected_channel_ids,
        }
        request_digest = _digest(request)
        owner_ref = self._owner_ref(owner_id)
        with self._lock, self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                existing = conn.execute(
                    "SELECT * FROM delivery_receipts WHERE owner_id=? AND idempotency_key=?",
                    (owner_id, idempotency_key),
                ).fetchone()
                if existing is not None:
                    if str(existing["request_digest"]) != request_digest:
                        raise IdempotencyConflict(
                            "receipt idempotency key is bound to different content"
                        )
                    conn.commit()
                    return self._receipt_from_row(conn, existing)
                receipt_id = f"delivery-{uuid.uuid4().hex}"
                created_at = self._clock().astimezone(UTC).isoformat()
                header = {
                    "schema": DELIVERY_RECEIPT_SCHEMA_V1,
                    "receipt_id": receipt_id,
                    "owner_ref": owner_ref,
                    "idempotency_key": idempotency_key,
                    "ir_id": provisional.ir_id,
                    "ir_digest": provisional.ir_digest,
                    "expected_channel_ids": provisional.expected_channel_ids,
                    "created_at": created_at,
                    "integrity_key_id": self._key_id,
                }
                receipt_mac = _mac(self._key, b"receipt-header-v1", header)
                checkpoint_mac = self._checkpoint_mac(receipt_id, 0, receipt_mac)
                conn.execute(
                    """
                    INSERT INTO delivery_receipts(
                        receipt_id, owner_id, owner_ref, idempotency_key,
                        request_digest, ir_id, ir_digest,
                        expected_channel_ids_json, created_at, integrity_key_id,
                        receipt_mac, event_count, head_event_mac, checkpoint_mac
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        receipt_id,
                        owner_id,
                        owner_ref,
                        idempotency_key,
                        request_digest,
                        provisional.ir_id,
                        provisional.ir_digest,
                        _canonical(provisional.expected_channel_ids),
                        created_at,
                        self._key_id,
                        receipt_mac,
                        0,
                        receipt_mac,
                        checkpoint_mac,
                    ),
                )
                row = conn.execute(
                    "SELECT * FROM delivery_receipts WHERE receipt_id=?",
                    (receipt_id,),
                ).fetchone()
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        assert row is not None
        with self._connection() as conn:
            return self._receipt_from_row(conn, row)

    def append_event(
        self,
        owner_id: str,
        receipt_id: str,
        event: DeliveryEvent,
    ) -> dict[str, Any] | None:
        """Append or idempotently replay one event on an owned receipt."""
        event = DeliveryEvent.model_validate(event.model_dump(mode="json"))
        event_value = event.model_dump(mode="json")
        event_json = _canonical(event_value)
        event_digest = hashlib.sha256(event_json.encode("utf-8")).hexdigest()
        with self._lock, self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                receipt = conn.execute(
                    "SELECT * FROM delivery_receipts WHERE receipt_id=? AND owner_id=?",
                    (receipt_id, owner_id),
                ).fetchone()
                if receipt is None:
                    conn.commit()
                    return None
                expected = set(json.loads(str(receipt["expected_channel_ids_json"])))
                if event.channel_id not in expected:
                    raise UnknownDeliveryChannel("event channel does not resolve in receipt")
                existing = conn.execute(
                    "SELECT * FROM delivery_events "
                    "WHERE receipt_id=? AND (idempotency_key=? OR event_id=?)",
                    (receipt_id, event.idempotency_key, event.event_id),
                ).fetchone()
                if existing is not None:
                    if str(existing["event_digest"]) != event_digest:
                        raise IdempotencyConflict("event identity is bound to different content")
                    conn.commit()
                    return self._receipt_from_row(conn, receipt)
                sequence = int(receipt["event_count"]) + 1
                previous_mac = str(receipt["head_event_mac"])
                received_at = self._clock().astimezone(UTC).isoformat()
                event_mac = _event_mac(
                    self._key,
                    {
                        "receipt_id": receipt_id,
                        "sequence": sequence,
                        "event_json": event_json,
                        "event_digest": event_digest,
                        "previous_mac": previous_mac,
                        "integrity_key_id": self._key_id,
                    },
                    received_at,
                )
                conn.execute(
                    """
                    INSERT INTO delivery_events(
                        receipt_id, sequence, event_id, idempotency_key,
                        event_json, event_digest, previous_mac, event_mac,
                        integrity_key_id, received_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        receipt_id,
                        sequence,
                        event.event_id,
                        event.idempotency_key,
                        event_json,
                        event_digest,
                        previous_mac,
                        event_mac,
                        self._key_id,
                        received_at,
                    ),
                )
                checkpoint_mac = self._checkpoint_mac(receipt_id, sequence, event_mac)
                updated = conn.execute(
                    """
                    UPDATE delivery_receipts
                    SET event_count=?, head_event_mac=?, checkpoint_mac=?
                    WHERE receipt_id=? AND event_count=? AND head_event_mac=?
                    """,
                    (
                        sequence,
                        event_mac,
                        checkpoint_mac,
                        receipt_id,
                        sequence - 1,
                        previous_mac,
                    ),
                )
                if updated.rowcount != 1:
                    raise RuntimeError("delivery receipt chain head changed concurrently")
                refreshed = conn.execute(
                    "SELECT * FROM delivery_receipts WHERE receipt_id=?",
                    (receipt_id,),
                ).fetchone()
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        assert refreshed is not None
        with self._connection() as conn:
            return self._receipt_from_row(conn, refreshed)

    def get_receipt(self, owner_id: str, receipt_id: str) -> dict[str, Any] | None:
        """Return one owned receipt; foreign and absent IDs are indistinguishable."""
        with self._lock, self._connection() as conn:
            row = conn.execute(
                "SELECT * FROM delivery_receipts WHERE receipt_id=? AND owner_id=?",
                (receipt_id, owner_id),
            ).fetchone()
            return self._receipt_from_row(conn, row) if row is not None else None

    def list_receipts(
        self,
        owner_id: str,
        *,
        before_created_at: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        """List newest owned receipts with bounded cursor pagination."""
        if not 1 <= limit <= 200:
            raise ValueError("delivery receipt limit must be between 1 and 200")
        clause = " AND created_at < ?" if before_created_at else ""
        values: list[str | int] = [owner_id]
        if before_created_at:
            values.append(before_created_at)
        values.append(limit)
        with self._lock, self._connection() as conn:
            rows = conn.execute(
                f"SELECT * FROM delivery_receipts WHERE owner_id=?{clause} "  # nosec B608
                "ORDER BY created_at DESC LIMIT ?",
                values,
            ).fetchall()
            return [self._receipt_from_row(conn, row) for row in rows]

    def export_owner(self, owner_id: str) -> list[dict[str, Any]]:
        """Every receipt of ``owner_id``, oldest first, each as :meth:`get_receipt` returns it.

        Access and portability requests use this (since 2026-11-24); the routes page
        through :meth:`list_receipts` instead, at most 200 a page. Each receipt's header,
        event chain and signed head are replayed first, as :meth:`verify_integrity` does,
        in the same read; a receipt that no longer verifies raises
        :class:`DeliveryIntegrityError` instead of being exported or left out. Evidence
        graphs and claim lifecycles follow the same rule.

        Parameters
        ----------
        owner_id : str
            Identifier of the account requesting the export.

        Returns
        -------
        list[dict[str, Any]]
            Exported records belonging to the requested owner.

        Raises
        ------
        DeliveryIntegrityError
            If any of the owner's receipts fails verification.
        """
        with self._lock, self._connection() as conn:
            rows = conn.execute(
                "SELECT * FROM delivery_receipts WHERE owner_id=? ORDER BY created_at, receipt_id",
                (owner_id,),
            ).fetchall()
            exported = []
            for row in rows:
                events = conn.execute(
                    "SELECT * FROM delivery_events WHERE receipt_id=? ORDER BY sequence",
                    (str(row["receipt_id"]),),
                ).fetchall()
                if not self._replay(row, events).valid:
                    raise DeliveryIntegrityError(
                        "a delivery receipt no longer verifies; the export is refused"
                    )
                exported.append(self._receipt_from_row(conn, row))
            return exported

    def verify_integrity(
        self,
        owner_id: str,
        receipt_id: str,
    ) -> DeliveryIntegrity | None:
        """Replay an owned receipt header, event chain and signed head checkpoint."""
        with self._lock, self._connection() as conn:
            receipt = conn.execute(
                "SELECT * FROM delivery_receipts WHERE receipt_id=? AND owner_id=?",
                (receipt_id, owner_id),
            ).fetchone()
            if receipt is None:
                return None
            events = conn.execute(
                "SELECT * FROM delivery_events WHERE receipt_id=? ORDER BY sequence",
                (receipt_id,),
            ).fetchall()
        return self._replay(receipt, events)

    def _replay(self, receipt: sqlite3.Row, events: Sequence[sqlite3.Row]) -> DeliveryIntegrity:
        """Replay one receipt's header MAC, event chain and signed head checkpoint.

        Parameters
        ----------
        receipt : sqlite3.Row
            The ``delivery_receipts`` row.
        events : Sequence[sqlite3.Row]
            Its ``delivery_events`` rows, ordered by ``sequence``.

        Returns
        -------
        DeliveryIntegrity
            ``valid`` only when the header, every event and the checkpoint verify and the
            event count matches the header.
        """
        receipt_id = str(receipt["receipt_id"])
        expected_header = self._header_from_row(receipt)
        expected_receipt_mac = _mac(self._key, b"receipt-header-v1", expected_header)
        if not hmac.compare_digest(str(receipt["receipt_mac"]), expected_receipt_mac):
            return DeliveryIntegrity(False, 0, int(receipt["event_count"]), None, 0)
        previous_mac = expected_receipt_mac
        verified = 0
        for row in events:
            sequence = int(row["sequence"])
            if (
                sequence != verified + 1
                or str(row["integrity_key_id"]) != self._key_id
                or not hmac.compare_digest(str(row["previous_mac"]), previous_mac)
                or hashlib.sha256(str(row["event_json"]).encode()).hexdigest()
                != str(row["event_digest"])
            ):
                return DeliveryIntegrity(
                    False,
                    verified,
                    int(receipt["event_count"]),
                    previous_mac,
                    sequence,
                )
            expected_event_mac = _event_mac(
                self._key,
                {
                    "receipt_id": receipt_id,
                    "sequence": sequence,
                    "event_json": str(row["event_json"]),
                    "event_digest": str(row["event_digest"]),
                    "previous_mac": str(row["previous_mac"]),
                    "integrity_key_id": str(row["integrity_key_id"]),
                },
                None if row["received_at"] is None else str(row["received_at"]),
            )
            if not hmac.compare_digest(str(row["event_mac"]), expected_event_mac):
                return DeliveryIntegrity(
                    False,
                    verified,
                    int(receipt["event_count"]),
                    previous_mac,
                    sequence,
                )
            previous_mac = expected_event_mac
            verified += 1
        expected_checkpoint = self._checkpoint_mac(receipt_id, verified, previous_mac)
        valid = (
            verified == int(receipt["event_count"])
            and hmac.compare_digest(previous_mac, str(receipt["head_event_mac"]))
            and hmac.compare_digest(expected_checkpoint, str(receipt["checkpoint_mac"]))
        )
        return DeliveryIntegrity(
            valid,
            verified,
            int(receipt["event_count"]),
            previous_mac,
            None if valid else verified + 1,
        )

    def _checkpoint_mac(self, receipt_id: str, event_count: int, head_mac: str) -> str:
        return _mac(
            self._key,
            b"receipt-checkpoint-v1",
            {
                "receipt_id": receipt_id,
                "event_count": event_count,
                "head_event_mac": head_mac,
                "integrity_key_id": self._key_id,
            },
        )

    @staticmethod
    def _header_from_row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "schema": DELIVERY_RECEIPT_SCHEMA_V1,
            "receipt_id": str(row["receipt_id"]),
            "owner_ref": str(row["owner_ref"]),
            "idempotency_key": str(row["idempotency_key"]),
            "ir_id": str(row["ir_id"]),
            "ir_digest": str(row["ir_digest"]),
            "expected_channel_ids": json.loads(str(row["expected_channel_ids_json"])),
            "created_at": str(row["created_at"]),
            "integrity_key_id": str(row["integrity_key_id"]),
        }

    def _receipt_from_row(
        self,
        conn: sqlite3.Connection,
        row: sqlite3.Row,
    ) -> dict[str, Any]:
        event_rows = conn.execute(
            "SELECT * FROM delivery_events WHERE receipt_id=? ORDER BY sequence",
            (str(row["receipt_id"]),),
        ).fetchall()
        events: list[dict[str, Any]] = []
        models: list[DeliveryEvent] = []
        for event_row in event_rows:
            value = json.loads(str(event_row["event_json"]))
            model = DeliveryEvent.model_validate(value)
            models.append(model)
            events.append(
                {
                    **value,
                    "sequence": int(event_row["sequence"]),
                    "previous_mac": str(event_row["previous_mac"]),
                    "event_mac": str(event_row["event_mac"]),
                    "integrity_key_id": str(event_row["integrity_key_id"]),
                    "received_at": (
                        None if event_row["received_at"] is None else str(event_row["received_at"])
                    ),
                }
            )
        expected = list(json.loads(str(row["expected_channel_ids_json"])))
        return {
            **self._header_from_row(row),
            "event_count": int(row["event_count"]),
            "head_event_mac": str(row["head_event_mac"]),
            "checkpoint_mac": str(row["checkpoint_mac"]),
            "events": events,
            "reconciliation": _reconcile(expected, models),
        }


def _reconcile(
    expected_channel_ids: Sequence[str],
    events: Sequence[DeliveryEvent],
) -> dict[str, Any]:
    summaries: list[dict[str, Any]] = []
    complete = True
    for channel_id in expected_channel_ids:
        channel_events = [event for event in events if event.channel_id == channel_id]
        observed = [
            event
            for event in channel_events
            if event.availability is EvidenceAvailability.OBSERVED
            and event.checkpoint in _LIFECYCLE
        ]
        declared = [
            event for event in channel_events if event.availability is EvidenceAvailability.DECLARED
        ]
        unavailable = sorted(
            {
                event.checkpoint.value
                for event in channel_events
                if event.availability is EvidenceAvailability.UNAVAILABLE
            }
        )
        incidents = {
            checkpoint.value: any(event.checkpoint is checkpoint for event in channel_events)
            for checkpoint in (
                DeliveryCheckpoint.DROPPED,
                DeliveryCheckpoint.CLIPPED,
                DeliveryCheckpoint.DELAYED,
            )
        }
        latest_observed = (
            max(observed, key=lambda event: _LIFECYCLE[event.checkpoint]) if observed else None
        )
        latest_declared = declared[-1] if declared else None
        delivered = any(
            event.checkpoint in _DELIVERY_EVIDENCE
            and event.availability is EvidenceAvailability.OBSERVED
            for event in channel_events
        )
        channel_complete = delivered and not unavailable and not incidents["dropped"]
        complete = complete and channel_complete
        summaries.append(
            {
                "channel_id": channel_id,
                "latest_observed_checkpoint": (
                    latest_observed.checkpoint.value if latest_observed else None
                ),
                "latest_declared_checkpoint": (
                    latest_declared.checkpoint.value if latest_declared else None
                ),
                "delivered_observed": delivered,
                "stopped_observed": any(
                    event.checkpoint is DeliveryCheckpoint.STOPPED
                    and event.availability is EvidenceAvailability.OBSERVED
                    for event in channel_events
                ),
                "incidents": incidents,
                "unavailable_checkpoints": unavailable,
                "latest_clock_alignment": (
                    latest_observed.clock_alignment.model_dump(mode="json")
                    if latest_observed
                    else None
                ),
                "complete": channel_complete,
            }
        )
    return {"status": "complete" if complete else "partial", "channels": summaries}


__all__ = [
    "DeliveryIntegrity",
    "DeliveryIntegrityError",
    "DeliveryReceiptStore",
    "IdempotencyConflict",
    "UnknownDeliveryChannel",
    "derive_delivery_integrity_key",
]
