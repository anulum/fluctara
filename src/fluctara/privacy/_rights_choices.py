# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Record grants and restrictions and purge both atomically
"""Record grants and restrictions and purge both atomically."""

from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from typing import Any

from fluctara.privacy._pending_cleanup import CleanupJournal
from fluctara.privacy._rights_types import (
    GrantStatus,
    _safe_code,
)
from fluctara.privacy.consent_proof import ConsentProof
from fluctara.privacy.registry import (
    PURPOSES,
    notice_version_for,
)


class SubjectChoices(CleanupJournal):
    """Record grants and restrictions and purge both atomically."""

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
        erase_on_denial: bool = False,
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
        with self._lock, self._conn:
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
            if erase_on_denial and not granted:
                self._enqueue_cleanup(subject_id, purpose_id)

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

    @contextmanager
    def hold_choices_for_write(self) -> Iterator[None]:
        """Order a final choice check and a short external write before competing decisions.

        Reserve the journal writer across processes, including in WAL mode.
        Callers must check the grant again inside this block and must not
        write to the journal or do signal processing while holding it.
        """
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                yield
            finally:
                self._conn.rollback()

    def latest_grant_sequence(self, subject_id: str, purpose_id: str) -> int | None:
        """Identify a decision across retries, including choices recorded at the same time."""
        with self._lock:
            row = self._conn.execute(
                """
                SELECT sequence FROM rights_grants WHERE subject_id=? AND purpose_id=?
                ORDER BY sequence DESC LIMIT 1
                """,
                (subject_id, purpose_id),
            ).fetchone()
        return int(row["sequence"]) if row is not None else None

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
        return self._status(row, notice_version)

    def _status(self, row: sqlite3.Row | None, notice_version: str) -> GrantStatus:
        """Apply the same notice and expiry rules to ordinary and reserved writes."""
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

    def write_choice(
        self, subject_id: str, purpose_id: str, notice_version: str
    ) -> tuple[GrantStatus, str | None, int | None]:
        """Read a decision, restrictions and the last denial in one journal snapshot.

        Parameters
        ----------
        subject_id : str
            Authenticated owner of the destination.
        purpose_id : str
            Purpose under which the data was submitted.
        notice_version : str
            Notice required for the operation.

        Returns
        -------
        tuple[GrantStatus, str | None, int | None]
            Current status, active restriction and last denial sequence.
            Refreshing a grant leaves the sequence unchanged.
        """
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT g.granted, g.notice_version, g.expires_at, d.denial,
                       r.purpose_id, r.kind, r.active
                FROM (
                    SELECT MAX(sequence) AS denial FROM rights_grants
                    WHERE subject_id=:owner AND purpose_id=:purpose AND granted=0
                ) AS d
                LEFT JOIN rights_grants AS g ON g.sequence=(
                    SELECT sequence FROM rights_grants
                    WHERE subject_id=:owner AND purpose_id=:purpose
                    ORDER BY sequence DESC LIMIT 1
                )
                LEFT JOIN rights_restrictions AS r ON r.subject_id=:owner
                    AND r.purpose_id IN (:purpose, '*')
                ORDER BY r.created_at DESC, r.rowid DESC
                """,
                {"owner": subject_id, "purpose": purpose_id},
            ).fetchall()
        # MAX and the left joins also yield one row for a new account.
        row = rows[0]
        restriction = self._restriction(rows) if row["kind"] is not None else None
        return self._status(row, notice_version), restriction, row["denial"]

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
        return self._restriction(rows)

    @staticmethod
    def _restriction(rows: list[sqlite3.Row]) -> str | None:
        """Resolve the newest setting per purpose and kind in descending journal order."""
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
                self._conn.execute(
                    "DELETE FROM rights_pending_cleanup WHERE subject_id=?", (subject_id,)
                )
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
