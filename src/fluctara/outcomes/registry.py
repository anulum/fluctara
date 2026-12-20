# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Outcome and Endpoint Registry
"""Owner-scoped immutable outcome-registry history."""

from __future__ import annotations

import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.contracts.outcome_registry import (
    OutcomeRegistryCreate,
    OutcomeRegistryRevision,
    OutcomeRegistryRevisionCreate,
    RegistryContent,
    build_outcome_registry_revision,
)
from fluctara.db.models import OutcomeRegistryRevisionRecord


class OutcomeRegistryNotFoundError(LookupError):
    """Registry is absent or belongs to another owner."""


class OutcomeRegistryConflictError(RuntimeError):
    """Registry identifier, revision or immutable content conflicts."""


class OutcomeRegistryIntegrityError(RuntimeError):
    """Persisted registry content or predecessor chain is invalid."""


class OutcomeRegistry:
    """Relational owner-scoped registry with immutable complete revisions."""

    _LOCK_COUNT = 64
    _locks = tuple(threading.RLock() for _ in range(_LOCK_COUNT))

    def __init__(
        self,
        db: Session,
        *,
        now: Callable[[], datetime] | None = None,
    ) -> None:
        """Configure the database session and clock for outcome revisions."""
        self._db = db
        self._now = now or (lambda: datetime.now(UTC))

    def _lock(self, owner_id: str, registry_id: str) -> threading.RLock:
        return self._locks[hash(f"{owner_id}:{registry_id}") % self._LOCK_COUNT]

    def create(
        self,
        owner_id: str,
        operator_id: str,
        request: OutcomeRegistryCreate,
    ) -> OutcomeRegistryRevision:
        """Create the first immutable revision for one owner."""
        registry_id = request.registry_id or f"outcome-registry-{uuid.uuid4().hex}"
        with self._lock(owner_id, registry_id):
            if self._latest_row(owner_id, registry_id) is not None:
                raise OutcomeRegistryConflictError("outcome registry id already exists")
            content = RegistryContent.model_validate(
                request.model_dump(exclude={"registry_id"}, mode="python")
            )
            revision = build_outcome_registry_revision(
                registry_id=registry_id,
                revision=1,
                operator_id=operator_id,
                created_at=self._now(),
                previous_revision_sha256=None,
                content=content,
            )
            self._persist(owner_id, revision)
            return revision

    def revise(
        self,
        owner_id: str,
        operator_id: str,
        registry_id: str,
        request: OutcomeRegistryRevisionCreate,
    ) -> OutcomeRegistryRevision:
        """Append an exact successor after optimistic revision validation."""
        with self._lock(owner_id, registry_id):
            current = self._latest(owner_id, registry_id)
            if current.revision != request.expected_revision:
                raise OutcomeRegistryConflictError(
                    f"expected revision {request.expected_revision}, current revision is "
                    f"{current.revision}"
                )
            content = RegistryContent.model_validate(
                request.model_dump(exclude={"expected_revision"}, mode="python")
            )
            if content.model_dump(mode="json") == RegistryContent.model_validate(
                current.model_dump(
                    include={"context_of_use", "outcomes", "analyses", "provenance_refs"}
                )
            ).model_dump(mode="json"):
                raise OutcomeRegistryConflictError(
                    "registry revision must change canonical content"
                )
            revision = build_outcome_registry_revision(
                registry_id=registry_id,
                revision=current.revision + 1,
                operator_id=operator_id,
                created_at=self._now(),
                previous_revision_sha256=current.registry_sha256,
                content=content,
            )
            self._persist(owner_id, revision)
            return revision

    def get(self, owner_id: str, registry_id: str) -> OutcomeRegistryRevision:
        """Return the latest owner-scoped registry revision."""
        with self._lock(owner_id, registry_id):
            return self._latest(owner_id, registry_id)

    def history(
        self,
        owner_id: str,
        registry_id: str,
    ) -> tuple[OutcomeRegistryRevision, ...]:
        """Return every immutable revision after verifying the full chain."""
        rows = (
            self._db.query(OutcomeRegistryRevisionRecord)
            .filter(
                OutcomeRegistryRevisionRecord.owner_id == owner_id,
                OutcomeRegistryRevisionRecord.registry_id == registry_id,
            )
            .order_by(OutcomeRegistryRevisionRecord.revision)
            .all()
        )
        if not rows:
            raise OutcomeRegistryNotFoundError("outcome registry not found")
        revisions = tuple(self._decode(row) for row in rows)
        self._verify_chain(revisions)
        return revisions

    def list(
        self,
        owner_id: str,
        *,
        context_of_use: str | None = None,
    ) -> tuple[OutcomeRegistryRevision, ...]:
        """List latest owned registries, optionally by exact context of use."""
        latest_versions = (
            self._db.query(
                OutcomeRegistryRevisionRecord.registry_id.label("registry_id"),
                func.max(OutcomeRegistryRevisionRecord.revision).label("revision"),
            )
            .filter(OutcomeRegistryRevisionRecord.owner_id == owner_id)
            .group_by(OutcomeRegistryRevisionRecord.registry_id)
            .subquery()
        )
        query = (
            self._db.query(OutcomeRegistryRevisionRecord)
            .join(
                latest_versions,
                (OutcomeRegistryRevisionRecord.registry_id == latest_versions.c.registry_id)
                & (OutcomeRegistryRevisionRecord.revision == latest_versions.c.revision),
            )
            .filter(OutcomeRegistryRevisionRecord.owner_id == owner_id)
        )
        if context_of_use is not None:
            query = query.filter(OutcomeRegistryRevisionRecord.context_of_use == context_of_use)
        rows = query.order_by(OutcomeRegistryRevisionRecord.registry_id).all()
        revisions = tuple(self._decode(row) for row in rows)
        for revision in revisions:
            self.history(owner_id, revision.registry_id)
        return revisions

    def verify(self, owner_id: str, registry_id: str) -> bool:
        """Verify canonical digests and predecessor links for one registry."""
        self.history(owner_id, registry_id)
        return True

    def _latest(self, owner_id: str, registry_id: str) -> OutcomeRegistryRevision:
        row = self._latest_row(owner_id, registry_id)
        if row is None:
            raise OutcomeRegistryNotFoundError("outcome registry not found")
        revision = self._decode(row)
        self.history(owner_id, registry_id)
        return revision

    def _latest_row(
        self,
        owner_id: str,
        registry_id: str,
    ) -> OutcomeRegistryRevisionRecord | None:
        return (
            self._db.query(OutcomeRegistryRevisionRecord)
            .filter(
                OutcomeRegistryRevisionRecord.owner_id == owner_id,
                OutcomeRegistryRevisionRecord.registry_id == registry_id,
            )
            .order_by(OutcomeRegistryRevisionRecord.revision.desc())
            .first()
        )

    @staticmethod
    def _decode(row: OutcomeRegistryRevisionRecord) -> OutcomeRegistryRevision:
        try:
            revision = OutcomeRegistryRevision.model_validate_json(row.registry_json)
        except ValueError as exc:
            raise OutcomeRegistryIntegrityError("persisted registry content is invalid") from exc
        if revision.registry_sha256 != row.registry_sha256:
            raise OutcomeRegistryIntegrityError("persisted registry digest differs from its row")
        return revision

    @staticmethod
    def _verify_chain(revisions: tuple[OutcomeRegistryRevision, ...]) -> None:
        previous: str | None = None
        for expected_revision, revision in enumerate(revisions, start=1):
            if revision.revision != expected_revision:
                raise OutcomeRegistryIntegrityError("registry revision sequence is incomplete")
            if revision.previous_revision_sha256 != previous:
                raise OutcomeRegistryIntegrityError("registry predecessor digest is invalid")
            previous = revision.registry_sha256

    def _persist(self, owner_id: str, revision: OutcomeRegistryRevision) -> None:
        self._db.add(
            OutcomeRegistryRevisionRecord(
                owner_id=owner_id,
                registry_id=revision.registry_id,
                revision=revision.revision,
                context_of_use=revision.context_of_use,
                registry_sha256=revision.registry_sha256,
                registry_json=revision.model_dump_json(by_alias=True),
                created_at=revision.created_at,
            )
        )
        try:
            self._db.commit()
        except IntegrityError as exc:
            self._db.rollback()
            raise OutcomeRegistryConflictError("concurrent outcome registry conflict") from exc
