# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cross-store Privacy Rights
"""Fail-closed processing gate and restart-safe cross-store rights jobs."""

from __future__ import annotations

import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import threading
import uuid
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Protocol, cast, runtime_checkable

from fluctara.config import is_production, privacy_hmac_key
from fluctara.db import field_seal
from fluctara.platform.sqlite_paths import close_with_owner
from fluctara.privacy import consent_proof
from fluctara.privacy.consent_proof import ConsentProof
from fluctara.privacy.processing_retirement import retire_processing_under_hold
from fluctara.privacy.registry import (
    COMPONENT_BY_ID,
    COMPONENTS,
    MANIFEST_VERSION,
    PURPOSE_REGISTRY_VERSION,
    PURPOSES,
    RETENTION_PROFILES,
    RETENTION_REGISTRY_VERSION,
    ProcessingAction,
    notice_version_for,
)
from fluctara.privacy.suite import _default_hmac_key

RIGHTS_SCHEMA_VERSION = 4
RECEIPT_SCHEMA_VERSION = "fluctara.rights.receipt.v1"
_TERMINAL_COMPONENT_STATES = frozenset(
    {"completed", "retained", "delayed", "failed", "not_applicable"}
)
_SUCCESS_COMPONENT_STATES = frozenset({"completed", "retained", "delayed", "not_applicable"})
# A job is partial only when a component actually did its part; a component the operation
# does not apply to finished nothing, so with only failures beside it the job failed.
_PROGRESS_COMPONENT_STATES = _SUCCESS_COMPONENT_STATES - {"not_applicable"}
_SAFE_CODE = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,127}$")
_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_PROHIBITED_RECEIPT_KEYS = frozenset(
    {
        "email",
        "name",
        "full_name",
        "display_name",
        "subject_id",
        "user_id",
        "row",
        "value",
        "payload",
        "credential",
        "ip_address",
        "user_agent",
    }
)


def _utc_now() -> datetime:
    """Return the current wall-clock time in UTC; the store's default clock."""
    return datetime.now(UTC)


def _canonical_digest(value: object) -> str:
    """Return the SHA-256 of the key-sorted compact JSON encoding of ``value``."""
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.sha256(encoded).hexdigest()


def _require_component(component_id: str) -> None:
    """Reject a component identifier that the manifest does not declare."""
    if component_id not in COMPONENT_BY_ID:
        raise ValueError("unknown manifest component")


def _safe_code(value: str, field_name: str) -> str:
    """Normalise a controlled code or raise ``ValueError`` naming ``field_name``."""
    normalized = value.strip().lower()
    if not _SAFE_CODE.fullmatch(normalized):
        raise ValueError(f"{field_name} is not a controlled code")
    return normalized


class RightsOperation(StrEnum):
    """Enumerate supported privacy-rights operations."""

    ACCESS = "access"
    PORTABILITY = "portability"
    RECTIFICATION = "rectification"
    RESTRICTION = "restriction"
    OBJECTION = "objection"
    WITHDRAWAL = "withdrawal"
    ERASURE = "erasure"
    RETENTION = "retention"
    RESTORE_RECONCILIATION = "restore_reconciliation"


class JobStatus(StrEnum):
    """Lifecycle states of a durable privacy-rights job."""

    PENDING = "pending"
    RUNNING = "running"
    PARTIAL = "partial"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class ComponentStatus(StrEnum):
    """Execution states of one component in a privacy-rights job."""

    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    RETAINED = "retained"
    DELAYED = "delayed"
    FAILED = "failed"
    NOT_APPLICABLE = "not_applicable"


class GrantStatus(StrEnum):
    """Current state of one versioned purpose decision."""

    MISSING = "missing"
    GRANTED = "granted"
    WITHDRAWN = "withdrawn"
    EXPIRED = "expired"


class ArtifactRehydrationError(RuntimeError):
    """A completed read job cannot reproduce its digest-bound artifact."""


@dataclass(frozen=True)
class ProcessingDecision:
    """Value-free processing permission result."""

    allowed: bool
    reason: str
    purpose_id: str
    action: str
    registry_version: str = PURPOSE_REGISTRY_VERSION


@dataclass(frozen=True)
class AdapterResult:
    """One idempotent component result; artifact is never journalled."""

    status: ComponentStatus
    action_code: str
    record_count: int = 0
    artifact: Any | None = field(default=None, repr=False, compare=False)
    artifact_digest: str | None = None
    prior_artifact_digest: str | None = None
    exception_code: str | None = None
    retryable: bool = False
    next_review_at: str | None = None

    def __post_init__(self) -> None:
        """Reject results whose status, retry flag and codes contradict each other."""
        if self.record_count < 0:
            raise ValueError("record_count must be non-negative")
        _safe_code(self.action_code, "action_code")
        if self.exception_code is not None:
            _safe_code(self.exception_code, "exception_code")
        if self.status == ComponentStatus.FAILED and not self.exception_code:
            raise ValueError("failed adapter result requires exception_code")
        if self.status != ComponentStatus.FAILED and self.retryable:
            raise ValueError("only failed results may be retryable")


@runtime_checkable
class RightsAdapter(Protocol):
    """Bounded domain-store adapter used by the rights coordinator."""

    component_id: str
    manifest_version: str

    def process(
        self,
        operation: RightsOperation,
        subject_id: str,
        job_id: str,
    ) -> AdapterResult:
        """Apply one idempotent rights operation for one subject."""
        ...


@dataclass(frozen=True)
class RunOutcome:
    """Receipt plus ephemeral authenticated export artifacts."""

    receipt: dict[str, Any]
    artifacts: dict[str, Any]


class RightsJobStore:
    """SQLite job/consent/restriction/tombstone authority.

    The journal deliberately stores subject identifiers internally for exact
    authorization, but its public receipt uses only an HMAC reference. Adapter
    artifacts and personal values are never persisted in this store.
    """

    def __init__(
        self,
        path: str,
        *,
        hmac_key: bytes | None = None,
        clock: Callable[[], datetime] = _utc_now,
    ) -> None:
        """Open or create the rights journal at ``path``.

        ``clock`` supplies every timestamp the store writes and every expiry it
        evaluates (leases, grants, holds). It must return timezone-aware time.
        """
        self.path = path
        self._clock = clock
        if hmac_key is None and is_production() and not privacy_hmac_key():
            raise RuntimeError(
                "FLUCTARA_PRIVACY_HMAC_KEY must be explicit when FLUCTARA_PRODUCTION=true"
            )
        resolved_hmac_key = hmac_key or _default_hmac_key()
        if is_production() and len(resolved_hmac_key) < 32:
            raise RuntimeError("FLUCTARA_PRIVACY_HMAC_KEY must contain at least 32 bytes")
        self._hmac_key = resolved_hmac_key
        self._lock = threading.RLock()
        if path != ":memory:":
            Path(path).expanduser().parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False, timeout=5.0)
        close_with_owner(self, self._conn)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA busy_timeout = 5000")
        self._conn.execute("PRAGMA foreign_keys = ON")
        if path != ":memory:":
            self._conn.execute("PRAGMA journal_mode = WAL")
        self._ensure_schema()

    def close(self) -> None:
        """Close the backing store and release its database resources."""
        with self._lock:
            self._conn.close()

    def _current_time(self) -> datetime:
        """Read the injected clock and refuse a naive result."""
        current = self._clock()
        if current.tzinfo is None:
            raise ValueError("rights store clock must return timezone-aware time")
        return current

    def _timestamp(self) -> str:
        """Return the injected clock's current time as an ISO 8601 string."""
        return self._current_time().isoformat()

    def _ensure_schema(self) -> None:
        """Create the journal tables and add columns missing from older schemas."""
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS rights_schema (
                    component TEXT PRIMARY KEY,
                    version INTEGER NOT NULL,
                    applied_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS rights_jobs (
                    job_id TEXT PRIMARY KEY,
                    subject_id TEXT NOT NULL,
                    subject_ref TEXT NOT NULL,
                    operation TEXT NOT NULL,
                    idempotency_key TEXT NOT NULL,
                    status TEXT NOT NULL,
                    manifest_version TEXT NOT NULL,
                    purpose_registry_version TEXT NOT NULL,
                    retention_registry_version TEXT NOT NULL,
                    requested_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL,
                    completed_at TEXT,
                    lease_token TEXT,
                    lease_expires_at REAL,
                    receipt_digest TEXT,
                    UNIQUE(subject_id, operation, idempotency_key)
                );
                CREATE INDEX IF NOT EXISTS idx_rights_jobs_subject_updated
                    ON rights_jobs(subject_id, updated_at DESC);
                CREATE TABLE IF NOT EXISTS rights_components (
                    job_id TEXT NOT NULL,
                    component_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    action_code TEXT,
                    record_count INTEGER NOT NULL DEFAULT 0,
                    artifact_digest TEXT,
                    prior_artifact_digest TEXT,
                    exception_code TEXT,
                    retryable INTEGER NOT NULL DEFAULT 0,
                    next_review_at TEXT,
                    updated_at TEXT NOT NULL,
                    PRIMARY KEY(job_id, component_id),
                    FOREIGN KEY(job_id) REFERENCES rights_jobs(job_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS rights_grants (
                    sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                    subject_id TEXT NOT NULL,
                    purpose_id TEXT NOT NULL,
                    notice_version TEXT NOT NULL,
                    granted INTEGER NOT NULL,
                    decision_code TEXT NOT NULL,
                    policy_region TEXT NOT NULL DEFAULT 'unknown',
                    decision_source TEXT NOT NULL DEFAULT 'legacy.unspecified',
                    expires_at TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_rights_grants_subject_purpose
                    ON rights_grants(subject_id, purpose_id, sequence DESC);
                CREATE TABLE IF NOT EXISTS rights_restrictions (
                    restriction_id TEXT PRIMARY KEY,
                    subject_id TEXT NOT NULL,
                    purpose_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    active INTEGER NOT NULL,
                    decision_code TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_rights_restrictions_subject
                    ON rights_restrictions(subject_id, purpose_id, kind, created_at DESC);
                CREATE TABLE IF NOT EXISTS rights_tombstones (
                    tombstone_id TEXT PRIMARY KEY,
                    subject_ref TEXT NOT NULL,
                    component_id TEXT NOT NULL,
                    source_job_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    reconciled_at TEXT,
                    reconciled_by TEXT,
                    UNIQUE(subject_ref, component_id, source_job_id)
                );
                CREATE TABLE IF NOT EXISTS rights_holds (
                    hold_id TEXT PRIMARY KEY,
                    subject_ref TEXT NOT NULL,
                    component_id TEXT NOT NULL,
                    reason_code TEXT NOT NULL,
                    authority_code TEXT NOT NULL,
                    authority_version TEXT NOT NULL,
                    active INTEGER NOT NULL,
                    starts_at TEXT NOT NULL,
                    review_at TEXT NOT NULL,
                    expires_at TEXT,
                    created_at TEXT NOT NULL,
                    released_at TEXT
                );
                CREATE INDEX IF NOT EXISTS idx_rights_holds_subject_component
                    ON rights_holds(subject_ref, component_id, active, starts_at DESC);
                CREATE TABLE IF NOT EXISTS rights_rectifications (
                    job_id TEXT PRIMARY KEY,
                    subject_ref TEXT NOT NULL,
                    fields_json TEXT NOT NULL,
                    prior_artifact_digest TEXT NOT NULL,
                    artifact_digest TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(job_id) REFERENCES rights_jobs(job_id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS rights_erasure_context (
                    job_id TEXT PRIMARY KEY,
                    subject_id TEXT NOT NULL,
                    billing_email_sealed TEXT NOT NULL,
                    billing_windows_sealed TEXT,
                    created_at TEXT NOT NULL,
                    FOREIGN KEY(job_id) REFERENCES rights_jobs(job_id) ON DELETE CASCADE
                );
                """
            )
            erasure_ctx_columns = {
                str(row[1])
                for row in self._conn.execute("PRAGMA table_info(rights_erasure_context)")
            }
            if "billing_windows_sealed" not in erasure_ctx_columns:
                self._conn.execute(
                    "ALTER TABLE rights_erasure_context ADD COLUMN billing_windows_sealed TEXT"
                )
            component_columns = {
                str(row[1]) for row in self._conn.execute("PRAGMA table_info(rights_components)")
            }
            if "prior_artifact_digest" not in component_columns:
                self._conn.execute(
                    "ALTER TABLE rights_components ADD COLUMN prior_artifact_digest TEXT"
                )
            grant_columns = {
                str(row[1]) for row in self._conn.execute("PRAGMA table_info(rights_grants)")
            }
            if "policy_region" not in grant_columns:
                self._conn.execute(
                    "ALTER TABLE rights_grants ADD COLUMN policy_region TEXT NOT NULL "
                    "DEFAULT 'unknown'"
                )
            if "decision_source" not in grant_columns:
                self._conn.execute(
                    "ALTER TABLE rights_grants ADD COLUMN decision_source TEXT NOT NULL "
                    "DEFAULT 'legacy.unspecified'"
                )
            if "expires_at" not in grant_columns:
                self._conn.execute("ALTER TABLE rights_grants ADD COLUMN expires_at TEXT")
            tombstone_columns = {
                str(row[1]) for row in self._conn.execute("PRAGMA table_info(rights_tombstones)")
            }
            if "reconciled_by" not in tombstone_columns:
                self._conn.execute("ALTER TABLE rights_tombstones ADD COLUMN reconciled_by TEXT")
            # Schema 4: minimised consent proofs kept after an erasure (RET-CONSENT-PROOF).
            self._conn.executescript(consent_proof.CONSENT_PROOF_DDL)
            self._conn.execute(
                """
                INSERT INTO rights_schema(component, version, applied_at)
                VALUES('rights', ?, ?)
                ON CONFLICT(component) DO UPDATE SET
                    version=excluded.version,
                    applied_at=excluded.applied_at
                """,
                (RIGHTS_SCHEMA_VERSION, self._timestamp()),
            )
            self._conn.commit()

    def subject_ref(self, subject_id: str) -> str:
        """Derive the stable pseudonymous reference for a data subject."""
        return hmac.new(self._hmac_key, subject_id.encode(), hashlib.sha256).hexdigest()[:32]

    def retain_consent_proofs(
        self, subject_id: str, job_id: str, proofs: Sequence[ConsentProof]
    ) -> int:
        """Keep the minimised proof of each consent decision before an erasure deletes it.

        Parameters
        ----------
        subject_id : str
            The account being erased; only its keyed hash is stored.
        job_id : str
            The erasure job capturing the proofs.
        proofs : Sequence[ConsentProof]
            The decisions one component held.

        Returns
        -------
        int
            How many proofs were newly kept. A repeated capture of the same decision, as in a
            retried job, keeps nothing twice.
        """
        if not proofs:
            return 0
        subject_ref = self.subject_ref(subject_id)
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                stored = consent_proof.insert_proofs(
                    self._conn, subject_ref, job_id, self._current_time(), proofs
                )
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        return stored

    def consent_proofs(self, subject_id: str) -> list[dict[str, object]]:
        """Return the consent proofs kept for ``subject_id``, oldest decision first.

        Parameters
        ----------
        subject_id : str
            The erased account.

        Returns
        -------
        list[dict[str, object]]
            The stored proof columns.
        """
        with self._lock:
            return consent_proof.proofs_for(self._conn, self.subject_ref(subject_id))

    def purge_expired_consent_proofs(self) -> int:
        """Delete every consent proof whose three-year retention period has ended.

        Returns
        -------
        int
            How many proofs were deleted.
        """
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                deleted = consent_proof.delete_expired(self._conn, self._current_time())
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        return deleted

    def create_job(
        self,
        subject_id: str,
        operation: RightsOperation,
        idempotency_key: str,
    ) -> dict[str, Any]:
        """Create exactly one job per subject/operation/idempotency key."""
        key = idempotency_key.strip()
        if not _IDEMPOTENCY_KEY.fullmatch(key):
            raise ValueError("idempotency_key must be an opaque controlled identifier")
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                existing = self._conn.execute(
                    """
                    SELECT * FROM rights_jobs
                    WHERE subject_id=? AND operation=? AND idempotency_key=?
                    """,
                    (subject_id, operation.value, key),
                ).fetchone()
                if existing is not None:
                    self._conn.commit()
                    result = self._public_job(existing)
                    result["created_now"] = False
                    return result
                job_id = f"rights-{uuid.uuid4().hex}"
                now = self._timestamp()
                self._conn.execute(
                    """
                    INSERT INTO rights_jobs(
                        job_id, subject_id, subject_ref, operation, idempotency_key,
                        status, manifest_version, purpose_registry_version,
                        retention_registry_version, requested_at, updated_at
                    ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                    """,
                    (
                        job_id,
                        subject_id,
                        self.subject_ref(subject_id),
                        operation.value,
                        key,
                        JobStatus.PENDING.value,
                        MANIFEST_VERSION,
                        PURPOSE_REGISTRY_VERSION,
                        RETENTION_REGISTRY_VERSION,
                        now,
                        now,
                    ),
                )
                self._conn.executemany(
                    """
                    INSERT INTO rights_components(job_id, component_id, status, updated_at)
                    VALUES(?,?,?,?)
                    """,
                    [
                        (job_id, component.id, ComponentStatus.PENDING.value, now)
                        for component in COMPONENTS
                    ],
                )
                row = self._conn.execute(
                    "SELECT * FROM rights_jobs WHERE job_id=?", (job_id,)
                ).fetchone()
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        assert row is not None
        result = self._public_job(row)
        result["created_now"] = True
        return result

    def record_erasure_billing_email(
        self,
        subject_id: str,
        job_id: str,
        email: str,
        *,
        holding_windows: Mapping[str, Sequence[tuple[str, str | None]]] | None = None,
    ) -> None:
        """Persist minimal job-scoped billing email and holding windows for resumed erasures.

        The lookup is sealed with :mod:`fluctara.db.field_seal` whenever PHI
        encryption is active (failing closed in production without a key),
        uses ``INSERT OR IGNORE`` so the earliest pre-erasure capture wins, and
        is atomically deleted when :meth:`finalize` marks the job completed.
        """
        normalized = email.strip()
        if not normalized:
            return
        field_seal.ensure_writable()
        seal_active = field_seal.phi_seal_enabled()
        stored = field_seal.seal(normalized) if seal_active else normalized
        stored_windows: str | None = None
        if holding_windows is not None:
            raw_windows = json.dumps(
                {
                    addr: [[start, end] for start, end in spans]
                    for addr, spans in holding_windows.items()
                },
                sort_keys=True,
                separators=(",", ":"),
            )
            stored_windows = field_seal.seal(raw_windows) if seal_active else raw_windows
        with self._lock:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO rights_erasure_context(
                    job_id, subject_id, billing_email_sealed, billing_windows_sealed, created_at
                )
                SELECT ?, ?, ?, ?, ?
                WHERE EXISTS(
                    SELECT 1 FROM rights_jobs WHERE job_id=? AND subject_id=?
                )
                """,
                (
                    job_id,
                    subject_id,
                    stored,
                    stored_windows,
                    self._timestamp(),
                    job_id,
                    subject_id,
                ),
            )
            if stored_windows is not None:
                self._conn.execute(
                    """
                    UPDATE rights_erasure_context
                    SET billing_windows_sealed=?
                    WHERE job_id=? AND subject_id=? AND billing_windows_sealed IS NULL
                    """,
                    (stored_windows, job_id, subject_id),
                )
            self._conn.commit()

    def erasure_billing_email(self, subject_id: str, job_id: str) -> str | None:
        """Return the preserved pre-erasure billing email for ``(subject_id, job_id)``."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT billing_email_sealed FROM rights_erasure_context
                WHERE job_id=? AND subject_id=?
                """,
                (job_id, subject_id),
            ).fetchone()
        if row is None or not row[0]:
            return None
        return field_seal.unseal(str(row[0]))

    def erasure_billing_windows(
        self, subject_id: str, job_id: str
    ) -> dict[str, list[tuple[str, str | None]]] | None:
        """Return preserved pre-erasure email holding windows for ``(subject_id, job_id)``."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT billing_windows_sealed FROM rights_erasure_context
                WHERE job_id=? AND subject_id=?
                """,
                (job_id, subject_id),
            ).fetchone()
        if row is None or not row[0]:
            return None
        parsed = json.loads(field_seal.unseal(str(row[0])))
        return {
            str(addr): [
                (str(span[0]), str(span[1]) if span[1] is not None else None) for span in spans
            ]
            for addr, spans in parsed.items()
        }

    def get_job(self, subject_id: str, job_id: str) -> dict[str, Any] | None:
        """Owner-scoped lookup; foreign and absent jobs are indistinguishable."""
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM rights_jobs WHERE job_id=? AND subject_id=?",
                (job_id, subject_id),
            ).fetchone()
        return self._public_job(row) if row is not None else None

    def _public_job(self, row: sqlite3.Row) -> dict[str, Any]:
        """Project a job row without its subject identifier or lease fields."""
        return {
            "job_id": row["job_id"],
            "subject_ref": row["subject_ref"],
            "operation": row["operation"],
            "status": row["status"],
            "manifest_version": row["manifest_version"],
            "purpose_registry_version": row["purpose_registry_version"],
            "retention_registry_version": row["retention_registry_version"],
            "requested_at": row["requested_at"],
            "updated_at": row["updated_at"],
            "completed_at": row["completed_at"],
            "receipt_digest": row["receipt_digest"],
        }

    def acquire_lease(
        self,
        subject_id: str,
        job_id: str,
        *,
        lease_seconds: float = 30.0,
    ) -> str | None:
        """Atomically acquire a job lease or return ``None`` to the loser."""
        if lease_seconds <= 0:
            raise ValueError("lease_seconds must be positive")
        now_epoch = self._current_time().timestamp()
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                row = self._conn.execute(
                    "SELECT * FROM rights_jobs WHERE job_id=? AND subject_id=?",
                    (job_id, subject_id),
                ).fetchone()
                if row is None:
                    self._conn.commit()
                    return None
                if row["status"] in {JobStatus.COMPLETED.value, JobStatus.CANCELLED.value}:
                    self._conn.commit()
                    return None
                lease_live = (
                    row["status"] == JobStatus.RUNNING.value
                    and row["lease_expires_at"] is not None
                    and float(row["lease_expires_at"]) > now_epoch
                )
                if lease_live:
                    self._conn.commit()
                    return None
                token = secrets.token_urlsafe(24)
                now = self._timestamp()
                self._conn.execute(
                    """
                    UPDATE rights_jobs
                    SET status=?, lease_token=?, lease_expires_at=?, updated_at=?
                    WHERE job_id=? AND subject_id=?
                    """,
                    (
                        JobStatus.RUNNING.value,
                        token,
                        now_epoch + lease_seconds,
                        now,
                        job_id,
                        subject_id,
                    ),
                )
                self._conn.execute(
                    """
                    UPDATE rights_components SET status=?, updated_at=?
                    WHERE job_id=? AND status=?
                    """,
                    (ComponentStatus.PENDING.value, now, job_id, ComponentStatus.RUNNING.value),
                )
                self._conn.commit()
                return token
            except Exception:
                self._conn.rollback()
                raise

    def component_rows(self, subject_id: str, job_id: str) -> list[dict[str, Any]]:
        """Return component execution rows for one privacy-rights job."""
        if self.get_job(subject_id, job_id) is None:
            return []
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM rights_components WHERE job_id=? ORDER BY rowid", (job_id,)
            ).fetchall()
        return [dict(row) for row in rows]

    def mark_component_running(
        self,
        subject_id: str,
        job_id: str,
        component_id: str,
        lease_token: str,
    ) -> None:
        """Mark one job component as actively executing."""
        _require_component(component_id)
        self._write_leased_component(
            """
            UPDATE rights_components
            SET status=?, action_code=?, updated_at=?
            WHERE job_id=? AND component_id=?
              AND EXISTS(
                SELECT 1 FROM rights_jobs
                WHERE job_id=? AND subject_id=? AND lease_token=? AND status='running'
              )
            """,
            (
                ComponentStatus.RUNNING.value,
                "adapter.running",
                self._timestamp(),
                job_id,
                component_id,
                job_id,
                subject_id,
                lease_token,
            ),
        )

    def record_component(
        self,
        subject_id: str,
        job_id: str,
        component_id: str,
        lease_token: str,
        result: AdapterResult,
    ) -> None:
        """Persist one component result in a privacy-rights job."""
        _require_component(component_id)
        digest = result.artifact_digest
        if digest is None and result.artifact is not None:
            digest = _canonical_digest(result.artifact)
        self._write_leased_component(
            """
            UPDATE rights_components
            SET status=?, action_code=?, record_count=?, artifact_digest=?,
                prior_artifact_digest=?, exception_code=?, retryable=?,
                next_review_at=?, updated_at=?
            WHERE job_id=? AND component_id=?
              AND EXISTS(
                SELECT 1 FROM rights_jobs
                WHERE job_id=? AND subject_id=? AND lease_token=? AND status='running'
              )
            """,
            (
                result.status.value,
                _safe_code(result.action_code, "action_code"),
                result.record_count,
                digest,
                result.prior_artifact_digest,
                (
                    _safe_code(result.exception_code, "exception_code")
                    if result.exception_code is not None
                    else None
                ),
                1 if result.retryable else 0,
                result.next_review_at,
                self._timestamp(),
                job_id,
                component_id,
                job_id,
                subject_id,
                lease_token,
            ),
        )

    def _write_leased_component(self, sql: str, params: tuple[object, ...]) -> None:
        """Apply one component update that only the current lease holder may make."""
        with self._lock:
            cursor = self._conn.execute(sql, params)
            if cursor.rowcount != 1:
                self._conn.rollback()
                raise RuntimeError("rights job lease lost")
            self._conn.commit()

    def finalize(self, subject_id: str, job_id: str, lease_token: str) -> dict[str, Any]:
        """Derive aggregate state and persist a canonical value-free receipt."""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                job = self._conn.execute(
                    """
                    SELECT * FROM rights_jobs
                    WHERE job_id=? AND subject_id=? AND lease_token=? AND status='running'
                    """,
                    (job_id, subject_id, lease_token),
                ).fetchone()
                if job is None:
                    raise RuntimeError("rights job lease lost")
                components = self._conn.execute(
                    "SELECT * FROM rights_components WHERE job_id=? ORDER BY rowid", (job_id,)
                ).fetchall()
                statuses = {str(row["status"]) for row in components}
                if statuses <= _SUCCESS_COMPONENT_STATES:
                    status = JobStatus.COMPLETED
                elif ComponentStatus.FAILED.value in statuses and len(
                    statuses & _PROGRESS_COMPONENT_STATES
                ):
                    status = JobStatus.PARTIAL
                else:
                    status = JobStatus.FAILED
                completed_at = self._timestamp() if status == JobStatus.COMPLETED else None
                receipt = self._receipt(job, components, status, completed_at)
                digest = _canonical_digest(
                    {k: v for k, v in receipt.items() if k != "receipt_digest"}
                )
                receipt["receipt_digest"] = digest
                validate_receipt(receipt)
                now = self._timestamp()
                self._conn.execute(
                    """
                    UPDATE rights_jobs
                    SET status=?, updated_at=?, completed_at=?, lease_token=NULL,
                        lease_expires_at=NULL, receipt_digest=?
                    WHERE job_id=? AND subject_id=? AND lease_token=?
                    """,
                    (status.value, now, completed_at, digest, job_id, subject_id, lease_token),
                )
                if status in {JobStatus.COMPLETED, JobStatus.CANCELLED}:
                    self._conn.execute(
                        "DELETE FROM rights_erasure_context WHERE job_id=? AND subject_id=?",
                        (job_id, subject_id),
                    )
                self._conn.commit()
                return receipt
            except Exception:
                self._conn.rollback()
                raise

    def receipt(self, subject_id: str, job_id: str) -> dict[str, Any] | None:
        """Build the immutable receipt for a completed privacy-rights job."""
        with self._lock:
            job = self._conn.execute(
                "SELECT * FROM rights_jobs WHERE job_id=? AND subject_id=?",
                (job_id, subject_id),
            ).fetchone()
            if job is None:
                return None
            components = self._conn.execute(
                "SELECT * FROM rights_components WHERE job_id=? ORDER BY rowid", (job_id,)
            ).fetchall()
        receipt = self._receipt(
            job,
            components,
            JobStatus(str(job["status"])),
            job["completed_at"],
        )
        receipt["receipt_digest"] = job["receipt_digest"]
        validate_receipt(receipt)
        return receipt

    def _receipt(
        self,
        job: sqlite3.Row,
        components: Sequence[sqlite3.Row],
        status: JobStatus,
        completed_at: str | None,
    ) -> dict[str, Any]:
        """Build the value-free receipt body for one job and its components."""
        return {
            "schema_version": RECEIPT_SCHEMA_VERSION,
            "job_id": job["job_id"],
            "operation": job["operation"],
            "subject_ref": job["subject_ref"],
            "manifest_version": job["manifest_version"],
            "purpose_registry_version": job["purpose_registry_version"],
            "retention_registry_version": job["retention_registry_version"],
            "requested_at": job["requested_at"],
            "completed_at": completed_at,
            "status": status.value,
            "components": [
                {
                    "component_id": row["component_id"],
                    "component_status": row["status"],
                    "action_code": row["action_code"],
                    "record_count": int(row["record_count"]),
                    "artifact_digest": row["artifact_digest"],
                    "prior_artifact_digest": row["prior_artifact_digest"],
                    "exception_code": row["exception_code"],
                    "retryable": bool(row["retryable"]),
                    "next_review_at": row["next_review_at"],
                }
                for row in components
            ],
        }

    def record_grant(
        self,
        subject_id: str,
        purpose_id: str,
        notice_version: str,
        *,
        granted: bool,
        decision_code: str,
        policy_region: str = "unknown",
        decision_source: str = "legacy.unspecified",
        expires_at: str | None = None,
    ) -> None:
        """Persist a purpose-specific processing grant."""
        if purpose_id not in PURPOSES:
            raise ValueError("unknown purpose")
        code = _safe_code(decision_code, "decision_code")
        region = _safe_code(policy_region, "policy_region")
        source = _safe_code(decision_source, "decision_source")
        if expires_at is not None:
            expiry = datetime.fromisoformat(expires_at)
            if expiry.tzinfo is None:
                raise ValueError("expires_at must include a timezone")
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO rights_grants(
                    subject_id, purpose_id, notice_version, granted, decision_code,
                    policy_region, decision_source, expires_at, created_at
                ) VALUES(?,?,?,?,?,?,?,?,?)
                """,
                (
                    subject_id,
                    purpose_id,
                    notice_version,
                    1 if granted else 0,
                    code,
                    region,
                    source,
                    expires_at,
                    self._timestamp(),
                ),
            )
            self._conn.commit()

    def active_grant(self, subject_id: str, purpose_id: str, notice_version: str) -> bool:
        """Return the active processing grant for a purpose, if any."""
        return self.grant_state(subject_id, purpose_id, notice_version) is True

    def grant_state(
        self,
        subject_id: str,
        purpose_id: str,
        notice_version: str,
    ) -> bool | None:
        """Return true, withdrawn false, or absent/stale ``None``."""
        status = self.grant_status(subject_id, purpose_id, notice_version)
        if status == GrantStatus.GRANTED:
            return True
        if status == GrantStatus.WITHDRAWN:
            return False
        return None

    def grant_status(
        self,
        subject_id: str,
        purpose_id: str,
        notice_version: str,
    ) -> GrantStatus:
        """Return the fail-closed current status of a purpose decision."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT granted, notice_version, expires_at FROM rights_grants
                WHERE subject_id=? AND purpose_id=?
                ORDER BY sequence DESC LIMIT 1
                """,
                (subject_id, purpose_id),
            ).fetchone()
        if row is None or row["notice_version"] != notice_version:
            return GrantStatus.MISSING
        expires_at = row["expires_at"]
        if expires_at is not None:
            try:
                expiry = datetime.fromisoformat(str(expires_at))
            except ValueError:
                return GrantStatus.EXPIRED
            if expiry.tzinfo is None or expiry <= self._current_time():
                return GrantStatus.EXPIRED
        return GrantStatus.GRANTED if bool(row["granted"]) else GrantStatus.WITHDRAWN

    def grant_decisions(self, subject_id: str) -> list[ConsentProof]:
        """Return every recorded purpose decision of ``subject_id`` as a consent proof.

        Parameters
        ----------
        subject_id : str
            The data subject.

        Returns
        -------
        list[ConsentProof]
            One proof per decision row, oldest first, attributed to ``CMP-RIGHTS``.
        """
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT purpose_id, notice_version, granted, created_at
                FROM rights_grants WHERE subject_id=? ORDER BY sequence
                """,
                (subject_id,),
            ).fetchall()
        return [
            ConsentProof(
                component_id="CMP-RIGHTS",
                purpose_id=str(row["purpose_id"]),
                notice_version=str(row["notice_version"]),
                granted=bool(row["granted"]),
                decided_at=str(row["created_at"]),
            )
            for row in rows
        ]

    def latest_grants(self, subject_id: str) -> list[dict[str, Any]]:
        """Return one value-free current decision per declared purpose."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT purpose_id, notice_version, granted, decision_code,
                       policy_region, decision_source, expires_at, created_at
                FROM rights_grants
                WHERE subject_id=?
                ORDER BY sequence DESC
                """,
                (subject_id,),
            ).fetchall()
        latest: dict[str, dict[str, Any]] = {}
        for row in rows:
            purpose_id = str(row["purpose_id"])
            latest.setdefault(
                purpose_id,
                {
                    "purpose_id": purpose_id,
                    "notice_version": str(row["notice_version"]),
                    "granted": bool(row["granted"]),
                    "decision_code": str(row["decision_code"]),
                    "policy_region": str(row["policy_region"]),
                    "decision_source": str(row["decision_source"]),
                    "expires_at": str(row["expires_at"]) if row["expires_at"] else None,
                    "current_notice_version": notice_version_for(purpose_id),
                    "state": self.grant_status(
                        subject_id, purpose_id, self._listed_notice_version(purpose_id, row)
                    ),
                    "created_at": str(row["created_at"]),
                },
            )
        return [latest[purpose_id] for purpose_id in sorted(latest)]

    @staticmethod
    def _listed_notice_version(purpose_id: str, row: sqlite3.Row) -> str:
        """Return the version a listed decision is judged against.

        A declared purpose is judged against its current notice, so a decision taken under an
        earlier notice is listed as missing. A purpose the registry no longer declares has no
        current notice; its decision is judged against the version it was recorded with.
        """
        if purpose_id in PURPOSES:
            return notice_version_for(purpose_id)
        return str(row["notice_version"])

    def set_restriction(
        self,
        subject_id: str,
        purpose_id: str,
        kind: str,
        *,
        active: bool,
        decision_code: str,
    ) -> str:
        """Create or clear a subject processing restriction."""
        if purpose_id != "*" and purpose_id not in PURPOSES:
            raise ValueError("unknown purpose")
        normalized_kind = _safe_code(kind, "kind")
        if normalized_kind not in {"restriction", "objection"}:
            raise ValueError("unsupported restriction kind")
        restriction_id = f"restriction-{uuid.uuid4().hex}"
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO rights_restrictions(
                    restriction_id, subject_id, purpose_id, kind, active,
                    decision_code, created_at
                ) VALUES(?,?,?,?,?,?,?)
                """,
                (
                    restriction_id,
                    subject_id,
                    purpose_id,
                    normalized_kind,
                    1 if active else 0,
                    _safe_code(decision_code, "decision_code"),
                    self._timestamp(),
                ),
            )
            self._conn.commit()
        return restriction_id

    def active_restriction(self, subject_id: str, purpose_id: str) -> str | None:
        """Return the active processing restriction for a purpose, if any."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT purpose_id, kind, active FROM rights_restrictions
                WHERE subject_id=? AND purpose_id IN (?, '*')
                ORDER BY created_at DESC, rowid DESC
                """,
                (subject_id, purpose_id),
            ).fetchall()
        latest: dict[tuple[str, str], bool] = {}
        for row in rows:
            key = (str(row["purpose_id"]), str(row["kind"]))
            latest.setdefault(key, bool(row["active"]))
        active_kinds = {kind for (_, kind), active in latest.items() if active}
        if "restriction" in active_kinds:
            return "restricted"
        if "objection" in active_kinds:
            return "objected"
        return None

    def latest_restrictions(self, subject_id: str) -> list[dict[str, Any]]:
        """Return current coded restriction decisions without subject values."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT purpose_id, kind, active, decision_code, created_at
                FROM rights_restrictions
                WHERE subject_id=?
                ORDER BY created_at DESC, rowid DESC
                """,
                (subject_id,),
            ).fetchall()
        latest: dict[tuple[str, str], dict[str, Any]] = {}
        for row in rows:
            key = (str(row["purpose_id"]), str(row["kind"]))
            latest.setdefault(
                key,
                {
                    "purpose_id": key[0],
                    "kind": key[1],
                    "active": bool(row["active"]),
                    "decision_code": str(row["decision_code"]),
                    "created_at": str(row["created_at"]),
                },
            )
        return [latest[key] for key in sorted(latest)]

    def purge_subject_choices(self, subject_id: str) -> int:
        """Erase grants and restrictions while retaining bounded request evidence."""
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                grants = self._conn.execute(
                    "DELETE FROM rights_grants WHERE subject_id=?", (subject_id,)
                ).rowcount
                restrictions = self._conn.execute(
                    "DELETE FROM rights_restrictions WHERE subject_id=?", (subject_id,)
                ).rowcount
                self._conn.commit()
            except Exception:
                self._conn.rollback()
                raise
        return int(grants or 0) + int(restrictions or 0)

    def record_rectification_evidence(
        self,
        subject_id: str,
        job_id: str,
        before: Mapping[str, Any],
        after: Mapping[str, Any],
    ) -> dict[str, Any]:
        """Bind an allowlisted mutation to value-free before/after digests."""
        if not before or set(before) != set(after):
            raise ValueError("rectification evidence fields must be non-empty and identical")
        fields = sorted(_safe_code(str(field), "rectification_field") for field in before)
        prior_digest = _canonical_digest({field: before[field] for field in fields})
        artifact_digest = _canonical_digest({field: after[field] for field in fields})
        fields_json = json.dumps(fields, separators=(",", ":"))
        with self._lock:
            owner = self._conn.execute(
                "SELECT 1 FROM rights_jobs WHERE job_id=? AND subject_id=? AND operation=?",
                (job_id, subject_id, RightsOperation.RECTIFICATION.value),
            ).fetchone()
            if owner is None:
                raise ValueError("rectification job not found")
            self._conn.execute(
                """
                INSERT OR IGNORE INTO rights_rectifications(
                    job_id, subject_ref, fields_json, prior_artifact_digest,
                    artifact_digest, created_at
                ) VALUES(?,?,?,?,?,?)
                """,
                (
                    job_id,
                    self.subject_ref(subject_id),
                    fields_json,
                    prior_digest,
                    artifact_digest,
                    self._timestamp(),
                ),
            )
            row = self._conn.execute(
                """
                SELECT fields_json, prior_artifact_digest, artifact_digest
                FROM rights_rectifications WHERE job_id=? AND subject_ref=?
                """,
                (job_id, self.subject_ref(subject_id)),
            ).fetchone()
            self._conn.commit()
        if row is None:
            raise RuntimeError("rectification evidence write failed")
        if str(row["fields_json"]) != fields_json or str(row["artifact_digest"]) != artifact_digest:
            raise ValueError("idempotency key is bound to different rectification values")
        return {
            "fields": fields,
            "prior_artifact_digest": str(row["prior_artifact_digest"]),
            "artifact_digest": str(row["artifact_digest"]),
        }

    def rectification_evidence(
        self,
        subject_id: str,
        job_id: str,
    ) -> dict[str, Any] | None:
        """Return evidence recorded for a profile rectification."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT r.fields_json, r.prior_artifact_digest, r.artifact_digest
                FROM rights_rectifications AS r
                JOIN rights_jobs AS j ON j.job_id=r.job_id
                WHERE r.job_id=? AND j.subject_id=? AND r.subject_ref=?
                """,
                (job_id, subject_id, self.subject_ref(subject_id)),
            ).fetchone()
        if row is None:
            return None
        return {
            "fields": json.loads(str(row["fields_json"])),
            "prior_artifact_digest": str(row["prior_artifact_digest"]),
            "artifact_digest": str(row["artifact_digest"]),
        }

    def add_tombstone(self, subject_id: str, component_id: str, source_job_id: str) -> str:
        """Record an erasure tombstone for a deleted subject record."""
        _require_component(component_id)
        subject_ref = self.subject_ref(subject_id)
        tombstone_id = f"tombstone-{uuid.uuid4().hex}"
        with self._lock:
            self._conn.execute(
                """
                INSERT OR IGNORE INTO rights_tombstones(
                    tombstone_id, subject_ref, component_id, source_job_id,
                    status, created_at
                ) VALUES(?,?,?,?,?,?)
                """,
                (
                    tombstone_id,
                    subject_ref,
                    component_id,
                    source_job_id,
                    "pending_restore_reconciliation",
                    self._timestamp(),
                ),
            )
            row = self._conn.execute(
                """
                SELECT tombstone_id FROM rights_tombstones
                WHERE subject_ref=? AND component_id=? AND source_job_id=?
                """,
                (subject_ref, component_id, source_job_id),
            ).fetchone()
            self._conn.commit()
        assert row is not None
        return str(row["tombstone_id"])

    def pending_tombstones(self, subject_id: str) -> int:
        """Return the number of erasure tombstones awaiting propagation."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT COUNT(*) AS count FROM rights_tombstones
                WHERE subject_ref=? AND status='pending_restore_reconciliation'
                """,
                (self.subject_ref(subject_id),),
            ).fetchone()
        return int(row["count"]) if row else 0

    def reconcile_tombstones(self, subject_id: str, *, authority_code: str) -> int:
        """Mark restored copies reconciled after an authorized restore process."""
        authority = _safe_code(authority_code, "authority_code")
        with self._lock:
            cursor = self._conn.execute(
                """
                UPDATE rights_tombstones
                SET status='reconciled', reconciled_at=?, reconciled_by=?
                WHERE subject_ref=? AND status='pending_restore_reconciliation'
                """,
                (self._timestamp(), authority, self.subject_ref(subject_id)),
            )
            self._conn.commit()
        return int(cursor.rowcount or 0)

    def record_hold(
        self,
        subject_id: str,
        component_id: str,
        *,
        reason_code: str,
        authority_code: str,
        authority_version: str,
        review_at: str,
        expires_at: str | None = None,
    ) -> str:
        """Record a coded, reviewable hold; no free text or subject value is exposed."""
        _require_component(component_id)
        if component_id == "CMP-BACKUP":
            raise ValueError("backup retention is governed by restore tombstones, not holds")
        review = datetime.fromisoformat(review_at)
        expiry = datetime.fromisoformat(expires_at) if expires_at is not None else None
        if review.tzinfo is None or (expiry is not None and expiry.tzinfo is None):
            raise ValueError("hold review and expiry must include a timezone")
        now = self._current_time()
        if expiry is not None and expiry <= now:
            raise ValueError("hold expiry must be in the future")
        if review <= now:
            raise ValueError("hold review must be in the future")
        if expiry is not None and review > expiry:
            raise ValueError("hold review cannot be after expiry")
        hold_id = f"hold-{uuid.uuid4().hex}"
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO rights_holds(
                    hold_id, subject_ref, component_id, reason_code,
                    authority_code, authority_version, active, starts_at,
                    review_at, expires_at, created_at
                ) VALUES(?,?,?,?,?,?,?,?,?,?,?)
                """,
                (
                    hold_id,
                    self.subject_ref(subject_id),
                    component_id,
                    _safe_code(reason_code, "reason_code"),
                    _safe_code(authority_code, "authority_code"),
                    _safe_code(authority_version, "authority_version"),
                    1,
                    now.isoformat(),
                    review.isoformat(),
                    expiry.isoformat() if expiry is not None else None,
                    now.isoformat(),
                ),
            )
            self._conn.commit()
        return hold_id

    def release_hold(self, hold_id: str, *, authority_code: str) -> bool:
        """Release one hold through a controlled authority action."""
        with self._lock:
            cursor = self._conn.execute(
                """
                UPDATE rights_holds
                SET active=0, released_at=?
                WHERE hold_id=? AND active=1 AND authority_code=?
                """,
                (self._timestamp(), hold_id, _safe_code(authority_code, "authority_code")),
            )
            self._conn.commit()
        return cursor.rowcount == 1

    def active_hold(self, subject_id: str, component_id: str) -> dict[str, Any] | None:
        """Return value-free hold instructions for one component, if active."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT hold_id, component_id, reason_code, authority_code,
                       authority_version, review_at, expires_at
                FROM rights_holds
                WHERE subject_ref=? AND component_id=? AND active=1
                ORDER BY starts_at DESC
                """,
                (self.subject_ref(subject_id), component_id),
            ).fetchall()
        now = self._current_time()
        for row in rows:
            expiry = datetime.fromisoformat(str(row["expires_at"])) if row["expires_at"] else None
            if expiry is None or expiry > now:
                return dict(row)
        return None


class ProcessingGate:
    """One fail-closed decision point for personal-data actions."""

    def __init__(self, store: RightsJobStore) -> None:
        """Decide against the grants and restrictions held by ``store``."""
        self._store = store

    def check(
        self,
        subject_id: str,
        purpose_id: str,
        notice_version: str,
        action: ProcessingAction,
        *,
        requested_subject_id: str | None = None,
    ) -> ProcessingDecision:
        """Evaluate grants and restrictions for one processing request."""
        if requested_subject_id is not None and requested_subject_id != subject_id:
            return self._deny(purpose_id, action, "subject_mismatch")
        purpose = PURPOSES.get(purpose_id)
        if purpose is None:
            return self._deny(purpose_id, action, "unknown_purpose")
        if action not in purpose.allowed_actions:
            return self._deny(purpose_id, action, "unsupported_action")
        if notice_version != purpose.notice_version:
            return self._deny(purpose_id, action, "missing_or_stale_notice")
        retention = RETENTION_PROFILES[purpose.retention_profile]
        if purpose.optional and not retention.approved:
            return self._deny(purpose_id, action, "unapproved_retention")
        restriction = self._store.active_restriction(subject_id, purpose_id)
        if restriction is not None:
            return self._deny(purpose_id, action, restriction)
        if purpose.optional:
            grant_status = self._store.grant_status(subject_id, purpose_id, notice_version)
            if grant_status == GrantStatus.WITHDRAWN:
                return self._deny(purpose_id, action, "withdrawn")
            if grant_status == GrantStatus.EXPIRED:
                return self._deny(purpose_id, action, "expired")
            if grant_status == GrantStatus.MISSING:
                return self._deny(purpose_id, action, "missing_grant")
        return ProcessingDecision(True, "allow", purpose_id, action.value)

    @staticmethod
    def _deny(
        purpose_id: str,
        action: ProcessingAction,
        reason: str,
    ) -> ProcessingDecision:
        """Return a denial carrying only the coded reason."""
        return ProcessingDecision(False, reason, purpose_id, action.value)


class RightsCoordinator:
    """Validate the manifest and run rights work one component at a time."""

    def __init__(self, store: RightsJobStore, adapters: Sequence[RightsAdapter]) -> None:
        """Bind one adapter per manifest component, failing on any drift."""
        self.store = store
        self._adapters = {adapter.component_id: adapter for adapter in adapters}
        if len(self._adapters) != len(adapters):
            raise RuntimeError("duplicate rights adapter component")
        expected = set(COMPONENT_BY_ID)
        actual = set(self._adapters)
        if actual != expected:
            raise RuntimeError(
                f"rights adapter manifest mismatch missing={sorted(expected - actual)} "
                f"surplus={sorted(actual - expected)}"
            )
        stale = [
            adapter.component_id
            for adapter in adapters
            if adapter.manifest_version != MANIFEST_VERSION
        ]
        if stale:
            raise RuntimeError(f"stale rights adapters: {sorted(stale)}")

    def create_job(
        self,
        subject_id: str,
        operation: RightsOperation,
        idempotency_key: str,
    ) -> dict[str, Any]:
        """Create a durable privacy-rights job."""
        return self.store.create_job(subject_id, operation, idempotency_key)

    def run_job(
        self,
        subject_id: str,
        job_id: str,
        *,
        lease_seconds: float = 30.0,
    ) -> RunOutcome | None:
        """Execute a pending privacy-rights job and persist its receipt."""
        job = self.store.get_job(subject_id, job_id)
        if job is None:
            return None
        if job["status"] == JobStatus.COMPLETED.value:
            receipt = self.store.receipt(subject_id, job_id)
            assert receipt is not None
            operation = RightsOperation(job["operation"])
            replay_artifacts = self._rehydrate_artifacts(subject_id, job_id, operation)
            return RunOutcome(receipt, replay_artifacts)
        token = self.store.acquire_lease(
            subject_id,
            job_id,
            lease_seconds=lease_seconds,
        )
        if token is None:
            return None
        operation = RightsOperation(job["operation"])
        if operation == RightsOperation.ERASURE:
            # Capture every component's consent proofs first: once any component erases,
            # the decisions it held are gone (RET-CONSENT-PROOF). A component whose records
            # cannot be read yields no proofs instead of stopping the erasure: the subject's
            # right to erasure outranks the controller's evidence. A failure to store the
            # proofs is not caught; it stops the job like any rights-journal failure.
            for adapter in self._adapters.values():
                collect = getattr(adapter, "consent_proofs", None)
                if not callable(collect):
                    continue
                try:
                    # The adapter contract yields an iterable of proofs; adapters are untyped here.
                    proofs = list(cast(Iterable[Any], collect(subject_id)))
                except Exception:  # adapter boundary, as for process(); nothing is persisted
                    proofs = []
                self.store.retain_consent_proofs(subject_id, job_id, proofs)
            for adapter in self._adapters.values():
                prepare = getattr(adapter, "prepare_erasure", None)
                if callable(prepare):
                    prepare(subject_id, job_id)
        rows = {row["component_id"]: row for row in self.store.component_rows(subject_id, job_id)}
        artifacts: dict[str, Any] = {}
        for component in COMPONENTS:
            current = rows[component.id]
            if current["status"] in _SUCCESS_COMPONENT_STATES:
                artifact = self._rehydrate_artifact(
                    component.id,
                    operation,
                    subject_id,
                    job_id,
                    current["artifact_digest"],
                )
                if artifact is not None:
                    artifacts[component.id] = artifact
                continue
            if operation == RightsOperation.ERASURE:
                hold = self.store.active_hold(subject_id, component.id)
                if hold is not None:
                    try:
                        retire_processing_under_hold(self._adapters[component.id], subject_id)
                        result = AdapterResult(
                            ComponentStatus.RETAINED,
                            f"hold.{hold['reason_code']}",
                            next_review_at=str(hold["review_at"]),
                        )
                    except Exception as exc:
                        result = AdapterResult(
                            ComponentStatus.FAILED,
                            "hold.processing_retirement_failed",
                            exception_code=f"exception.{type(exc).__name__.lower()}",
                            retryable=True,
                        )
                    self.store.record_component(
                        subject_id,
                        job_id,
                        component.id,
                        token,
                        result,
                    )
                    continue
            if operation.value not in component.operations:
                self.store.record_component(
                    subject_id,
                    job_id,
                    component.id,
                    token,
                    AdapterResult(ComponentStatus.NOT_APPLICABLE, "operation.not_supported"),
                )
                continue
            self.store.mark_component_running(subject_id, job_id, component.id, token)
            try:
                result = self._adapters[component.id].process(
                    operation,
                    subject_id,
                    job_id,
                )
            except Exception as exc:  # adapter boundary; messages are never persisted
                result = AdapterResult(
                    ComponentStatus.FAILED,
                    "adapter.exception",
                    exception_code=f"exception.{type(exc).__name__.lower()}",
                    retryable=True,
                )
            if result.artifact is not None:
                artifacts[component.id] = result.artifact
            self.store.record_component(
                subject_id,
                job_id,
                component.id,
                token,
                result,
            )
        receipt = self.store.finalize(subject_id, job_id, token)
        return RunOutcome(receipt, artifacts)

    def _rehydrate_artifacts(
        self,
        subject_id: str,
        job_id: str,
        operation: RightsOperation,
    ) -> dict[str, Any]:
        """Reproduce every digest-bound export artifact of a completed job."""
        rows = self.store.component_rows(subject_id, job_id)
        artifacts: dict[str, Any] = {}
        for row in rows:
            artifact = self._rehydrate_artifact(
                str(row["component_id"]),
                operation,
                subject_id,
                job_id,
                row["artifact_digest"],
            )
            if artifact is not None:
                artifacts[str(row["component_id"])] = artifact
        return artifacts

    def _rehydrate_artifact(
        self,
        component_id: str,
        operation: RightsOperation,
        subject_id: str,
        job_id: str,
        expected_digest: str | None,
    ) -> Any | None:
        """Re-run one export component and require its artifact to match the journal."""
        if expected_digest is None or operation not in {
            RightsOperation.ACCESS,
            RightsOperation.PORTABILITY,
        }:
            return None
        component = COMPONENT_BY_ID[component_id]
        if operation.value not in component.operations:
            raise ArtifactRehydrationError("completed export manifest no longer matches")
        try:
            result = self._adapters[component_id].process(operation, subject_id, job_id)
        except Exception as exc:
            raise ArtifactRehydrationError(
                f"completed export component unavailable: {component_id}"
            ) from exc
        if result.artifact is None or _canonical_digest(result.artifact) != expected_digest:
            raise ArtifactRehydrationError(f"completed export artifact changed: {component_id}")
        return result.artifact


def validate_receipt(receipt: Mapping[str, Any]) -> None:
    """Reject personal-value keys and malformed component status receipts."""
    if receipt.get("schema_version") != RECEIPT_SCHEMA_VERSION:
        raise ValueError("unknown rights receipt schema")

    def walk(value: Any) -> None:
        """Raise on any prohibited key at any nesting depth."""
        if isinstance(value, Mapping):
            for key, nested in value.items():
                if str(key).lower() in _PROHIBITED_RECEIPT_KEYS:
                    raise ValueError(f"prohibited receipt field: {key}")
                walk(nested)
        elif isinstance(value, list):
            for nested in value:
                walk(nested)

    walk(receipt)
    components = receipt.get("components")
    if not isinstance(components, list) or len(components) != len(COMPONENTS):
        raise ValueError("receipt component coverage mismatch")
    ids = [row.get("component_id") for row in components if isinstance(row, Mapping)]
    if ids != [component.id for component in COMPONENTS]:
        raise ValueError("receipt component order mismatch")
    for row in components:
        if row["component_status"] not in {status.value for status in ComponentStatus}:
            raise ValueError("unknown receipt component status")
        action_code = row.get("action_code")
        if action_code is not None:
            _safe_code(str(action_code), "action_code")
        for digest_field in ("artifact_digest", "prior_artifact_digest"):
            digest = row.get(digest_field)
            if digest is not None and not re.fullmatch(r"[0-9a-f]{64}", str(digest)):
                raise ValueError(f"invalid receipt digest field: {digest_field}")


__all__ = [
    "AdapterResult",
    "ArtifactRehydrationError",
    "ComponentStatus",
    "GrantStatus",
    "JobStatus",
    "ProcessingDecision",
    "ProcessingGate",
    "RIGHTS_SCHEMA_VERSION",
    "RECEIPT_SCHEMA_VERSION",
    "RightsAdapter",
    "RightsCoordinator",
    "RightsJobStore",
    "RightsOperation",
    "RunOutcome",
    "validate_receipt",
]
