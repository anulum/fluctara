# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Studio project content deletion
"""Erase private revision content while retaining value-free replay refusal records."""

from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import select, update
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from fluctara.contracts.studio_project import DeleteStudioProject
from fluctara.db.models import StudioProjectRecord, StudioRevisionRecord
from fluctara.studio.store import StudioConflict, StudioNotFound, StudioPolicyError


@dataclass(frozen=True)
class StudioDeletion:
    """Stable acknowledgement without retaining deleted project content."""

    project_id: str
    revision: int


def delete_studio_project(
    db: Session,
    owner_id: str,
    project_id: str,
    request: DeleteStudioProject,
    *,
    writes_enabled: bool = True,
) -> StudioDeletion:
    """CAS the head and erase content atomically; retain operation keys against resurrection.

    Parameters
    ----------
    db : Session
        Database session used for persistence.
    owner_id : str
        Identifier of the account requesting the export.
    project_id : str
        Studio project selected for deletion.
    request : DeleteStudioProject
        Request carrying the caller's operation details.
    writes_enabled : bool
        Whether the studio permits changes to persisted projects.

    Returns
    -------
    StudioDeletion
        The same acknowledgement for an exact replay after deletion. Uses a dedicated
        session and owns its commit/rollback. Erasure does not require a decryption key.

    Raises
    ------
    SQLAlchemyError
        The project deletion transaction failed.
    StudioConflict
        The revision or deletion identifier conflicts with stored state.
    StudioNotFound
        No accessible studio project matches the identifier.
    StudioPolicyError
        Studio writes are disabled or the request violates deletion policy.
    """
    if not writes_enabled:
        raise StudioPolicyError("Studio writes are disabled")
    now = datetime.now(UTC)
    try:
        changed = db.scalar(
            update(StudioProjectRecord)
            .where(
                StudioProjectRecord.owner_id == owner_id,
                StudioProjectRecord.project_id == project_id,
                StudioProjectRecord.current_revision == request.expected_revision,
                StudioProjectRecord.deleted_at.is_(None),
            )
            .values(deleted_at=now, deletion_key=request.idempotency_key, updated_at=now)
            .returning(StudioProjectRecord.project_id)
        )
        if changed is None:
            db.rollback()
            previous = db.execute(
                select(
                    StudioProjectRecord.current_revision,
                    StudioProjectRecord.deletion_key,
                    StudioProjectRecord.deleted_at,
                ).where(
                    StudioProjectRecord.owner_id == owner_id,
                    StudioProjectRecord.project_id == project_id,
                )
            ).one_or_none()
            if previous is None:
                raise StudioNotFound("Studio project not found")
            if (
                previous.deleted_at is not None
                and previous.deletion_key == request.idempotency_key
                and previous.current_revision == request.expected_revision
            ):
                return StudioDeletion(project_id, previous.current_revision)
            raise StudioConflict("Studio project revision or deletion identity changed")
        db.execute(
            update(StudioRevisionRecord)
            .where(
                StudioRevisionRecord.owner_id == owner_id,
                StudioRevisionRecord.project_id == project_id,
            )
            .values(content_ciphertext="", content_sha256="0" * 64, request_sha256="0" * 64)
        )
        db.commit()
    except SQLAlchemyError:
        db.rollback()
        raise
    return StudioDeletion(project_id, request.expected_revision)
