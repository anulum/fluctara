# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Session history store
"""Transactional encrypted custody for owner-scoped compiled-session history."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import and_, delete, func, or_, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.db.field_seal import (
    EncryptionKeyUnavailable,
    ensure_writable,
    phi_seal_enabled,
    seal,
    unseal,
)
from fluctara.db.models import (
    SessionHistoryAnnotationRecord,
    SessionHistoryRecord,
    SessionHistorySyncRecord,
)
from fluctara.evidence.delivery import derive_delivery_integrity_key
from fluctara.history.contracts import (
    HistoryAnnotation,
    HistoryAnnotationCreate,
    HistoryAnnotationKind,
    HistoryDeletionResult,
    HistorySnapshot,
    HistorySyncAcknowledgement,
    HistoryTombstone,
)
from fluctara.profiles.codec import aware_utc, canonical_json, content_digest


class HistoryNotFoundError(LookupError):
    """A history record is absent, deleted or belongs to another owner."""


class HistoryConflictError(RuntimeError):
    """An idempotency identity or optimistic revision conflicts."""


class HistoryPolicyError(ValueError):
    """History cannot be written without the required privacy controls."""


class HistoryKeyUnavailable(EncryptionKeyUnavailable, HistoryPolicyError):
    """The session history store needs the unset PHI encryption key (server setup)."""


class SessionHistoryStore:
    """Persist encrypted source snapshots and append-only corrected annotations."""

    _LOCK_COUNT = 97
    _locks = tuple(threading.RLock() for _ in range(_LOCK_COUNT))

    def __init__(self, db: Session, *, now: Callable[[], datetime] | None = None) -> None:
        """Configure the session and clock for recording history revisions."""
        self._db = db
        self._now = now or (lambda: datetime.now(UTC))
        self._cursor_key = derive_delivery_integrity_key()

    def create(
        self,
        owner_id: str,
        idempotency_key: str,
        snapshot: HistorySnapshot,
    ) -> tuple[SessionHistoryRecord, HistorySnapshot]:
        """Create or exactly replay one encrypted original session record.

        The idempotency key binds the receipt, command and result. ``recorded_at`` is
        the server's clock at each attempt, so a retry of the same request replays
        the original record instead of reading as different content.
        """
        self._require_encryption()
        request_sha256 = content_digest(
            canonical_json(snapshot.model_dump(mode="json", exclude={"recorded_at"}))
        )
        with self._lock(owner_id, idempotency_key):
            replay = self._record_by_replay(owner_id, idempotency_key)
            if replay is not None:
                if replay.request_sha256 != request_sha256:
                    raise HistoryConflictError(
                        "history idempotency key is bound to different content"
                    )
                return replay, self.snapshot(replay)
            now = aware_utc(self._now())
            row = SessionHistoryRecord(
                history_id=f"history-{uuid.uuid4().hex}",
                owner_id=owner_id,
                idempotency_key=idempotency_key,
                request_sha256=request_sha256,
                snapshot_ciphertext=seal(canonical_json(snapshot)),
                revision=1,
                created_at=now,
                updated_at=now,
            )
            self._db.add(row)
            try:
                self._db.commit()
            except IntegrityError as exc:
                self._db.rollback()
                replay = self._record_by_replay(owner_id, idempotency_key)
                if replay is not None and replay.request_sha256 == request_sha256:
                    return replay, self.snapshot(replay)
                raise HistoryConflictError("session history identity changed concurrently") from exc
            self._db.refresh(row)
            return row, snapshot

    def get(self, owner_id: str, history_id: str) -> SessionHistoryRecord:
        """Return one active record without exposing cross-owner existence."""
        row = self._db.scalar(
            select(SessionHistoryRecord).where(
                SessionHistoryRecord.owner_id == owner_id,
                SessionHistoryRecord.history_id == history_id,
                SessionHistoryRecord.deleted_at.is_(None),
            )
        )
        if row is None:
            raise HistoryNotFoundError("session history not found")
        return row

    def snapshot(self, row: SessionHistoryRecord) -> HistorySnapshot:
        """Authenticate, decrypt and validate one retained source snapshot."""
        if row.snapshot_ciphertext is None:
            raise HistoryNotFoundError("session history was deleted")
        return HistorySnapshot.model_validate_json(unseal(row.snapshot_ciphertext))

    def list_rows(
        self,
        owner_id: str,
        *,
        cursor: str | None,
        limit: int,
        since: datetime | None = None,
    ) -> tuple[tuple[SessionHistoryRecord, ...], str | None]:
        """Return newest active rows, from ``since`` on, using an owner-bound opaque cursor."""
        boundary = self._decode_cursor(owner_id, cursor) if cursor else None
        query = select(SessionHistoryRecord).where(
            SessionHistoryRecord.owner_id == owner_id,
            SessionHistoryRecord.deleted_at.is_(None),
        )
        if since is not None:
            query = query.where(SessionHistoryRecord.created_at >= since)
        if boundary is not None:
            created_at, history_id = boundary
            query = query.where(
                or_(
                    SessionHistoryRecord.created_at < created_at,
                    and_(
                        SessionHistoryRecord.created_at == created_at,
                        SessionHistoryRecord.history_id < history_id,
                    ),
                )
            )
        rows = tuple(
            self._db.scalars(
                query.order_by(
                    SessionHistoryRecord.created_at.desc(),
                    SessionHistoryRecord.history_id.desc(),
                ).limit(limit + 1)
            )
        )
        if len(rows) <= limit:
            return rows, None
        page = rows[:limit]
        last = page[-1]
        return page, self._encode_cursor(owner_id, aware_utc(last.created_at), last.history_id)

    def count_before(self, owner_id: str, moment: datetime) -> int:
        """Count the active rows of an owner that are older than a moment.

        Parameters
        ----------
        owner_id : str
            Account that owns the history.
        moment : datetime
            Aware UTC moment.

        Returns
        -------
        int
            Rows that a list from ``moment`` on leaves out.
        """
        return (
            self._db.scalar(
                select(func.count())
                .select_from(SessionHistoryRecord)
                .where(
                    SessionHistoryRecord.owner_id == owner_id,
                    SessionHistoryRecord.deleted_at.is_(None),
                    SessionHistoryRecord.created_at < moment,
                )
            )
            or 0
        )

    def annotations(
        self, owner_id: str, history_id: str
    ) -> tuple[tuple[HistoryAnnotation, ...], tuple[HistoryAnnotation, ...]]:
        """Return active annotation heads and the complete retained correction chain."""
        rows = tuple(
            self._db.scalars(
                select(SessionHistoryAnnotationRecord)
                .where(
                    SessionHistoryAnnotationRecord.owner_id == owner_id,
                    SessionHistoryAnnotationRecord.history_id == history_id,
                )
                .order_by(
                    SessionHistoryAnnotationRecord.created_at,
                    SessionHistoryAnnotationRecord.annotation_id,
                )
            )
        )
        corrected_by = {
            row.correction_of: row.annotation_id for row in rows if row.correction_of is not None
        }
        history = tuple(self._annotation(row, corrected_by.get(row.annotation_id)) for row in rows)
        active = tuple(item for item in history if item.corrected_by is None)
        return active, history

    def append_annotation(
        self,
        owner_id: str,
        history_id: str,
        expected_revision: int,
        request: HistoryAnnotationCreate,
    ) -> tuple[HistoryAnnotation, int]:
        """Append or replay one annotation while advancing the record revision."""
        self._require_encryption()
        request_sha256 = content_digest(canonical_json(request))
        with self._lock(owner_id, history_id):
            history = self.get(owner_id, history_id)
            replay = self._annotation_by_replay(owner_id, request.idempotency_key)
            if replay is not None:
                if replay.request_sha256 != request_sha256 or replay.history_id != history_id:
                    raise HistoryConflictError(
                        "annotation idempotency key is bound to different content"
                    )
                return (
                    self._annotation(replay, self._corrected_by(replay.annotation_id)),
                    history.revision,
                )
            if history.revision != expected_revision:
                raise HistoryConflictError(
                    f"expected revision {expected_revision}, current revision is {history.revision}"
                )
            if request.correction_of is not None:
                prior = self._db.scalar(
                    select(SessionHistoryAnnotationRecord).where(
                        SessionHistoryAnnotationRecord.owner_id == owner_id,
                        SessionHistoryAnnotationRecord.history_id == history_id,
                        SessionHistoryAnnotationRecord.annotation_id == request.correction_of,
                    )
                )
                if prior is None:
                    raise HistoryNotFoundError("annotation to correct was not found")
                if self._corrected_by(prior.annotation_id) is not None:
                    raise HistoryConflictError("annotation was already corrected")
            now = aware_utc(self._now())
            annotation_id = f"annotation-{uuid.uuid4().hex}"
            row = SessionHistoryAnnotationRecord(
                annotation_id=annotation_id,
                history_id=history_id,
                owner_id=owner_id,
                idempotency_key=request.idempotency_key,
                request_sha256=request_sha256,
                kind=request.kind.value,
                content_ciphertext=seal(canonical_json(request)),
                correction_of=request.correction_of,
                created_at=now,
            )
            next_revision = history.revision + 1
            updated = cast(
                CursorResult[Any],
                self._db.execute(
                    update(SessionHistoryRecord)
                    .where(
                        SessionHistoryRecord.row_id == history.row_id,
                        SessionHistoryRecord.revision == expected_revision,
                        SessionHistoryRecord.deleted_at.is_(None),
                    )
                    .values(revision=next_revision, updated_at=now)
                ),
            )
            if updated.rowcount != 1:
                self._db.rollback()
                raise HistoryConflictError("session history changed concurrently")
            self._db.add(row)
            try:
                self._db.commit()
            except IntegrityError as exc:
                self._db.rollback()
                raise HistoryConflictError("annotation identity changed concurrently") from exc
            return self._annotation(row, None), next_revision

    def delete(
        self,
        owner_id: str,
        history_id: str,
        idempotency_key: str,
        expected_revision: int,
    ) -> HistoryDeletionResult:
        """Redact snapshot and annotation content, retaining only a tombstone."""
        request_sha256 = content_digest(
            canonical_json(
                {
                    "history_id": history_id,
                    "idempotency_key": idempotency_key,
                    "expected_revision": expected_revision,
                }
            )
        )
        with self._lock(owner_id, history_id):
            replay = self._db.scalar(
                select(SessionHistorySyncRecord).where(
                    SessionHistorySyncRecord.owner_id == owner_id,
                    SessionHistorySyncRecord.device_id == "direct-delete",
                    SessionHistorySyncRecord.operation_id == idempotency_key,
                )
            )
            if replay is not None:
                if replay.request_sha256 != request_sha256:
                    raise HistoryConflictError(
                        "deletion idempotency key is bound to different content"
                    )
                return HistoryDeletionResult.model_validate_json(replay.response_json)
            history = self.get(owner_id, history_id)
            if history.revision != expected_revision:
                raise HistoryConflictError(
                    f"expected revision {expected_revision}, current revision is {history.revision}"
                )
            now = aware_utc(self._now())
            next_revision = history.revision + 1
            # The revision read above may already be stale: redact only the revision the
            # caller saw, so a concurrent annotation is refused here rather than overwritten.
            redacted = cast(
                CursorResult[Any],
                self._db.execute(
                    update(SessionHistoryRecord)
                    .where(
                        SessionHistoryRecord.row_id == history.row_id,
                        SessionHistoryRecord.revision == expected_revision,
                        SessionHistoryRecord.deleted_at.is_(None),
                    )
                    .values(
                        snapshot_ciphertext=None,
                        revision=next_revision,
                        updated_at=now,
                        deleted_at=now,
                    )
                ),
            )
            if redacted.rowcount != 1:
                self._db.rollback()
                raise HistoryConflictError("session history changed concurrently")
            deleted_annotations = cast(
                CursorResult[Any],
                self._db.execute(
                    delete(SessionHistoryAnnotationRecord).where(
                        SessionHistoryAnnotationRecord.owner_id == owner_id,
                        SessionHistoryAnnotationRecord.history_id == history_id,
                    )
                ),
            ).rowcount
            result = HistoryDeletionResult(
                history_id=history_id,
                revision=next_revision,
                deleted_annotations=deleted_annotations,
                deleted_at=now,
                retained_boundaries=(
                    "delivery receipt remains in its evidence retention authority",
                    "programme, profile, context and qualification sources are not deleted here",
                ),
            )
            self._db.add(
                SessionHistorySyncRecord(
                    owner_id=owner_id,
                    device_id="direct-delete",
                    operation_id=idempotency_key,
                    request_sha256=request_sha256,
                    response_json=result.model_dump_json(),
                    created_at=now,
                )
            )
            try:
                self._db.commit()
            except IntegrityError as exc:
                self._db.rollback()
                raise HistoryConflictError("deletion changed concurrently") from exc
            return result

    def tombstones(self, owner_id: str) -> tuple[HistoryTombstone, ...]:
        """Return value-free deletion evidence for one owner."""
        rows = self._db.scalars(
            select(SessionHistoryRecord)
            .where(
                SessionHistoryRecord.owner_id == owner_id,
                SessionHistoryRecord.deleted_at.is_not(None),
            )
            .order_by(SessionHistoryRecord.deleted_at, SessionHistoryRecord.history_id)
        )
        return tuple(
            HistoryTombstone(
                history_id=row.history_id,
                revision=row.revision,
                deleted_at=cast(datetime, row.deleted_at),
            )
            for row in rows
        )

    def sync_replay(
        self, owner_id: str, device_id: str, operation_id: str, request_sha256: str
    ) -> HistorySyncAcknowledgement | None:
        """Return an exact persisted offline acknowledgement when already applied."""
        row = self._db.scalar(
            select(SessionHistorySyncRecord).where(
                SessionHistorySyncRecord.owner_id == owner_id,
                SessionHistorySyncRecord.device_id == device_id,
                SessionHistorySyncRecord.operation_id == operation_id,
            )
        )
        if row is None:
            return None
        if row.request_sha256 != request_sha256:
            raise HistoryConflictError("offline operation identity is bound to different content")
        result = HistorySyncAcknowledgement.model_validate_json(row.response_json)
        return result.model_copy(update={"status": "replayed"})

    def remember_sync(
        self,
        owner_id: str,
        device_id: str,
        operation_id: str,
        request_sha256: str,
        result: HistorySyncAcknowledgement,
    ) -> None:
        """Persist one offline acknowledgement for deterministic retry."""
        self._db.add(
            SessionHistorySyncRecord(
                owner_id=owner_id,
                device_id=device_id,
                operation_id=operation_id,
                request_sha256=request_sha256,
                response_json=result.model_dump_json(),
                created_at=aware_utc(self._now()),
            )
        )
        try:
            self._db.commit()
        except IntegrityError as exc:
            self._db.rollback()
            raise HistoryConflictError("offline operation changed concurrently") from exc

    def _annotation(
        self, row: SessionHistoryAnnotationRecord, corrected_by: str | None
    ) -> HistoryAnnotation:
        request = HistoryAnnotationCreate.model_validate_json(unseal(row.content_ciphertext))
        return HistoryAnnotation(
            annotation_id=row.annotation_id,
            kind=HistoryAnnotationKind(row.kind),
            summary=request.summary,
            observed_at=request.observed_at,
            outcome_value=request.outcome_value,
            outcome_unit=request.outcome_unit,
            severity=request.severity,
            correction_of=row.correction_of,
            corrected_by=corrected_by,
            created_at=aware_utc(row.created_at),
        )

    def _corrected_by(self, annotation_id: str) -> str | None:
        return self._db.scalar(
            select(SessionHistoryAnnotationRecord.annotation_id).where(
                SessionHistoryAnnotationRecord.correction_of == annotation_id,
            )
        )

    def _record_by_replay(self, owner_id: str, idempotency_key: str) -> SessionHistoryRecord | None:
        return self._db.scalar(
            select(SessionHistoryRecord).where(
                SessionHistoryRecord.owner_id == owner_id,
                SessionHistoryRecord.idempotency_key == idempotency_key,
            )
        )

    def _annotation_by_replay(
        self, owner_id: str, idempotency_key: str
    ) -> SessionHistoryAnnotationRecord | None:
        return self._db.scalar(
            select(SessionHistoryAnnotationRecord).where(
                SessionHistoryAnnotationRecord.owner_id == owner_id,
                SessionHistoryAnnotationRecord.idempotency_key == idempotency_key,
            )
        )

    def _encode_cursor(self, owner_id: str, created_at: datetime, history_id: str) -> str:
        body = canonical_json(
            {
                "v": 1,
                "owner": self._owner_ref(owner_id),
                "created_at": created_at.isoformat(),
                "history_id": history_id,
            }
        ).encode()
        signature = hmac.new(
            self._cursor_key,
            b"history-cursor-v1\0" + body,
            hashlib.sha256,
        ).digest()
        return base64.urlsafe_b64encode(body + signature).decode().rstrip("=")

    def _decode_cursor(self, owner_id: str, cursor: str) -> tuple[datetime, str]:
        try:
            raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4))
            body, signature = raw[:-32], raw[-32:]
            expected = hmac.new(
                self._cursor_key, b"history-cursor-v1\0" + body, hashlib.sha256
            ).digest()
            if not hmac.compare_digest(signature, expected):
                raise ValueError
            value = cast(dict[str, Any], json.loads(body))
            if value != {
                "v": 1,
                "owner": self._owner_ref(owner_id),
                "created_at": value.get("created_at"),
                "history_id": value.get("history_id"),
            }:
                raise ValueError
            created_at = datetime.fromisoformat(str(value["created_at"]))
            history_id = str(value["history_id"])
            if not history_id or len(history_id) > 128:
                raise ValueError
            return aware_utc(created_at), history_id
        except (KeyError, TypeError, ValueError, json.JSONDecodeError) as exc:
            raise HistoryPolicyError(
                "history cursor is invalid or belongs to another owner"
            ) from exc

    def _owner_ref(self, owner_id: str) -> str:
        return hmac.new(
            self._cursor_key,
            b"history-owner-v1\0" + owner_id.encode(),
            hashlib.sha256,
        ).hexdigest()[:32]

    @classmethod
    def _lock(cls, owner_id: str, identity: str) -> threading.RLock:
        return cls._locks[hash(f"{owner_id}:{identity}") % cls._LOCK_COUNT]

    @staticmethod
    def _require_encryption() -> None:
        ensure_writable()
        if not phi_seal_enabled():
            raise HistoryKeyUnavailable("session history encryption key is required")


def sync_request_digest(value: object) -> str:
    """Return the canonical digest used to bind one offline operation identity."""
    return content_digest(canonical_json(value))


__all__ = [
    "HistoryConflictError",
    "HistoryNotFoundError",
    "HistoryPolicyError",
    "SessionHistoryStore",
    "sync_request_digest",
]
