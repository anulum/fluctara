# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Relational mapping for personal experiment studies
"""Private owner-scoped row access and contract reconstruction."""

from __future__ import annotations

import json
from datetime import UTC, datetime

from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.orm import Session

from fluctara.contracts.blinded_study import AllocationReveal, PlaybackReceipt
from fluctara.contracts.self_tracking_results import (
    PeriodObservation,
    StudyEvent,
    StudySnapshot,
)
from fluctara.contracts.self_tracking_study import StudyProtocol, StudyStatus
from fluctara.db import field_seal
from fluctara.db.models import (
    SelfTrackingEventRecord,
    SelfTrackingPeriodRecord,
    SelfTrackingStudyRecord,
)

_ADVISORY_NAMESPACE = 5523540
"""PostgreSQL advisory-lock namespace that orders one account's study writes and erasure."""


class StudyNotFoundError(LookupError):
    """Study is absent or belongs to a different owner."""


class StudyConflictError(RuntimeError):
    """Immutable content or current lifecycle conflicts with a mutation."""


def seal_phi_json(raw: str) -> str:
    """Seal a JSON payload at rest when PHI encryption is enabled; fail closed in production."""
    field_seal.ensure_writable()
    if field_seal.phi_seal_enabled():
        return field_seal.seal(raw)
    return raw


def canonical_json(value: BaseModel) -> str:
    """Serialize contracts consistently for immutable relational storage."""
    payload = value.model_dump(mode="json", by_alias=True)
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), default=str)


def utc(value: datetime) -> datetime:
    """Restore UTC awareness stripped by SQLite datetime round-trips."""
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


class StudyPersistence:
    """Private persistence seam shared by the public study store."""

    def __init__(self, db: Session) -> None:
        """Attach study persistence to the active database session."""
        self._db = db

    def reserve_subject(self, owner_id: str) -> None:
        """Hold the account's study write reservation until the request commits or rolls back.

        Taken before the biometric choice is checked, so a health record admitted under the
        choice cannot land after a withdrawal has erased the account's records. SQLite begins
        an immediate transaction after closing an idle read; PostgreSQL takes a
        transaction-scoped advisory lock per account.

        Parameters
        ----------
        owner_id : str
            Account whose studies the caller is about to change.
        """
        if self._db.get_bind().dialect.name != "sqlite":
            self._db.execute(
                text("SELECT pg_advisory_xact_lock(:namespace, hashtext(:subject))"),
                {"namespace": _ADVISORY_NAMESPACE, "subject": owner_id},
            )
            return
        if self._db.in_transaction() and not (self._db.new or self._db.dirty or self._db.deleted):
            open_conn = self._db.connection().connection.dbapi_connection
            if open_conn is not None and getattr(open_conn, "in_transaction", False):
                return  # A write transaction already holds SQLite's write lock.
            self._db.rollback()  # Close an idle read so the reservation starts the transaction.
        conn = self._db.connection()
        dbapi_conn = conn.connection.dbapi_connection
        if dbapi_conn is not None and not getattr(dbapi_conn, "in_transaction", False):
            conn.exec_driver_sql("BEGIN IMMEDIATE")

    def _study_row(self, owner_id: str, study_id: str) -> SelfTrackingStudyRecord:
        row = (
            self._db.query(SelfTrackingStudyRecord)
            .filter_by(owner_id=owner_id, study_id=study_id)
            .one_or_none()
        )
        if row is None:
            raise StudyNotFoundError("self-tracking study not found")
        return row

    def _period_row(
        self, owner_id: str, study_id: str, period_index: int
    ) -> SelfTrackingPeriodRecord:
        row = (
            self._db.query(SelfTrackingPeriodRecord)
            .filter_by(owner_id=owner_id, study_id=study_id, period_index=period_index)
            .one_or_none()
        )
        if row is None:
            raise StudyNotFoundError("study period not found")
        return row

    def _snapshot(self, row: SelfTrackingStudyRecord) -> StudySnapshot:
        periods = (
            self._db.query(SelfTrackingPeriodRecord)
            .filter_by(owner_id=row.owner_id, study_id=row.study_id)
            .order_by(SelfTrackingPeriodRecord.period_index)
            .all()
        )
        events = (
            self._db.query(SelfTrackingEventRecord)
            .filter_by(owner_id=row.owner_id, study_id=row.study_id)
            .order_by(SelfTrackingEventRecord.occurred_at, SelfTrackingEventRecord.event_id)
            .all()
        )
        return StudySnapshot(
            protocol=StudyProtocol.model_validate_json(row.protocol_json),
            status=StudyStatus(row.status),
            observations=tuple(
                PeriodObservation.model_validate_json(field_seal.unseal(item.observation_json))
                for item in periods
                if item.observation_json is not None
            ),
            events=tuple(
                StudyEvent.model_validate_json(field_seal.unseal(item.event_json))
                for item in events
            ),
            stopped_reason=row.stopped_reason,
            updated_at=utc(row.updated_at),
            playbacks=tuple(
                PlaybackReceipt.model_validate_json(field_seal.unseal(item.playback_json))
                for item in periods
                if item.playback_json is not None
            ),
            allocation=self._revealed(row),
        )

    @staticmethod
    def _revealed(row: SelfTrackingStudyRecord) -> AllocationReveal | None:
        """Return a double-blind study's allocation once it is completed or stopped."""
        if row.allocation_json is None or row.status == StudyStatus.ACTIVE.value:
            return None
        return AllocationReveal.model_validate_json(field_seal.unseal(row.allocation_json))

    def _append_event(self, owner_id: str, study_id: str, event: StudyEvent) -> None:
        self._db.add(
            SelfTrackingEventRecord(
                owner_id=owner_id,
                study_id=study_id,
                event_id=event.event_id,
                event_json=seal_phi_json(canonical_json(event)),
                occurred_at=event.occurred_at,
            )
        )

    def _require_active_and_digest(
        self, study: SelfTrackingStudyRecord, protocol_sha256: str
    ) -> None:
        if study.status != StudyStatus.ACTIVE.value:
            raise StudyConflictError("study is not active")
        if study.protocol_sha256 != protocol_sha256:
            raise StudyConflictError("protocol digest does not match the frozen study")

    def _commit(self, message: str) -> None:
        del message
        self._db.commit()
