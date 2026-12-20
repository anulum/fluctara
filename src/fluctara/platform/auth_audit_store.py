# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Authentication audit store
"""Persistent, privacy-bounded authentication security events.

Events are appended to the auth database and linked by an HMAC-SHA256 chain.
The chain makes insertion, reordering, field mutation, and deletion within the
chain detectable when an operator verifies the log with the application secret.
Detecting truncation of the newest records additionally requires an operator to
checkpoint the latest event MAC outside this database. Raw email addresses,
source addresses, and user-agent strings are never persisted; stable
domain-separated HMAC fingerprints retain only the correlation needed for
account and first-seen-client investigations.

The store deliberately exposes no update operation. Retention or archival must
be implemented as a separately authorised, chain-aware operation rather than a
silent row deletion that would erase forensic history.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import sqlite3
import threading
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fluctara.platform.sqlite_paths import close_with_owner, ensure_sqlite_parent
from fluctara.refusals import RequestRefusal

_GENESIS_MAC = "0" * 64
_EVENT_TYPE_RE = re.compile(r"[a-z][a-z0-9_]{2,63}\Z")
_METADATA_KEY_RE = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")
_OUTCOMES = frozenset({"accepted", "challenge", "denied", "failure", "locked", "success"})
_FORBIDDEN_METADATA_FRAGMENTS = (
    "authorization",
    "code",
    "cookie",
    "credential",
    "password",
    "secret",
    "token",
)
_MAX_METADATA_ITEMS = 16
_MAX_METADATA_STRING = 256

_CREATE_EVENTS = """
CREATE TABLE IF NOT EXISTS auth_audit_events (
    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT NOT NULL UNIQUE,
    occurred_at TEXT NOT NULL,
    event_type TEXT NOT NULL,
    outcome TEXT NOT NULL,
    user_id TEXT,
    subject_hash TEXT,
    client_hash TEXT,
    request_id TEXT,
    metadata_json TEXT NOT NULL,
    previous_mac TEXT NOT NULL,
    event_mac TEXT NOT NULL,
    integrity_key_id TEXT NOT NULL
)
"""

_CREATE_INDEXES = (
    "CREATE INDEX IF NOT EXISTS idx_auth_audit_user_sequence "
    "ON auth_audit_events(user_id, sequence DESC)",
    "CREATE INDEX IF NOT EXISTS idx_auth_audit_type_sequence "
    "ON auth_audit_events(event_type, sequence DESC)",
    "CREATE INDEX IF NOT EXISTS idx_auth_audit_client "
    "ON auth_audit_events(user_id, client_hash, event_type, outcome)",
)


_EVENT_TYPE_RULE = (
    "invalid auth audit event type: it must be 3 to 64 lowercase letters, digits or "
    "underscores, starting with a letter"
)
"""Fixed refusal for a malformed queried event type; it never echoes the caller's value."""


class AuthAuditConfigurationError(RuntimeError):
    """The audit integrity key or store configuration is unsafe."""


@dataclass(frozen=True)
class AuthAuditEvent:
    """One immutable authentication security event.

    Attributes
    ----------
    sequence : int
        Monotonic database sequence used for stable pagination and chaining.
    event_id : str
        Globally unique event identifier.
    occurred_at : str
        UTC ISO-8601 timestamp.
    event_type : str
        Stable machine-readable event name.
    outcome : str
        One of the bounded audit outcomes.
    user_id : str | None
        Known application user identifier, if authentication resolved one.
    subject_hash : str | None
        Pseudonymous account-input fingerprint, never the raw email address.
    client_hash : str | None
        Pseudonymous source/user-agent correlation fingerprint.
    request_id : str | None
        Request correlation identifier from the observability middleware.
    metadata : dict[str, bool | int | str]
        Bounded non-secret event attributes.
    previous_mac : str
        Integrity MAC of the preceding event, or the genesis marker.
    event_mac : str
        HMAC-SHA256 over this record and ``previous_mac``.
    integrity_key_id : str
        Non-secret identifier of the key used to authenticate this record.
    """

    sequence: int
    event_id: str
    occurred_at: str
    event_type: str
    outcome: str
    user_id: str | None
    subject_hash: str | None
    client_hash: str | None
    request_id: str | None
    metadata: dict[str, bool | int | str]
    previous_mac: str
    event_mac: str
    integrity_key_id: str

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-compatible representation for operator responses."""
        return asdict(self)


@dataclass(frozen=True)
class AuthAuditIntegrity:
    """Result of verifying the persisted audit chain in sequence order."""

    valid: bool
    verified_events: int
    first_invalid_sequence: int | None = None
    head_sequence: int | None = None
    head_event_mac: str | None = None


def derive_auth_audit_key(auth_secret: str) -> bytes:
    """Derive a domain-separated audit-integrity key from the auth secret.

    Parameters
    ----------
    auth_secret : str
        Production auth secret. Its literal value is never persisted.

    Returns
    -------
    bytes
        A 32-byte HMAC key dedicated to audit integrity and fingerprints.

    Raises
    ------
    AuthAuditConfigurationError
        If the supplied secret is empty.
    """
    if not auth_secret:
        raise AuthAuditConfigurationError("auth audit integrity requires a non-empty auth secret")
    return hmac.new(
        auth_secret.encode("utf-8"),
        b"fluctara-auth-audit-integrity-v1",
        hashlib.sha256,
    ).digest()


def _key_id(key: bytes) -> str:
    return hashlib.sha256(b"fluctara-auth-audit-key-id-v1\0" + key).hexdigest()[:16]


def _validate_metadata(
    metadata: Mapping[str, bool | int | str] | None,
) -> tuple[dict[str, bool | int | str], str]:
    values = dict(metadata or {})
    if len(values) > _MAX_METADATA_ITEMS:
        raise ValueError(f"auth audit metadata supports at most {_MAX_METADATA_ITEMS} items")
    for key, value in values.items():
        lowered = key.lower()
        if _METADATA_KEY_RE.fullmatch(key) is None:
            raise ValueError(f"invalid auth audit metadata key: {key!r}")
        if any(fragment in lowered for fragment in _FORBIDDEN_METADATA_FRAGMENTS):
            raise ValueError(f"secret-bearing auth audit metadata key is forbidden: {key!r}")
        if isinstance(value, str):
            if len(value) > _MAX_METADATA_STRING:
                raise ValueError(f"auth audit metadata value for {key!r} is too long")
        elif not isinstance(value, (bool, int)):
            raise TypeError("auth audit metadata values must be strings, integers, or booleans")
    ordered = dict(sorted(values.items()))
    return ordered, json.dumps(ordered, sort_keys=True, separators=(",", ":"))


def _canonical_record(
    *,
    sequence: int,
    event_id: str,
    occurred_at: str,
    event_type: str,
    outcome: str,
    user_id: str | None,
    subject_hash: str | None,
    client_hash: str | None,
    request_id: str | None,
    metadata_json: str,
    previous_mac: str,
    integrity_key_id: str,
) -> bytes:
    record = {
        "client_hash": client_hash,
        "event_id": event_id,
        "event_type": event_type,
        "integrity_key_id": integrity_key_id,
        "metadata_json": metadata_json,
        "occurred_at": occurred_at,
        "outcome": outcome,
        "previous_mac": previous_mac,
        "request_id": request_id,
        "sequence": sequence,
        "subject_hash": subject_hash,
        "user_id": user_id,
    }
    return json.dumps(record, sort_keys=True, separators=(",", ":")).encode("utf-8")


class AuthAuditStore:
    """SQLite-backed append-only authentication audit event stream."""

    def __init__(
        self,
        db_path: str | Path,
        integrity_key: bytes,
        *,
        verification_keys: Mapping[str, bytes] | None = None,
    ) -> None:
        """Open the audit log at ``db_path``, chaining new entries with ``integrity_key``.

        ``verification_keys`` are older keys, by id, that still verify earlier entries. Raises
        ``AuthAuditConfigurationError`` for an integrity or verification key under 32 bytes.
        """
        if len(integrity_key) < 32:
            raise AuthAuditConfigurationError("auth audit integrity key must be at least 32 bytes")
        self._db_path = str(db_path)
        self._in_memory = self._db_path == ":memory:"
        self._integrity_key = bytes(integrity_key)
        self._integrity_key_id = _key_id(self._integrity_key)
        keys = dict(verification_keys or {})
        keys[self._integrity_key_id] = self._integrity_key
        if any(len(key) < 32 for key in keys.values()):
            raise AuthAuditConfigurationError(
                "auth audit verification keys must be at least 32 bytes"
            )
        self._verification_keys = keys
        self._lock = threading.RLock()
        ensure_sqlite_parent(self._db_path)
        self._shared: sqlite3.Connection | None = None
        if self._in_memory:
            self._shared = sqlite3.connect(":memory:", check_same_thread=False)
            close_with_owner(self, self._shared)
            self._configure(self._shared)
        with self._connection() as conn:
            conn.execute(_CREATE_EVENTS)
            for statement in _CREATE_INDEXES:
                conn.execute(statement)
            conn.commit()

    @staticmethod
    def _configure(conn: sqlite3.Connection) -> None:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000")

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        if self._shared is not None:
            yield self._shared
            return
        conn = sqlite3.connect(self._db_path, timeout=5.0)
        self._configure(conn)
        try:
            yield conn
        finally:
            conn.close()

    def close(self) -> None:
        """Close the shared in-memory connection; a file-backed store holds none open."""
        if self._shared is not None:
            self._shared.close()

    def _fingerprint(self, label: bytes, *parts: str) -> str:
        payload = b"\0".join(part.strip().encode("utf-8") for part in parts)
        return hmac.new(self._integrity_key, label + b"\0" + payload, hashlib.sha256).hexdigest()

    def subject_fingerprint(self, subject: str) -> str:
        """Return a stable pseudonymous account-input fingerprint."""
        if not subject.strip():
            raise ValueError("auth audit subject must not be empty")
        return self._fingerprint(b"subject-v1", subject.casefold())

    def client_fingerprint(self, source_ip: str | None, user_agent: str | None) -> str | None:
        """Return a client-context fingerprint without storing raw inputs."""
        if not source_ip and not user_agent:
            return None
        return self._fingerprint(b"client-v1", source_ip or "unknown", user_agent or "unknown")

    @staticmethod
    def _validate_event_fields(
        event_type: str,
        outcome: str,
        user_id: str | None,
        request_id: str | None,
    ) -> None:
        if _EVENT_TYPE_RE.fullmatch(event_type) is None:
            raise ValueError(f"invalid auth audit event type: {event_type!r}")
        if outcome not in _OUTCOMES:
            raise ValueError(f"invalid auth audit outcome: {outcome!r}")
        if user_id is not None and (not user_id or len(user_id) > 128):
            raise ValueError("auth audit user_id must contain 1-128 characters")
        if request_id is not None and (not request_id or len(request_id) > 128):
            raise ValueError("auth audit request_id must contain 1-128 characters")

    def _append_locked(
        self,
        conn: sqlite3.Connection,
        *,
        event_type: str,
        outcome: str,
        user_id: str | None,
        subject_hash: str | None,
        client_hash: str | None,
        request_id: str | None,
        metadata: Mapping[str, bool | int | str] | None,
    ) -> AuthAuditEvent:
        self._validate_event_fields(event_type, outcome, user_id, request_id)
        metadata_values, metadata_json = _validate_metadata(metadata)
        previous_row = conn.execute(
            "SELECT sequence, event_mac FROM auth_audit_events ORDER BY sequence DESC LIMIT 1"
        ).fetchone()
        event_count = int(conn.execute("SELECT COUNT(*) FROM auth_audit_events").fetchone()[0])
        if previous_row is not None and int(previous_row["sequence"]) != event_count:
            raise RuntimeError("auth audit sequence is not positive and contiguous")
        previous_mac = str(previous_row["event_mac"]) if previous_row else _GENESIS_MAC
        sequence = event_count + 1
        event_id = uuid.uuid4().hex
        occurred_at = datetime.now(UTC).isoformat()
        canonical = _canonical_record(
            sequence=sequence,
            event_id=event_id,
            occurred_at=occurred_at,
            event_type=event_type,
            outcome=outcome,
            user_id=user_id,
            subject_hash=subject_hash,
            client_hash=client_hash,
            request_id=request_id,
            metadata_json=metadata_json,
            previous_mac=previous_mac,
            integrity_key_id=self._integrity_key_id,
        )
        event_mac = hmac.new(self._integrity_key, canonical, hashlib.sha256).hexdigest()
        conn.execute(
            """
            INSERT INTO auth_audit_events (
                sequence, event_id, occurred_at, event_type, outcome, user_id,
                subject_hash, client_hash, request_id, metadata_json,
                previous_mac, event_mac, integrity_key_id
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                sequence,
                event_id,
                occurred_at,
                event_type,
                outcome,
                user_id,
                subject_hash,
                client_hash,
                request_id,
                metadata_json,
                previous_mac,
                event_mac,
                self._integrity_key_id,
            ),
        )
        return AuthAuditEvent(
            sequence=sequence,
            event_id=event_id,
            occurred_at=occurred_at,
            event_type=event_type,
            outcome=outcome,
            user_id=user_id,
            subject_hash=subject_hash,
            client_hash=client_hash,
            request_id=request_id,
            metadata=metadata_values,
            previous_mac=previous_mac,
            event_mac=event_mac,
            integrity_key_id=self._integrity_key_id,
        )

    def append_in_tx(
        self,
        conn: sqlite3.Connection,
        event_type: str,
        outcome: str,
        *,
        user_id: str | None = None,
        subject: str | None = None,
        source_ip: str | None = None,
        user_agent: str | None = None,
        request_id: str | None = None,
        metadata: Mapping[str, bool | int | str] | None = None,
    ) -> AuthAuditEvent:
        """Append one chained audit event inside a caller's already-open SQLite transaction.

        Does not commit ``conn`` so the caller's factor mutation, session revocation,
        security-notice outbox row, and audit entry commit or roll back atomically.
        """
        subject_hash = self.subject_fingerprint(subject) if subject else None
        client_hash = self.client_fingerprint(source_ip, user_agent)
        with self._lock:
            return self._append_locked(
                conn,
                event_type=event_type,
                outcome=outcome,
                user_id=user_id,
                subject_hash=subject_hash,
                client_hash=client_hash,
                request_id=request_id,
                metadata=metadata,
            )

    def append(
        self,
        event_type: str,
        outcome: str,
        *,
        user_id: str | None = None,
        subject: str | None = None,
        source_ip: str | None = None,
        user_agent: str | None = None,
        request_id: str | None = None,
        metadata: Mapping[str, bool | int | str] | None = None,
    ) -> AuthAuditEvent:
        """Append and return one authenticated event record.

        Raw ``subject``, ``source_ip``, and ``user_agent`` values are converted
        to HMAC fingerprints before the SQL insert and never written to disk.
        """
        subject_hash = self.subject_fingerprint(subject) if subject is not None else None
        client_hash = self.client_fingerprint(source_ip, user_agent)
        with self._lock, self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                event = self._append_locked(
                    conn,
                    event_type=event_type,
                    outcome=outcome,
                    user_id=user_id,
                    subject_hash=subject_hash,
                    client_hash=client_hash,
                    request_id=request_id,
                    metadata=metadata,
                )
                conn.commit()
                return event
            except Exception:
                conn.rollback()
                raise

    def record_login_success(
        self,
        *,
        user_id: str,
        subject: str,
        source_ip: str | None,
        user_agent: str | None,
        request_id: str | None,
        mfa_satisfied: bool,
    ) -> tuple[AuthAuditEvent, ...]:
        """Atomically record login and a first-seen source/user-agent fingerprint."""
        subject_hash = self.subject_fingerprint(subject)
        client_hash = self.client_fingerprint(source_ip, user_agent)
        with self._lock, self._connection() as conn:
            conn.execute("BEGIN IMMEDIATE")
            try:
                known_client = (
                    client_hash is None
                    or conn.execute(
                        """
                    SELECT 1 FROM auth_audit_events
                    WHERE user_id = ? AND client_hash = ?
                      AND event_type = 'login_succeeded' AND outcome = 'success'
                    LIMIT 1
                    """,
                        (user_id, client_hash),
                    ).fetchone()
                    is not None
                )
                events: list[AuthAuditEvent] = []
                if not known_client:
                    events.append(
                        self._append_locked(
                            conn,
                            event_type="new_client_fingerprint",
                            outcome="success",
                            user_id=user_id,
                            subject_hash=subject_hash,
                            client_hash=client_hash,
                            request_id=request_id,
                            metadata={"mfa_satisfied": mfa_satisfied},
                        )
                    )
                events.append(
                    self._append_locked(
                        conn,
                        event_type="login_succeeded",
                        outcome="success",
                        user_id=user_id,
                        subject_hash=subject_hash,
                        client_hash=client_hash,
                        request_id=request_id,
                        metadata={
                            "first_seen_client": not known_client,
                            "mfa_satisfied": mfa_satisfied,
                        },
                    )
                )
                conn.commit()
                return tuple(events)
            except Exception:
                conn.rollback()
                raise

    @staticmethod
    def _event_from_row(row: sqlite3.Row) -> AuthAuditEvent:
        raw_metadata = json.loads(str(row["metadata_json"]))
        if not isinstance(raw_metadata, dict):
            raise ValueError("auth audit metadata is not a JSON object")
        metadata: dict[str, bool | int | str] = {}
        for key, value in raw_metadata.items():
            if not isinstance(key, str) or not isinstance(value, (bool, int, str)):
                raise ValueError("auth audit metadata contains an invalid value")
            metadata[key] = value
        return AuthAuditEvent(
            sequence=int(row["sequence"]),
            event_id=str(row["event_id"]),
            occurred_at=str(row["occurred_at"]),
            event_type=str(row["event_type"]),
            outcome=str(row["outcome"]),
            user_id=str(row["user_id"]) if row["user_id"] is not None else None,
            subject_hash=(str(row["subject_hash"]) if row["subject_hash"] is not None else None),
            client_hash=str(row["client_hash"]) if row["client_hash"] is not None else None,
            request_id=str(row["request_id"]) if row["request_id"] is not None else None,
            metadata=metadata,
            previous_mac=str(row["previous_mac"]),
            event_mac=str(row["event_mac"]),
            integrity_key_id=str(row["integrity_key_id"]),
        )

    def list_events(
        self,
        *,
        user_id: str | None = None,
        event_type: str | None = None,
        before_sequence: int | None = None,
        limit: int = 100,
    ) -> list[AuthAuditEvent]:
        """Query newest events with bounded filters and cursor pagination."""
        if not 1 <= limit <= 200:
            raise RequestRefusal("auth audit query limit must be between 1 and 200")
        if event_type is not None and _EVENT_TYPE_RE.fullmatch(event_type) is None:
            raise RequestRefusal(_EVENT_TYPE_RULE)
        if before_sequence is not None and before_sequence <= 0:
            raise RequestRefusal("before_sequence must be positive")
        clauses: list[str] = []
        values: list[str | int] = []
        if user_id is not None:
            clauses.append("user_id = ?")
            values.append(user_id)
        if event_type is not None:
            clauses.append("event_type = ?")
            values.append(event_type)
        if before_sequence is not None:
            clauses.append("sequence < ?")
            values.append(before_sequence)
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        values.append(limit)
        with self._lock, self._connection() as conn:
            # ``where`` contains only the fixed clauses above; every caller value
            # remains a bound parameter in ``values``.
            rows = conn.execute(
                f"SELECT * FROM auth_audit_events{where} "  # nosec B608
                "ORDER BY sequence DESC LIMIT ?",
                values,
            ).fetchall()
        return [self._event_from_row(row) for row in rows]

    def verify_integrity(self) -> AuthAuditIntegrity:
        """Verify every event MAC and chain link from the genesis marker."""
        with self._lock, self._connection() as conn:
            rows = conn.execute("SELECT * FROM auth_audit_events ORDER BY sequence").fetchall()
        previous_mac = _GENESIS_MAC
        verified = 0
        head_sequence: int | None = None
        for row in rows:
            sequence = int(row["sequence"])
            key = self._verification_keys.get(str(row["integrity_key_id"]))
            if (
                sequence != verified + 1
                or key is None
                or not hmac.compare_digest(str(row["previous_mac"]), previous_mac)
            ):
                return AuthAuditIntegrity(
                    False,
                    verified,
                    sequence,
                    head_sequence,
                    previous_mac if head_sequence is not None else None,
                )
            canonical = _canonical_record(
                sequence=sequence,
                event_id=str(row["event_id"]),
                occurred_at=str(row["occurred_at"]),
                event_type=str(row["event_type"]),
                outcome=str(row["outcome"]),
                user_id=str(row["user_id"]) if row["user_id"] is not None else None,
                subject_hash=(
                    str(row["subject_hash"]) if row["subject_hash"] is not None else None
                ),
                client_hash=(str(row["client_hash"]) if row["client_hash"] is not None else None),
                request_id=str(row["request_id"]) if row["request_id"] is not None else None,
                metadata_json=str(row["metadata_json"]),
                previous_mac=str(row["previous_mac"]),
                integrity_key_id=str(row["integrity_key_id"]),
            )
            expected = hmac.new(key, canonical, hashlib.sha256).hexdigest()
            if not hmac.compare_digest(str(row["event_mac"]), expected):
                return AuthAuditIntegrity(
                    False,
                    verified,
                    sequence,
                    head_sequence,
                    previous_mac if head_sequence is not None else None,
                )
            previous_mac = str(row["event_mac"])
            head_sequence = sequence
            verified += 1
        return AuthAuditIntegrity(
            True,
            verified,
            head_sequence=head_sequence,
            head_event_mac=previous_mac if head_sequence is not None else None,
        )
