# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Saved Studio projects API
"""Authenticated Studio project custody; rendering remains a separate admission."""

import os
from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from fluctara.api.v1.deps import get_current_user_id
from fluctara.contracts.studio_project import (
    CreateStudioProject,
    DeleteStudioProject,
    ImportStudioProject,
    PortableStudioDocument,
    ReviseStudioProject,
    portable_studio_document,
)
from fluctara.db.deps import get_db
from fluctara.db.field_seal import PHISealError
from fluctara.studio.deletion import StudioDeletion, delete_studio_project
from fluctara.studio.store import (
    StudioConflict,
    StudioNotFound,
    StudioPolicyError,
    StudioRevision,
    StudioStore,
)

router = APIRouter(prefix="/api/v1/studio/projects", tags=["studio projects"])
UserId = Annotated[str, Depends(get_current_user_id)]
Database = Annotated[Session, Depends(get_db)]


def _writes_enabled() -> bool:
    """Read explicit deployment-local write admission without enabling it by default."""
    return os.environ.get("FLUCTARA_STUDIO_WRITES_ENABLED", "false").lower() == "true"


def _run[Result](action: Callable[[], Result]) -> Result:
    """Map domain refusals to stable HTTP status without leaking private stored content."""
    try:
        return action()
    except StudioNotFound:
        raise HTTPException(404, "Studio project or revision not found") from None
    except StudioConflict:
        raise HTTPException(409, "Studio revision or operation identity changed") from None
    except StudioPolicyError, PHISealError:
        raise HTTPException(503, "Studio storage is unavailable") from None
    except ValueError:
        raise HTTPException(422, "Invalid Studio project settings") from None


@router.post("", response_model=StudioRevision, status_code=201)
def create_project(request: CreateStudioProject, user_id: UserId, db: Database) -> StudioRevision:
    """Create or replay a project owned by the authenticated account.

    Parameters
    ----------
    request : CreateStudioProject
        Validated content and account-scoped idempotency key. Reusing a key with
        different content is a conflict; an exact replay returns the original revision.
    user_id : UserId
        Account identifier supplied by authentication, not the request body.
    db : Database
        Request-scoped database session whose transaction the store owns.

    Returns
    -------
    StudioRevision
        Encrypted-at-rest project's decoded revision and content digest (HTTP 201).

    Notes
    -----
    ``HTTPException`` — 409 for changed operation identity, 422 for invalid
    generator settings, or 503 when writes or encrypted storage are unavailable.
    """
    return _run(lambda: StudioStore(db, writes_enabled=_writes_enabled()).create(user_id, request))


@router.post("/import", response_model=StudioRevision, status_code=201)
def import_project(request: ImportStudioProject, user_id: UserId, db: Database) -> StudioRevision:
    """Import the supported exact portable schema without importing account authority.

    Parameters
    ----------
    request : ImportStudioProject
        Verified portable content and an account-scoped operation key. The same
        content with a fresh key deliberately creates a separate project.
    user_id : UserId
        Authenticated destination owner; source references convey no source rights.
    db : Database
        Request-scoped session; the create operation owns commit and rollback.

    Returns
    -------
    StudioRevision
        Imported project's initial revision, or the original exact replay (HTTP 201).

    Notes
    -----
    ``HTTPException`` — 409 for conflicting replay, 422 for invalid generator
    settings, or 503 for disabled writes or unavailable storage. Envelope validation
    precedes entry.
    """
    create = CreateStudioProject(
        idempotency_key=request.idempotency_key, content=request.portable.content()
    )
    return _run(lambda: StudioStore(db, writes_enabled=_writes_enabled()).create(user_id, create))


@router.get("", response_model=tuple[StudioRevision, ...])
def list_projects(
    user_id: UserId,
    db: Database,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    before: Annotated[str | None, Query(pattern=r"^studio-[0-9a-f]{32}$")] = None,
) -> tuple[StudioRevision, ...]:
    """Page undeleted projects by immutable creation order using an owner-scoped root cursor.

    Parameters
    ----------
    user_id : UserId
        Authenticated owner used for both results and cursor lookup.
    db : Database
        Request-scoped read session.
    limit : Annotated[int, Query(ge=1, le=100)]
        Maximum entries, between 1 and 100 inclusive.
        Defaults to ``50``.
    before : Annotated[str | None, Query(pattern='^studio-[0-9a-f]{32}$')]
        Exclusive project-root cursor. Creation time and project ID determine
        descending order; changing a title does not move the boundary.
        Defaults to ``None``.

    Returns
    -------
    tuple[StudioRevision, ...]
        Current heads for undeleted projects. Reads remain available with writes disabled.

    Notes
    -----
    ``HTTPException`` — 404 for an absent or foreign cursor, or 503 for unavailable
    encrypted storage.
    """
    return _run(lambda: StudioStore(db).list(user_id, limit=limit, before=before))


@router.get("/{project_id}", response_model=StudioRevision)
def read_project(
    project_id: str,
    user_id: UserId,
    db: Database,
    revision: Annotated[int | None, Query(ge=1)] = None,
) -> StudioRevision:
    """Read the current head or an explicit immutable revision.

    Parameters
    ----------
    project_id : str
        Project identifier within the authenticated account.
    user_id : UserId
        Authenticated owner; foreign and missing projects are indistinguishable.
    db : Database
        Request-scoped read session.
    revision : Annotated[int | None, Query(ge=1)]
        Positive immutable revision number; None selects the current head.
        Defaults to ``None``.

    Returns
    -------
    StudioRevision
        Decoded retained settings and digest, without rendering admission.

    Notes
    -----
    ``HTTPException`` — 404 for missing, foreign or deleted content, or 503 when
    decryption is unavailable.
    """
    return _run(lambda: StudioStore(db).get(user_id, project_id, revision=revision))


@router.put("/{project_id}", response_model=StudioRevision)
def revise_project(
    project_id: str, request: ReviseStudioProject, user_id: UserId, db: Database
) -> StudioRevision:
    """Append a revision only when its expected head matches actual storage.

    Parameters
    ----------
    project_id : str
        Existing project identifier within the account.
    request : ReviseStudioProject
        Content, expected head and account-scoped operation key. An exact replay
        returns its original revision even when the project has subsequently advanced.
    user_id : UserId
        Authenticated owner.
    db : Database
        Request-scoped session; the store owns the atomic head update and commit.

    Returns
    -------
    StudioRevision
        Newly committed revision or the previously committed exact replay.

    Notes
    -----
    ``HTTPException`` — 404 for unavailable project, 409 for head or replay
    conflicts, 422 for invalid generator settings, or 503 for disabled writes or
    unavailable storage.
    """
    return _run(
        lambda: StudioStore(db, writes_enabled=_writes_enabled()).revise(
            user_id, project_id, request
        )
    )


@router.get("/{project_id}/export", response_model=PortableStudioDocument)
def export_project(
    project_id: str, user_id: UserId, db: Database, revision: Annotated[int, Query(ge=1)]
) -> PortableStudioDocument:
    """Export an explicitly committed revision, never an implicit mutable draft.

    Parameters
    ----------
    project_id : str
        Project identifier within the account.
    user_id : UserId
        Authenticated owner.
    db : Database
        Request-scoped read session.
    revision : Annotated[int, Query(ge=1)]
        Required positive revision number; the current head is not an implicit default.

    Returns
    -------
    PortableStudioDocument
        Exact canonical UTF-8 JSON text and its SHA-256, without account authority.

    Notes
    -----
    ``HTTPException`` — 404 for unavailable content or 503 when retained content
    cannot be decrypted.
    """
    retained = _run(lambda: StudioStore(db).get(user_id, project_id, revision=revision))
    return portable_studio_document(retained.content)


@router.delete("/{project_id}", response_model=StudioDeletion)
def delete_project(
    project_id: str, request: DeleteStudioProject, user_id: UserId, db: Database
) -> StudioDeletion:
    """Erase all project revision payloads after comparing the observed head.

    Parameters
    ----------
    project_id : str
        Project to delete within the authenticated account.
    request : DeleteStudioProject
        Expected head and deletion key. Only the same head/key combination replays
        a completed deletion; another operation cannot resurrect the project.
    user_id : UserId
        Authenticated owner.
    db : Database
        Request-scoped session; deletion owns its atomic commit and rollback.

    Returns
    -------
    StudioDeletion
        Project ID and deleted head revision. Non-content tombstones remain;
        this acknowledgement does not attest physical disk or backup erasure.

    Notes
    -----
    ``HTTPException`` — 404 for a missing or foreign root, 409 for head/key
    conflict, or 503 when writes are disabled. Deleting ciphertext does not require
    its encryption key.
    """
    return _run(
        lambda: delete_studio_project(
            db, user_id, project_id, request, writes_enabled=_writes_enabled()
        )
    )
