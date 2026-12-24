# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Shared SQLite connection, schema and clock for rights operations
"""Shared SQLite connection, schema and clock for rights operations."""

from __future__ import annotations

import hashlib
import hmac
import sqlite3
import threading
from collections.abc import Callable
from datetime import datetime
from pathlib import Path

from fluctara.config import is_production, privacy_hmac_key
from fluctara.platform.sqlite_paths import close_with_owner
from fluctara.privacy import consent_proof
from fluctara.privacy._rights_types import (
    RIGHTS_SCHEMA_VERSION,
    _utc_now,
)
from fluctara.privacy.suite import _default_hmac_key


class RightsDatabase:
    """Own the single journal connection and lock shared by every rights operation."""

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
                CREATE TABLE IF NOT EXISTS rights_pending_cleanup (
                    subject_id TEXT NOT NULL,
                    purpose_id TEXT NOT NULL,
                    requested_at TEXT NOT NULL,
                    PRIMARY KEY(subject_id, purpose_id)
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
                CREATE INDEX IF NOT EXISTS idx_rights_denials
                    ON rights_grants(subject_id, purpose_id, sequence DESC) WHERE granted=0;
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
