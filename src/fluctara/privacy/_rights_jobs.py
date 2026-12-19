# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Restart-safe rights jobs, leases, billing snapshots and receipts
"""Restart-safe rights jobs, leases, billing snapshots and receipts."""

from __future__ import annotations

import json
import re
import secrets
import sqlite3
import uuid
from collections.abc import Mapping, Sequence
from typing import Any

from fluctara.db import field_seal
from fluctara.privacy._rights_choices import SubjectChoices
from fluctara.privacy._rights_evidence import RightsEvidence
from fluctara.privacy._rights_proofs import ConsentProofs
from fluctara.privacy._rights_types import (
    _IDEMPOTENCY_KEY,
    _PROGRESS_COMPONENT_STATES,
    _PROHIBITED_RECEIPT_KEYS,
    _SUCCESS_COMPONENT_STATES,
    RECEIPT_SCHEMA_VERSION,
    AdapterResult,
    ComponentStatus,
    JobStatus,
    RightsOperation,
    _canonical_digest,
    _require_component,
    _safe_code,
)
from fluctara.privacy.registry import (
    COMPONENTS,
    MANIFEST_VERSION,
    PURPOSE_REGISTRY_VERSION,
    RETENTION_REGISTRY_VERSION,
)


class RightsJobStore(ConsentProofs, SubjectChoices, RightsEvidence):
    """SQLite job/consent/restriction/tombstone authority.

    The journal deliberately stores subject identifiers internally for exact
    authorization, but its public receipt uses only an HMAC reference. Adapter
    artifacts and personal values are never persisted in this store.
    """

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
