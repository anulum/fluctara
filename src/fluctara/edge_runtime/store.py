# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Encrypted Edge Runtime Store
"""Bounded SQLite custody with AES-GCM values and a tamper-evident event chain."""

from __future__ import annotations

import json
import re
import sqlite3
import uuid
from collections.abc import Iterable, Iterator
from contextlib import contextmanager, suppress
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fluctara.edge_runtime.codec import (
    EdgeCodecError,
    canonical_json,
    open_json,
    require_edge_key,
    seal_json,
    sha256_hex,
)
from fluctara.edge_runtime.contracts import EdgePackageUpdate, RuntimeEventKind, aware_utc
from fluctara.edge_runtime.storage_records import (
    event_aad,
    event_aad_from_header,
    event_digest,
    event_header_from_row,
    package_aad,
)
from fluctara.edge_runtime.sync_contracts import EdgeEventHeader
from fluctara.platform.sqlite_paths import close_with_owner

MAX_PENDING_EVENTS = 4_096
_ZERO_DIGEST = "0" * 64
_IDENTIFIER_RE = re.compile(r"^[a-z0-9][a-z0-9._:/+-]{0,127}$")
_DIGEST_RE = re.compile(r"^[0-9a-f]{64}$")


class EdgeStoreError(RuntimeError):
    """Encrypted edge state is invalid, corrupt, or outside a resource bound."""


@dataclass(frozen=True, slots=True)
class StoredEdgeEvent:
    """Authenticated event header and its decrypted, non-raw payload."""

    header: EdgeEventHeader
    payload: dict[str, Any]


def _validated_header(row: sqlite3.Row) -> EdgeEventHeader:
    """Validate one SQLite event row header and boolean custody flags."""

    if row["acknowledged"] not in (0, 1) or row["payload_deleted"] not in (0, 1):
        raise EdgeStoreError("edge event state flags are invalid")
    try:
        return event_header_from_row(row)
    except ValueError as exc:
        raise EdgeStoreError("edge event header is invalid") from exc


class EdgeRuntimeStore:
    """Own one encrypted local runtime database and verify it on every open.

    The Fluctara server never opens this file. The host process that constructs
    the store owns its deletion; it is outside the server erasure registry.
    """

    def __init__(
        self,
        path: str | Path,
        key: bytes,
        runtime_id: str,
        *,
        max_pending_events: int = MAX_PENDING_EVENTS,
    ) -> None:
        """Validate custody inputs, open the local SQLite database, and verify integrity."""

        if (
            isinstance(max_pending_events, bool)
            or not 1 <= max_pending_events <= MAX_PENDING_EVENTS
        ):
            raise EdgeStoreError("pending-event ceiling is outside the supported bound")
        if not isinstance(runtime_id, str) or not _IDENTIFIER_RE.fullmatch(runtime_id):
            raise EdgeStoreError("runtime identifier is invalid")
        self._key = require_edge_key(key)
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.runtime_id = runtime_id
        self.max_pending_events = max_pending_events
        self._db = sqlite3.connect(self.path)
        self._db.row_factory = sqlite3.Row
        try:
            self._initialize()
            self.verify_integrity()
        except Exception:
            self._db.close()
            raise
        close_with_owner(self, self._db)

    def __enter__(self) -> EdgeRuntimeStore:
        """Return this store handle for context-managed custody operations."""

        return self

    def __exit__(self, *_args: object) -> None:
        """Close the local database handle when exiting the context manager."""

        self.close()

    def close(self) -> None:
        """Close the local database handle."""

        self._db.close()

    def _initialize(self) -> None:
        """Create schema tables, bind runtime ownership, and restrict file permissions."""

        self._db.executescript(
            """
            PRAGMA journal_mode=WAL;
            PRAGMA foreign_keys=ON;
            CREATE TABLE IF NOT EXISTS metadata(key TEXT PRIMARY KEY, value BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS packages(
                release_sequence INTEGER PRIMARY KEY, update_sha256 TEXT UNIQUE NOT NULL,
                nonce BLOB NOT NULL, ciphertext BLOB NOT NULL);
            CREATE TABLE IF NOT EXISTS events(
                sequence INTEGER PRIMARY KEY, event_id TEXT UNIQUE NOT NULL, kind TEXT NOT NULL,
                created_at TEXT NOT NULL, payload_sha256 TEXT NOT NULL,
                previous_event_sha256 TEXT, event_sha256 TEXT UNIQUE NOT NULL,
                nonce BLOB, ciphertext BLOB, acknowledged INTEGER NOT NULL DEFAULT 0,
                payload_deleted INTEGER NOT NULL DEFAULT 0);
            """
        )
        row = self._db.execute("SELECT value FROM metadata WHERE key = 'runtime_id'").fetchone()
        if row is None:
            nonce, ciphertext, _ = seal_json(
                self._key, self.runtime_id.encode(), {"runtime_id": self.runtime_id}
            )
            with self._db:
                self._db.executemany(
                    "INSERT INTO metadata(key, value) VALUES (?, ?)",
                    (
                        ("runtime_id", self.runtime_id),
                        ("key_nonce", nonce),
                        ("key_check", ciphertext),
                    ),
                )
        elif row["value"] != self.runtime_id:
            raise EdgeStoreError("database belongs to a different edge runtime")
        self._secure_files()

    def _secure_files(self) -> None:
        """Restrict owner-only permissions on the database and WAL sidecars."""

        for candidate in (self.path, Path(f"{self.path}-wal"), Path(f"{self.path}-shm")):
            with suppress(FileNotFoundError):
                candidate.chmod(0o600)

    @contextmanager
    def _write_transaction(self) -> Iterator[None]:
        """Serialise a complete read-check-write transition across processes."""

        try:
            self._db.execute("BEGIN IMMEDIATE")
            yield
        except Exception:
            self._db.rollback()
            raise
        else:
            self._db.commit()

    def install_package(self, update: EdgePackageUpdate) -> bool:
        """Persist an update, returning whether local custody changed."""

        try:
            with self._write_transaction():
                current = self.current_package()
                if current is not None:
                    if update.update_sha256 == current.update_sha256:
                        return False
                    if update.release_sequence != current.release_sequence + 1:
                        raise EdgeStoreError("package update sequence is not monotonic")
                    if update.previous_package_sha256 != current.package.package_sha256:
                        raise EdgeStoreError(
                            "package update predecessor does not match current custody"
                        )
                elif update.release_sequence != 1:
                    raise EdgeStoreError("first installed package must have release sequence one")
                aad = package_aad(update.release_sequence, update.update_sha256)
                nonce, ciphertext, _ = seal_json(
                    self._key,
                    aad,
                    update.model_dump(mode="json", by_alias=True),
                )
                self._db.execute(
                    "INSERT INTO packages VALUES (?, ?, ?, ?)",
                    (update.release_sequence, update.update_sha256, nonce, ciphertext),
                )
        except sqlite3.IntegrityError as exc:
            raise EdgeStoreError("package update conflicts with local custody") from exc
        self._secure_files()
        return True

    def current_package(self) -> EdgePackageUpdate | None:
        """Return the newest authenticated package update."""

        row = self._db.execute(
            "SELECT * FROM packages ORDER BY release_sequence DESC LIMIT 1"
        ).fetchone()
        if row is None:
            return None
        return self._open_package(row)

    def _open_package(self, row: sqlite3.Row) -> EdgePackageUpdate:
        """Authenticate, decrypt, and metadata-check one stored package row."""

        nonce = row["nonce"]
        ciphertext = row["ciphertext"]
        if not isinstance(nonce, bytes) or not isinstance(ciphertext, bytes):
            raise EdgeStoreError("stored package authentication failed")
        try:
            value = open_json(
                self._key,
                package_aad(row["release_sequence"], row["update_sha256"]),
                nonce,
                ciphertext,
            )
            update = EdgePackageUpdate.model_validate(value)
        except (EdgeCodecError, ValueError) as exc:
            raise EdgeStoreError("stored package authentication failed") from exc
        if (
            update.release_sequence != row["release_sequence"]
            or update.update_sha256 != row["update_sha256"]
        ):
            raise EdgeStoreError("stored package metadata does not match encrypted record")
        return update

    def append_event(
        self,
        kind: RuntimeEventKind,
        payload: dict[str, Any],
        *,
        created_at: datetime | None = None,
    ) -> StoredEdgeEvent:
        """Encrypt and append one bounded derived event."""

        timestamp = aware_utc(created_at or datetime.now(UTC), "created_at")
        with self._write_transaction():
            event = self._append_event_locked(kind, payload, timestamp)
        self._secure_files()
        return event

    def pending_events(
        self, kinds: Iterable[RuntimeEventKind], limit: int
    ) -> tuple[StoredEdgeEvent, ...]:
        """Return ascending authenticated pending events in an allowed scope."""

        if isinstance(limit, bool):
            raise EdgeStoreError("pending-event limit must be an integer")
        allowed = tuple(kind.value for kind in kinds)
        if not allowed or limit < 1:
            return ()
        rows = self._db.execute(
            "SELECT * FROM events WHERE acknowledged = 0 AND payload_deleted = 0 "
            "AND kind IN (SELECT value FROM json_each(?)) ORDER BY sequence LIMIT ?",
            (json.dumps(allowed), limit),
        ).fetchall()
        return tuple(self._open_event(row) for row in rows)

    def acknowledge(self, event_ids: Iterable[str]) -> None:
        """Mark exactly the named pending events acknowledged."""

        identifiers = tuple(event_ids)
        with self._write_transaction():
            rows = self._rows_for_ids(identifiers)
            if len(rows) != len(identifiers) or any(row["acknowledged"] for row in rows):
                raise EdgeStoreError("acknowledgement does not match pending local events")
            self._db.executemany(
                "UPDATE events SET acknowledged = 1 WHERE event_id = ?",
                ((event_id,) for event_id in identifiers),
            )

    def delete_acknowledged_payloads(self, event_ids: Iterable[str]) -> int:
        """Redact ciphertext only after acknowledgement, retaining value-free receipts."""

        identifiers = tuple(event_ids)
        with self._write_transaction():
            rows = self._rows_for_ids(identifiers)
            if len(rows) != len(identifiers) or any(not row["acknowledged"] for row in rows):
                raise EdgeStoreError("only acknowledged payloads may be deleted")
            deleted = sum(not row["payload_deleted"] for row in rows)
            self._db.executemany(
                "UPDATE events SET nonce = NULL, ciphertext = NULL, payload_deleted = 1 "
                "WHERE event_id = ?",
                ((event_id,) for event_id in identifiers),
            )
        return deleted

    def redact_with_deletion_receipt(
        self,
        event_ids: Iterable[str],
        receipt_sha256: str,
    ) -> int:
        """Atomically redact acknowledged values and append their receipt event."""

        if not isinstance(receipt_sha256, str) or not _DIGEST_RE.fullmatch(receipt_sha256):
            raise EdgeStoreError("deletion receipt must be a lowercase SHA-256 digest")
        identifiers = tuple(event_ids)
        with self._write_transaction():
            rows = self._rows_for_ids(identifiers)
            if len(rows) != len(identifiers) or any(not row["acknowledged"] for row in rows):
                raise EdgeStoreError("only acknowledged payloads may be deleted")
            deleted = sum(not row["payload_deleted"] for row in rows)
            self._db.executemany(
                "UPDATE events SET nonce = NULL, ciphertext = NULL, payload_deleted = 1 "
                "WHERE event_id = ?",
                ((event_id,) for event_id in identifiers),
            )
            self._append_event_locked(
                RuntimeEventKind.PAYLOADS_DELETED,
                {"deletion_receipt": receipt_sha256, "deleted_payloads": deleted},
                datetime.now(UTC),
            )
        self._secure_files()
        return deleted

    def counts(self) -> tuple[int, int, int, str | None]:
        """Return pending, acknowledged, deleted and current chain head counts."""

        row = self._db.execute(
            "SELECT SUM(acknowledged = 0), SUM(acknowledged = 1), "
            "SUM(payload_deleted = 1), MAX(sequence) FROM events"
        ).fetchone()
        head = None
        if row[3] is not None:
            head = self._db.execute(
                "SELECT event_sha256 FROM events WHERE sequence = ?", (row[3],)
            ).fetchone()[0]
        return int(row[0] or 0), int(row[1] or 0), int(row[2] or 0), head

    def verify_integrity(self) -> None:
        """Authenticate the runtime key, packages, event chain, and live payloads."""

        metadata = dict(self._db.execute("SELECT key, value FROM metadata").fetchall())
        key_nonce = metadata.get("key_nonce")
        key_check = metadata.get("key_check")
        if not isinstance(key_nonce, bytes) or not isinstance(key_check, bytes):
            raise EdgeStoreError("edge database key authentication failed")
        try:
            check = open_json(self._key, self.runtime_id.encode(), key_nonce, key_check)
        except EdgeCodecError as exc:
            raise EdgeStoreError("edge database key authentication failed") from exc
        if check != {"runtime_id": self.runtime_id}:
            raise EdgeStoreError("edge database key check is invalid")
        self._verify_package_chain()
        self._verify_event_chain()

    def _verify_package_chain(self) -> None:
        """Authenticate every installed package row and its monotonic predecessor chain."""

        previous_package_sha: str | None = None
        for expected_release, package_row in enumerate(
            self._db.execute("SELECT * FROM packages ORDER BY release_sequence"),
            start=1,
        ):
            update = self._open_package(package_row)
            if (
                update.release_sequence != expected_release
                or update.previous_package_sha256 != previous_package_sha
            ):
                raise EdgeStoreError("stored package chain is invalid")
            previous_package_sha = update.package.package_sha256

    def _verify_event_chain(self) -> None:
        """Authenticate every event header, contiguous hash link, ciphertext, and tombstone."""

        previous: str | None = None
        for expected_sequence, row in enumerate(
            self._db.execute("SELECT * FROM events ORDER BY sequence"),
            start=1,
        ):
            header = _validated_header(row)
            expected = event_digest(
                header.event_id,
                header.sequence,
                header.kind,
                header.created_at,
                header.payload_sha256,
                previous,
            )
            if (
                header.sequence != expected_sequence
                or header.previous_event_sha256 != previous
                or header.event_sha256 != expected
            ):
                raise EdgeStoreError("edge event hash chain is invalid")
            if header.payload_deleted:
                if not header.acknowledged:
                    raise EdgeStoreError("unacknowledged edge event cannot delete payload")
                if row["nonce"] is not None or row["ciphertext"] is not None:
                    raise EdgeStoreError("deleted edge payload retains ciphertext")
            else:
                self._open_event_payload(row, header)
            previous = header.event_sha256

    def _open_event(self, row: sqlite3.Row) -> StoredEdgeEvent:
        """Validate the header and decrypt one live SQLite event row."""

        header = _validated_header(row)
        return self._open_event_payload(row, header)

    def _open_event_payload(
        self,
        row: sqlite3.Row,
        header: EdgeEventHeader,
    ) -> StoredEdgeEvent:
        """Decrypt and digest-check the ciphertext bound to one validated header."""

        nonce = row["nonce"]
        ciphertext = row["ciphertext"]
        if not isinstance(nonce, bytes) or not isinstance(ciphertext, bytes):
            raise EdgeStoreError("stored edge event authentication failed")
        try:
            payload = open_json(
                self._key,
                event_aad_from_header(header),
                nonce,
                ciphertext,
            )
        except EdgeCodecError as exc:
            raise EdgeStoreError("stored edge event authentication failed") from exc
        if (
            not isinstance(payload, dict)
            or sha256_hex(canonical_json(payload)) != header.payload_sha256
        ):
            raise EdgeStoreError("stored edge event payload digest is invalid")
        return StoredEdgeEvent(header, payload)

    def _append_event_locked(
        self,
        kind: RuntimeEventKind,
        payload: dict[str, Any],
        timestamp: datetime,
    ) -> StoredEdgeEvent:
        """Seal and insert one event inside an active immediate write transaction."""

        pending = self._db.execute("SELECT COUNT(*) FROM events WHERE acknowledged = 0").fetchone()[
            0
        ]
        if pending >= self.max_pending_events:
            raise EdgeStoreError("encrypted event queue reached its pending-event ceiling")
        tail = self._db.execute(
            "SELECT sequence, event_sha256 FROM events ORDER BY sequence DESC LIMIT 1"
        ).fetchone()
        sequence = 1 if tail is None else tail["sequence"] + 1
        previous = None if tail is None else tail["event_sha256"]
        event_id = f"evt-{uuid.uuid4().hex}"
        payload_sha = sha256_hex(canonical_json(payload))
        event_sha = event_digest(event_id, sequence, kind, timestamp, payload_sha, previous)
        aad = event_aad(
            event_id,
            sequence,
            kind,
            timestamp,
            payload_sha,
            previous,
            event_sha,
        )
        nonce, ciphertext, _ = seal_json(self._key, aad, payload)
        self._db.execute(
            "INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, 0)",
            (
                sequence,
                event_id,
                kind,
                timestamp.isoformat(),
                payload_sha,
                previous,
                event_sha,
                nonce,
                ciphertext,
            ),
        )
        return StoredEdgeEvent(
            EdgeEventHeader(
                event_id=event_id,
                sequence=sequence,
                kind=kind,
                created_at=timestamp,
                payload_sha256=payload_sha,
                previous_event_sha256=previous,
                event_sha256=event_sha,
            ),
            payload,
        )

    def _rows_for_ids(self, event_ids: tuple[str, ...]) -> list[sqlite3.Row]:
        """Load rows for a non-empty, duplicate-free tuple of event identifiers."""

        if not event_ids or len(set(event_ids)) != len(event_ids):
            raise EdgeStoreError("event identifiers must be non-empty and unique")
        return self._db.execute(
            "SELECT * FROM events WHERE event_id IN (SELECT value FROM json_each(?))",
            (json.dumps(event_ids),),
        ).fetchall()


__all__ = ["EdgeRuntimeStore", "EdgeStoreError", "StoredEdgeEvent"]
