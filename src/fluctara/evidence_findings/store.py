# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Evidence Findings Store
"""Owner-scoped transactional ledger for authenticated finding revisions."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.contracts.evidence_findings import (
    PSEUDONYMISED_SUBJECT_REF,
    ConcernLevel,
    EvidenceFindingCreate,
    EvidenceFindingKind,
    EvidenceFindingRevision,
    EvidenceFindingRevisionCreate,
    FindingContent,
    FindingLifecycle,
    FindingLifecycleChange,
)
from fluctara.db.models import EvidenceFindingHeadRecord, EvidenceFindingRevisionRecord
from fluctara.evidence_findings.integrity import (
    build_revision,
    create_request_digest,
    derive_integrity_key,
    genesis_mac,
    integrity_key_id,
)
from fluctara.evidence_findings.persistence import (
    FindingPersistenceConflict,
    FindingPersistenceError,
    FindingPersistenceLimit,
    calculate_head_mac,
    finding_content,
    persist_change,
    revision_record,
    verify_history,
)
from fluctara.evidence_findings.repository import (
    FindingRepositoryLimit,
    current_findings,
    find_head,
    find_idempotency_head,
    revision_rows,
)


class FindingNotFoundError(LookupError):
    """Finding is absent or belongs to another owner."""


class FindingConflictError(RuntimeError):
    """Idempotency, lifecycle or optimistic revision input conflicts."""


class FindingIntegrityError(RuntimeError):
    """Persisted finding history cannot be authenticated."""


class FindingLimitError(RuntimeError):
    """A bounded query or export limit would be exceeded."""


class EvidenceFindingStore:
    """Relational append-only finding store with authenticated mutable heads."""

    _locks = tuple(threading.RLock() for _ in range(64))
    _MAX_HISTORY = 256
    _MAX_QUERY_SCAN = 1000
    _MAX_AGGREGATE_SCAN = 5000

    def __init__(
        self,
        db: Session,
        *,
        integrity_key: bytes | None = None,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """Bind finding storage to the database, integrity key and clock."""
        self._db = db
        self._key = bytes(integrity_key or derive_integrity_key())
        if len(self._key) < 32:
            raise RuntimeError("evidence finding integrity key must be at least 32 bytes")
        self._key_id = integrity_key_id(self._key)
        self._now = now or (lambda: datetime.now(UTC))

    def _lock(self, owner_id: str, identity: str) -> threading.RLock:
        return self._locks[hash(f"{owner_id}:{identity}") % len(self._locks)]

    def create(
        self,
        owner_id: str,
        operator_id: str,
        request: EvidenceFindingCreate,
    ) -> EvidenceFindingRevision:
        """Create or exactly replay one owner-scoped finding, including intervening commits."""
        request_digest = create_request_digest(request)
        with self._lock(owner_id, request.idempotency_key):
            replay = find_idempotency_head(self._db, owner_id, request.idempotency_key)
            if replay is not None:
                if replay.request_digest != request_digest:
                    raise FindingConflictError("idempotency key conflicts with canonical request")
                return self.get(replay.owner_id, replay.finding_id)
            finding_id = request.finding_id or f"finding-{uuid.uuid4().hex}"
            existing = find_head(self._db, owner_id, finding_id)
            if existing is not None:
                if (
                    existing.idempotency_key == request.idempotency_key
                    and existing.request_digest == request_digest
                ):
                    return self.get(owner_id, existing.finding_id)
                raise FindingConflictError("evidence finding id already exists")
            content = finding_content(request)
            now = self._now()
            revision = build_revision(
                key=self._key,
                finding_id=finding_id,
                revision=1,
                operator_id=operator_id,
                recorded_at=now,
                previous_revision_sha256=None,
                previous_revision_mac=genesis_mac(self._key, finding_id),
                correction_reason=None,
                lifecycle=FindingLifecycle.ACTIVE,
                content=content,
            )
            head = EvidenceFindingHeadRecord(
                owner_id=owner_id,
                finding_id=finding_id,
                idempotency_key=request.idempotency_key,
                request_digest=request_digest,
                subject_ref=content.subject_ref,
                current_revision=1,
                current_digest=revision.finding_sha256,
                current_revision_mac=revision.revision_mac,
                head_mac="0" * 64,
                integrity_key_id=self._key_id,
                created_at=now,
                updated_at=now,
            )
            head.head_mac = calculate_head_mac(self._key, head)
            self._db.add_all((head, revision_record(owner_id, self._key_id, revision)))
            try:
                self._db.commit()
            except IntegrityError as exc:
                self._db.rollback()
                replay = find_idempotency_head(self._db, owner_id, request.idempotency_key)
                if replay is not None and replay.request_digest == request_digest:
                    return self.get(owner_id, replay.finding_id)
                raise FindingConflictError("concurrent evidence finding create conflict") from exc
            return revision

    def revise(
        self,
        owner_id: str,
        operator_id: str,
        finding_id: str,
        request: EvidenceFindingRevisionCreate,
    ) -> EvidenceFindingRevision:
        """Append a content-changing correction after exact compare-and-set."""
        return self._change(
            owner_id,
            operator_id,
            finding_id,
            request.expected_revision,
            request.expected_sha256,
            request.correction_reason,
            FindingLifecycle.CORRECTED,
            finding_content(request),
        )

    def withdraw(
        self,
        owner_id: str,
        operator_id: str,
        finding_id: str,
        request: FindingLifecycleChange,
    ) -> EvidenceFindingRevision:
        """Append a withdrawal tombstone without deleting history."""
        current = self.get(owner_id, finding_id)
        return self._change(
            owner_id,
            operator_id,
            finding_id,
            request.expected_revision,
            request.expected_sha256,
            request.reason_code,
            FindingLifecycle.WITHDRAWN,
            finding_content(current),
        )

    def pseudonymise(
        self,
        owner_id: str,
        operator_id: str,
        finding_id: str,
        request: FindingLifecycleChange,
    ) -> EvidenceFindingRevision:
        """Append a rights tombstone with the subject reference removed."""
        current = self.get(owner_id, finding_id)
        content = finding_content(current)
        payload = content.model_dump(mode="python")
        payload["subject_ref"] = PSEUDONYMISED_SUBJECT_REF
        return self._change(
            owner_id,
            operator_id,
            finding_id,
            request.expected_revision,
            request.expected_sha256,
            request.reason_code,
            FindingLifecycle.PSEUDONYMISED_BY_RIGHTS_REQUEST,
            type(content).model_validate(payload),
        )

    def get(self, owner_id: str, finding_id: str) -> EvidenceFindingRevision:
        """Return the latest revision after authenticating its complete history."""
        return self.history(owner_id, finding_id)[-1]

    def history(self, owner_id: str, finding_id: str) -> tuple[EvidenceFindingRevision, ...]:
        """Return one complete bounded and authenticated finding history."""
        head = find_head(self._db, owner_id, finding_id)
        if head is None:
            raise FindingNotFoundError("evidence finding not found")
        rows = revision_rows(self._db, owner_id, finding_id, self._MAX_HISTORY)
        return self._verified_history(head, rows)

    def _verified_history(
        self, head: EvidenceFindingHeadRecord, rows: tuple[EvidenceFindingRevisionRecord, ...]
    ) -> tuple[EvidenceFindingRevision, ...]:
        """Apply identical size and integrity checks to single and bulk reads."""
        if len(rows) > self._MAX_HISTORY:
            raise FindingLimitError("evidence finding history exceeds export limit")
        try:
            return verify_history(head, rows, self._key, self._key_id)
        except FindingPersistenceError as exc:
            raise FindingIntegrityError(str(exc)) from exc

    def list_current(
        self,
        owner_id: str,
        *,
        kind: EvidenceFindingKind | None = None,
        concern_level: ConcernLevel | None = None,
        limit: int = 100,
    ) -> tuple[EvidenceFindingRevision, ...]:
        """List bounded latest owner findings using exact optional filters."""
        findings = self._current_scan(owner_id, self._MAX_QUERY_SCAN)
        filtered = (
            item
            for item in findings
            if (kind is None or item.kind is kind)
            and (concern_level is None or item.concern_level is concern_level)
        )
        return tuple(list(filtered)[:limit])

    def all_current(self, owner_id: str) -> tuple[EvidenceFindingRevision, ...]:
        """Return a bounded owner set for aggregate and impact projections."""
        return self._current_scan(owner_id, self._MAX_AGGREGATE_SCAN)

    def _change(
        self,
        owner_id: str,
        operator_id: str,
        finding_id: str,
        expected_revision: int,
        expected_digest: str,
        reason: str,
        lifecycle: FindingLifecycle,
        content: FindingContent,
    ) -> EvidenceFindingRevision:
        with self._lock(owner_id, finding_id):
            head = find_head(self._db, owner_id, finding_id, locked=True)
            if head is None:
                raise FindingNotFoundError("evidence finding not found")
            current = self.history(owner_id, finding_id)[-1]
            try:
                return persist_change(
                    self._db,
                    key=self._key,
                    key_id=self._key_id,
                    now=self._now,
                    head=head,
                    current=current,
                    operator_id=operator_id,
                    expected_revision=expected_revision,
                    expected_digest=expected_digest,
                    reason=reason,
                    lifecycle=lifecycle,
                    content=content,
                    maximum_history=self._MAX_HISTORY,
                )
            except FindingPersistenceConflict as exc:
                raise FindingConflictError(str(exc)) from exc
            except FindingPersistenceLimit as exc:
                raise FindingLimitError(str(exc)) from exc

    def _current_scan(self, owner_id: str, maximum: int) -> tuple[EvidenceFindingRevision, ...]:
        def load_batch(
            heads: tuple[EvidenceFindingHeadRecord, ...],
        ) -> tuple[EvidenceFindingRevision, ...] | None:
            # Keep the single-history allocation bound. Never trust head metadata
            # to truncate stored rows, even if every head claims a single revision.
            ids = tuple(head.finding_id for head in heads)
            rows = revision_rows(self._db, owner_id, ids, self._MAX_HISTORY)
            if len(rows) > self._MAX_HISTORY:
                return None
            histories: dict[str, list[EvidenceFindingRevisionRecord]] = {
                identity: [] for identity in ids
            }
            for row in rows:
                histories[row.finding_id].append(row)
            return tuple(
                self._verified_history(head, tuple(histories[head.finding_id]))[-1]
                for head in heads
            )

        try:
            return current_findings(self._db, owner_id, maximum, self.get, batch_loader=load_batch)
        except FindingRepositoryLimit as exc:
            raise FindingLimitError(str(exc)) from exc
