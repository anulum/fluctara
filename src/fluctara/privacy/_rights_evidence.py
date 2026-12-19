# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Keep rectification evidence, erasure tombstones and legal holds
"""Keep rectification evidence, erasure tombstones and legal holds."""

from __future__ import annotations

import json
import uuid
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from fluctara.privacy._rights_db import RightsDatabase
from fluctara.privacy._rights_types import (
    RightsOperation,
    _canonical_digest,
    _require_component,
    _safe_code,
)


class RightsEvidence(RightsDatabase):
    """Keep rectification evidence, erasure tombstones and legal holds."""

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
