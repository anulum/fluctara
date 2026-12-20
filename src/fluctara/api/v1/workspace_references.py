# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Workspace reference API
"""Authenticated read-only identity resolution through existing domain owners."""

from collections.abc import Callable
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import ValidationError
from sqlalchemy.orm import Session

from fluctara.api.v1.deps import get_current_user_id
from fluctara.contracts.workspace_reference import WorkspaceInspection, WorkspaceReference
from fluctara.db.deps import get_db
from fluctara.workspaces.references import (
    Authority,
    ReferenceConflictError,
    ReferenceNotFoundError,
    ReferenceWithdrawnError,
    discover_reference,
    resolve_reference,
)

router = APIRouter(prefix="/api/v1/workspace-references", tags=["workspace references"])
UserId = Annotated[str, Depends(get_current_user_id)]
Database = Annotated[Session, Depends(get_db)]


def _read(operation: Callable[[], WorkspaceInspection]) -> WorkspaceInspection:
    try:
        return operation()
    except ReferenceNotFoundError:
        raise HTTPException(404, "workspace reference not found") from None
    except ReferenceConflictError:
        raise HTTPException(409, "workspace reference content does not match") from None
    except ReferenceWithdrawnError:
        raise HTTPException(410, "workspace source version is no longer active") from None
    except ValidationError:
        raise HTTPException(422, "invalid workspace reference") from None


@router.get("/{authority}/{identity}", response_model=WorkspaceInspection)
def discover(
    authority: Authority,
    identity: str,
    user_id: UserId,
    db: Database,
    version: Annotated[str, Query(min_length=1, max_length=128)],
) -> WorkspaceInspection:
    """Inspect an exact domain version with server-derived ownership.

    Parameters
    ----------
    authority : Authority
        Existing domain custody namespace.
    identity : str
        Stable domain identity.
    user_id : UserId
        Authenticated account from the dependency.
    db : Database
        Existing application database session.
    version : Annotated[str, Query(min_length=1, max_length=128)]
        Explicit version; no implicit latest lookup.

    Returns
    -------
    WorkspaceInspection
        Exact reference and administrative metadata only.
    """
    return _read(lambda: discover_reference(authority, identity, version, user_id, db))


@router.post("/resolve", response_model=WorkspaceInspection)
def resolve(reference: WorkspaceReference, user_id: UserId, db: Database) -> WorkspaceInspection:
    """Resolve a pinned digest without trusting client identity or capability claims.

    Parameters
    ----------
    reference : WorkspaceReference
        Closed versioned pointer; unknown fields and schemas are refused.
    user_id : UserId
        Authenticated account from the dependency.
    db : Database
        Existing domain database session.

    Returns
    -------
    WorkspaceInspection
        Matching, currently active original metadata.
    """
    return _read(lambda: resolve_reference(reference, user_id, db))
