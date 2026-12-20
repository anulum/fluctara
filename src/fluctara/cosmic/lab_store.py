# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Experimental Lab store
"""Transactional encrypted custody for owner-scoped COSMIC explorations."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from fluctara.cosmic.lab_contracts import (
    LabDeletionRequest,
    LabDeletionResult,
    LabExploration,
    LabExplorationCreate,
    LabExplorationPage,
    LabExplorationRevise,
    LabExplorationSnapshot,
)
from fluctara.db.field_seal import (
    EncryptionKeyUnavailable,
    ensure_writable,
    phi_seal_enabled,
    seal,
    unseal,
)
from fluctara.db.models import (
    CosmicLabExplorationRecord,
    CosmicLabRevisionRecord,
    CosmicLabTombstoneRecord,
)
from fluctara.profiles.codec import aware_utc, canonical_json, content_digest


class LabNotFoundError(LookupError):
    """An exploration is absent or belongs to another owner."""


class LabConflictError(RuntimeError):
    """An idempotency key or optimistic revision conflicts."""


class LabPolicyError(RuntimeError):
    """Private Lab content cannot be retained without encryption."""


class LabKeyUnavailable(EncryptionKeyUnavailable, LabPolicyError):
    """The Experimental Lab store needs the unset PHI encryption key (server setup)."""


class CosmicLabStore:
    """Persist stable exploration roots and immutable encrypted revisions."""

    _LOCK_COUNT = 97
    _locks = tuple(threading.RLock() for _ in range(_LOCK_COUNT))

    def __init__(self, db: Session, *, now: Callable[[], datetime] | None = None) -> None:
        """Bind exploration history to its database session and revision clock."""
        self._db = db
        self._now = now or (lambda: datetime.now(UTC))

    def create(self, owner_id: str, request: LabExplorationCreate) -> LabExploration:
        """Create or exactly replay one private exploration."""
        self._require_encryption()
        request_sha256 = content_digest(canonical_json(request))
        with self._lock(owner_id, request.idempotency_key):
            replay = self._revision_by_replay(owner_id, request.idempotency_key)
            if replay is not None:
                if replay.request_sha256 != request_sha256:
                    raise LabConflictError("Lab idempotency key is bound to different content")
                root = self._root(owner_id, replay.exploration_id)
                return self._view(root, replay)
            now = aware_utc(self._now())
            exploration_id = f"lab-{uuid.uuid4().hex}"
            snapshot = LabExplorationSnapshot(content=request.content)
            snapshot_json = canonical_json(snapshot)
            root = CosmicLabExplorationRecord(
                exploration_id=exploration_id,
                owner_id=owner_id,
                current_revision=1,
                created_at=now,
                updated_at=now,
            )
            revision = CosmicLabRevisionRecord(
                exploration_id=exploration_id,
                owner_id=owner_id,
                revision=1,
                idempotency_key=request.idempotency_key,
                request_sha256=request_sha256,
                content_sha256=content_digest(snapshot_json),
                snapshot_ciphertext=seal(snapshot_json),
                created_at=now,
            )
            self._db.add_all((root, revision))
            self._db.commit()
            self._db.refresh(root)
            self._db.refresh(revision)
            return self._view(root, revision)

    def list(self, owner_id: str, *, limit: int = 50) -> LabExplorationPage:
        """List only the caller's current explorations, newest first."""
        roots = tuple(
            self._db.scalars(
                select(CosmicLabExplorationRecord)
                .where(CosmicLabExplorationRecord.owner_id == owner_id)
                .order_by(
                    CosmicLabExplorationRecord.updated_at.desc(),
                    CosmicLabExplorationRecord.exploration_id.desc(),
                )
                .limit(limit)
            )
        )
        items = tuple(self._view(root, self._current_revision(root)) for root in roots)
        return LabExplorationPage(items=items, count=len(items))

    def get(self, owner_id: str, exploration_id: str) -> LabExploration:
        """Return the caller's current revision without leaking foreign existence."""
        root = self._root(owner_id, exploration_id)
        return self._view(root, self._current_revision(root))

    def revise(
        self,
        owner_id: str,
        exploration_id: str,
        expected_revision: int,
        request: LabExplorationRevise,
    ) -> LabExploration:
        """Append one immutable replacement under optimistic revision control."""
        self._require_encryption()
        request_sha256 = content_digest(canonical_json(request))
        with self._lock(owner_id, exploration_id):
            replay = self._revision_by_replay(owner_id, request.idempotency_key)
            if replay is not None:
                if (
                    replay.exploration_id != exploration_id
                    or replay.request_sha256 != request_sha256
                ):
                    raise LabConflictError("Lab idempotency key is bound to different content")
                return self._view(self._root(owner_id, exploration_id), replay)
            root = self._root(owner_id, exploration_id)
            if root.current_revision != expected_revision:
                raise LabConflictError("Lab exploration revision changed")
            now = aware_utc(self._now())
            next_revision = expected_revision + 1
            snapshot = LabExplorationSnapshot(content=request.content)
            snapshot_json = canonical_json(snapshot)
            revision = CosmicLabRevisionRecord(
                exploration_id=exploration_id,
                owner_id=owner_id,
                revision=next_revision,
                idempotency_key=request.idempotency_key,
                request_sha256=request_sha256,
                content_sha256=content_digest(snapshot_json),
                snapshot_ciphertext=seal(snapshot_json),
                created_at=now,
            )
            root.current_revision = next_revision
            root.updated_at = now
            self._db.add(revision)
            self._db.commit()
            self._db.refresh(root)
            self._db.refresh(revision)
            return self._view(root, revision)

    def revisions(self, owner_id: str, exploration_id: str) -> tuple[LabExploration, ...]:
        """Return all immutable revisions for owner export in ascending order."""
        root = self._root(owner_id, exploration_id)
        rows = tuple(
            self._db.scalars(
                select(CosmicLabRevisionRecord)
                .where(
                    CosmicLabRevisionRecord.owner_id == owner_id,
                    CosmicLabRevisionRecord.exploration_id == exploration_id,
                )
                .order_by(CosmicLabRevisionRecord.revision)
            )
        )
        return tuple(self._view(root, row) for row in rows)

    def revision(self, owner_id: str, exploration_id: str, revision: int) -> LabExploration:
        """Resolve one exact owned revision without loading its full history.

        Parameters
        ----------
        owner_id : str
            Authenticated account; foreign identities remain indistinguishable
            from missing explorations.
        exploration_id : str
            Stable exploration root identifier.
        revision : int
            Exact immutable revision number, never replaced by the latest.

        Returns
        -------
        LabExploration
            Original encrypted snapshot projected through existing custody.

        Raises
        ------
        LabNotFoundError
            The root or exact owned revision does not exist.
        """
        root = self._root(owner_id, exploration_id)
        row = self._db.scalar(
            select(CosmicLabRevisionRecord).where(
                CosmicLabRevisionRecord.owner_id == owner_id,
                CosmicLabRevisionRecord.exploration_id == exploration_id,
                CosmicLabRevisionRecord.revision == revision,
            )
        )
        if row is None:
            raise LabNotFoundError("Lab revision not found")
        return self._view(root, row)

    def delete(
        self,
        owner_id: str,
        exploration_id: str,
        request: LabDeletionRequest,
    ) -> LabDeletionResult:
        """Erase all private values and retain only replayable value-free evidence."""
        request_sha256 = content_digest(canonical_json(request))
        with self._lock(owner_id, exploration_id):
            replay = self._tombstone_by_replay(owner_id, request.idempotency_key)
            if replay is not None:
                if (
                    replay.exploration_id != exploration_id
                    or replay.request_sha256 != request_sha256
                ):
                    raise LabConflictError("Lab deletion key is bound to another request")
                return self._deletion_result(replay)
            root = self._root(owner_id, exploration_id)
            if root.current_revision != request.expected_revision:
                raise LabConflictError("Lab exploration revision changed")
            final = self._current_revision(root)
            deleted_at = aware_utc(self._now())
            tombstone = CosmicLabTombstoneRecord(
                exploration_id=exploration_id,
                owner_id=owner_id,
                idempotency_key=request.idempotency_key,
                request_sha256=request_sha256,
                deleted_revisions=root.current_revision,
                final_content_sha256=final.content_sha256,
                deleted_at=deleted_at,
            )
            self._db.execute(
                delete(CosmicLabRevisionRecord).where(
                    CosmicLabRevisionRecord.owner_id == owner_id,
                    CosmicLabRevisionRecord.exploration_id == exploration_id,
                )
            )
            self._db.delete(root)
            self._db.add(tombstone)
            self._db.commit()
            self._db.refresh(tombstone)
            return self._deletion_result(tombstone)

    def _root(self, owner_id: str, exploration_id: str) -> CosmicLabExplorationRecord:
        root = self._db.scalar(
            select(CosmicLabExplorationRecord)
            .where(
                CosmicLabExplorationRecord.owner_id == owner_id,
                CosmicLabExplorationRecord.exploration_id == exploration_id,
            )
            .with_for_update()
        )
        if root is None:
            raise LabNotFoundError("Lab exploration not found")
        return root

    def _current_revision(self, root: CosmicLabExplorationRecord) -> CosmicLabRevisionRecord:
        row = self._db.scalar(
            select(CosmicLabRevisionRecord).where(
                CosmicLabRevisionRecord.owner_id == root.owner_id,
                CosmicLabRevisionRecord.exploration_id == root.exploration_id,
                CosmicLabRevisionRecord.revision == root.current_revision,
            )
        )
        if row is None:
            raise LabPolicyError("Lab revision custody is incomplete")
        return row

    def _revision_by_replay(
        self, owner_id: str, idempotency_key: str
    ) -> CosmicLabRevisionRecord | None:
        return self._db.scalar(
            select(CosmicLabRevisionRecord).where(
                CosmicLabRevisionRecord.owner_id == owner_id,
                CosmicLabRevisionRecord.idempotency_key == idempotency_key,
            )
        )

    def _tombstone_by_replay(
        self, owner_id: str, idempotency_key: str
    ) -> CosmicLabTombstoneRecord | None:
        return self._db.scalar(
            select(CosmicLabTombstoneRecord).where(
                CosmicLabTombstoneRecord.owner_id == owner_id,
                CosmicLabTombstoneRecord.idempotency_key == idempotency_key,
            )
        )

    @staticmethod
    def _view(root: CosmicLabExplorationRecord, row: CosmicLabRevisionRecord) -> LabExploration:
        snapshot = LabExplorationSnapshot.model_validate_json(unseal(row.snapshot_ciphertext))
        return LabExploration(
            exploration_id=root.exploration_id,
            revision=row.revision,
            revision_count=root.current_revision,
            snapshot=snapshot,
            content_sha256=row.content_sha256,
            created_at=aware_utc(root.created_at),
            updated_at=aware_utc(row.created_at),
        )

    @staticmethod
    def _deletion_result(row: CosmicLabTombstoneRecord) -> LabDeletionResult:
        return LabDeletionResult(
            exploration_id=row.exploration_id,
            deleted_revisions=row.deleted_revisions,
            final_content_sha256=row.final_content_sha256,
            deleted_at=aware_utc(row.deleted_at),
        )

    @classmethod
    def _lock(cls, owner_id: str, identity: str) -> threading.RLock:
        return cls._locks[hash(f"{owner_id}:{identity}") % cls._LOCK_COUNT]

    @staticmethod
    def _require_encryption() -> None:
        ensure_writable()
        if not phi_seal_enabled():
            raise LabKeyUnavailable("Experimental Lab encryption key is required")


__all__ = [
    "CosmicLabStore",
    "LabConflictError",
    "LabNotFoundError",
    "LabPolicyError",
]
