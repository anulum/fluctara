# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Transactional Studio project store
"""Transactional encrypted Studio revisions with database compare-and-swap."""

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from pydantic import BaseModel, ConfigDict, ValidationError
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from fluctara.contracts.studio_project import (
    CreateStudioProject,
    PortableStudioDocument,
    ReviseStudioProject,
    StudioDocument,
    StudioProjectContent,
    portable_studio_document,
)
from fluctara.db.field_seal import PHISealCorruption, phi_seal_enabled, seal, unseal
from fluctara.db.models import StudioProjectRecord, StudioRevisionRecord
from fluctara.studio.validation import normalize_studio_settings


class StudioConflict(RuntimeError):
    """The observed revision or operation identity no longer matches stored state."""


class StudioNotFound(LookupError):
    """A project or revision is absent from the caller's private namespace."""


class StudioPolicyError(RuntimeError):
    """Writes are disabled or private content cannot be encrypted."""


@dataclass(frozen=True)
class StudioRevision:
    """One committed project revision, independent of later mutable head changes."""

    project_id: str
    revision: int
    content: StudioDocument
    sha256: str


class _SealedRevision(BaseModel):
    """Bind the versioned portable payload to its encrypted owner and revision custody."""

    model_config = ConfigDict(extra="forbid", strict=True)
    owner_id: str
    project_id: str
    revision: int
    portable: PortableStudioDocument


class StudioStore:
    """Own commits/rollbacks in a dedicated session; never share it with unrelated writes."""

    def __init__(self, db: Session, *, writes_enabled: bool = True) -> None:
        """Bind one dedicated database session and its explicit storage admission."""
        self._db = db
        self._writes_enabled = writes_enabled

    def create(self, owner_id: str, request: CreateStudioProject) -> StudioRevision:
        """Create a private root or replay the exact original operation."""
        self._require_writes()
        digest = self._request_digest("create", request)
        replay = self._replay(owner_id, request.idempotency_key, digest)
        if replay is not None:
            return replay
        project_id = "studio-" + uuid.uuid4().hex
        now = datetime.now(UTC)
        row = self._revision(owner_id, project_id, 1, request, digest, now)
        try:
            self._db.add(
                StudioProjectRecord(
                    owner_id=owner_id,
                    project_id=project_id,
                    current_revision=1,
                    created_at=now,
                    updated_at=now,
                )
            )
            self._db.flush()
            self._db.add(row)
            self._db.commit()
        except IntegrityError:
            self._db.rollback()
            replay = self._replay(owner_id, request.idempotency_key, digest)
            if replay is not None:
                return replay
            raise
        return self._view(row)

    def revise(
        self, owner_id: str, project_id: str, request: ReviseStudioProject
    ) -> StudioRevision:
        """Append only if the database still holds the caller's observed head."""
        self._require_writes()
        digest = self._request_digest("revise:" + project_id, request)
        replay = self._replay(owner_id, request.idempotency_key, digest)
        if replay is not None:
            return replay
        now = datetime.now(UTC)
        row = self._revision(
            owner_id, project_id, request.expected_revision + 1, request, digest, now
        )
        try:
            changed = self._db.scalar(
                update(StudioProjectRecord)
                .where(
                    StudioProjectRecord.owner_id == owner_id,
                    StudioProjectRecord.project_id == project_id,
                    StudioProjectRecord.current_revision == request.expected_revision,
                    StudioProjectRecord.deleted_at.is_(None),
                )
                .values(current_revision=row.revision, updated_at=now)
                .returning(StudioProjectRecord.project_id)
            )
            if changed is None:
                self._db.rollback()
                replay = self._replay(owner_id, request.idempotency_key, digest)
                if replay is not None:
                    return replay
                self.get(owner_id, project_id)
                raise StudioConflict("Studio project revision changed")
            self._db.add(row)
            self._db.commit()
        except IntegrityError:
            self._db.rollback()
            replay = self._replay(owner_id, request.idempotency_key, digest)
            if replay is not None:
                return replay
            raise
        return self._view(row)

    def get(self, owner_id: str, project_id: str, *, revision: int | None = None) -> StudioRevision:
        """Read only the caller's current or explicitly selected committed revision."""
        head = self._db.scalar(
            select(StudioProjectRecord.current_revision).where(
                StudioProjectRecord.owner_id == owner_id,
                StudioProjectRecord.project_id == project_id,
                StudioProjectRecord.deleted_at.is_(None),
            )
        )
        if head is None:
            raise StudioNotFound("Studio project not found")
        row = self._db.scalar(
            select(StudioRevisionRecord).where(
                StudioRevisionRecord.owner_id == owner_id,
                StudioRevisionRecord.project_id == project_id,
                StudioRevisionRecord.revision == (head if revision is None else revision),
            )
        )
        if row is None:
            raise StudioNotFound("Studio revision not found")
        return self._view(row)

    def list(
        self, owner_id: str, *, limit: int = 50, before: str | None = None
    ) -> tuple[StudioRevision, ...]:
        """Read current private projects in immutable creation order.

        ``before`` names an owner-scoped root, including a retained deletion
        tombstone. Editing or deleting that root cannot move the page boundary.
        Newer projects appear on refresh; this cursor is not a snapshot lease.
        """
        if not 1 <= limit <= 100:
            raise ValueError("Studio list limit must be between 1 and 100")
        conditions = [
            StudioProjectRecord.owner_id == owner_id,
            StudioProjectRecord.deleted_at.is_(None),
        ]
        if before is not None:
            anchor = self._db.scalar(
                select(StudioProjectRecord).where(
                    StudioProjectRecord.owner_id == owner_id,
                    StudioProjectRecord.project_id == before,
                )
            )
            if anchor is None:
                raise StudioNotFound("Studio pagination cursor not found")
            conditions.append(
                (StudioProjectRecord.created_at < anchor.created_at)
                | (
                    (StudioProjectRecord.created_at == anchor.created_at)
                    & (StudioProjectRecord.project_id < anchor.project_id)
                )
            )
        rows = self._db.scalars(
            select(StudioRevisionRecord)
            .join(
                StudioProjectRecord,
                (StudioRevisionRecord.owner_id == StudioProjectRecord.owner_id)
                & (StudioRevisionRecord.project_id == StudioProjectRecord.project_id)
                & (StudioRevisionRecord.revision == StudioProjectRecord.current_revision),
            )
            .where(*conditions)
            .order_by(StudioProjectRecord.created_at.desc(), StudioProjectRecord.project_id.desc())
            .limit(limit)
        )
        return tuple(self._view(row) for row in rows)

    def _require_writes(self) -> None:
        """Refuse persistence when either storage admission or encryption is unavailable."""
        if not self._writes_enabled or not phi_seal_enabled():
            raise StudioPolicyError("Studio writes require enabled storage and encryption")

    @staticmethod
    def _request_digest(operation: str, request: CreateStudioProject) -> str:
        """Bind a retry key to canonical submitted content and operation kind."""
        return hashlib.sha256(
            (
                operation
                + "\n"
                + json.dumps(request.model_dump(mode="json"), sort_keys=True, separators=(",", ":"))
            ).encode()
        ).hexdigest()

    def _replay(self, owner_id: str, key: str, digest: str) -> StudioRevision | None:
        """Resolve one owner's exact retry while refusing deletion or changed intent."""
        row = self._db.scalar(
            select(StudioRevisionRecord).where(
                StudioRevisionRecord.owner_id == owner_id,
                StudioRevisionRecord.idempotency_key == key,
            )
        )
        if row is None:
            return None
        active = self._db.scalar(
            select(StudioProjectRecord.project_id).where(
                StudioProjectRecord.owner_id == owner_id,
                StudioProjectRecord.project_id == row.project_id,
                StudioProjectRecord.deleted_at.is_(None),
            )
        )
        if active is None:
            raise StudioNotFound("Studio project was deleted")
        if row.request_sha256 != digest:
            raise StudioConflict("Studio operation key is bound to different content")
        return self._view(row)

    @staticmethod
    def _revision(
        owner_id: str,
        project_id: str,
        revision: int,
        request: CreateStudioProject,
        digest: str,
        now: datetime,
    ) -> StudioRevisionRecord:
        """Normalize supported content, then seal an immutable owner-bound revision."""
        content = request.content
        if isinstance(content, StudioProjectContent):
            content = StudioProjectContent.model_validate(
                {**content.model_dump(), "settings": normalize_studio_settings(content.settings)}
            )
        portable = portable_studio_document(content)
        payload = _SealedRevision(
            owner_id=owner_id, project_id=project_id, revision=revision, portable=portable
        )
        return StudioRevisionRecord(
            owner_id=owner_id,
            project_id=project_id,
            revision=revision,
            idempotency_key=request.idempotency_key,
            request_sha256=digest,
            content_sha256=portable.sha256,
            content_ciphertext=seal(payload.model_dump_json()),
            created_at=now,
        )

    @staticmethod
    def _view(row: StudioRevisionRecord) -> StudioRevision:
        """Decode a retained revision only after verifying encrypted identity and digest."""
        try:
            payload = _SealedRevision.model_validate_json(unseal(row.content_ciphertext))
        except ValidationError as exc:
            raise PHISealCorruption("Stored Studio revision is invalid") from exc
        if (payload.owner_id, payload.project_id, payload.revision, payload.portable.sha256) != (
            row.owner_id,
            row.project_id,
            row.revision,
            row.content_sha256,
        ):
            raise PHISealCorruption("Studio revision custody does not match encrypted content")
        return StudioRevision(
            row.project_id, row.revision, payload.portable.content(), payload.portable.sha256
        )
