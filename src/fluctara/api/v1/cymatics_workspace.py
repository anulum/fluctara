# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Token-attributed cymatic workspace operations
"""Explicit preference operations use the shared database and account authority."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError

from fluctara.api.v1.deps import get_current_user_id
from fluctara.cymatics.workspace import CymaticsWorkspacePreferences, CymaticsWorkspaceResult
from fluctara.db.deps import Session, get_db
from fluctara.db.field_seal import PHISealError

if TYPE_CHECKING:
    from fluctara.cymatics.store import CymaticsWorkspaceStore

router = APIRouter(prefix="/workspace")
logger = logging.getLogger(__name__)
_UNAVAILABLE = "Saved cymatic settings are unavailable"


def _store(db: Session) -> CymaticsWorkspaceStore:
    from fluctara.cymatics.store import CymaticsWorkspaceStore

    return CymaticsWorkspaceStore(db)


@router.get("", response_model=CymaticsWorkspaceResult)
def get_workspace(
    user_id: str = Depends(get_current_user_id), db: Session = Depends(get_db)
) -> CymaticsWorkspaceResult:
    """Load saved controls for the authenticated account without granting live motion.

    Parameters
    ----------
    user_id : str
        Account identifier used to scope the operation.
    db : Session
        Database session used for persistence.

    Returns
    -------
    CymaticsWorkspaceResult
        Mathematical provenance and exact controls, or null when unsaved.

    Raises
    ------
    HTTPException
        Fixed 503 if stored controls or the SQL authority are unavailable.
    """
    from fluctara.cymatics.store import CymaticsWorkspaceUnavailable

    try:
        return CymaticsWorkspaceResult(preferences=_store(db).get(user_id))
    except CymaticsWorkspaceUnavailable, SQLAlchemyError:
        logger.exception("Stored cymatic workspace could not be loaded")
        raise HTTPException(503, _UNAVAILABLE) from None


@router.put("", response_model=CymaticsWorkspaceResult)
def save_workspace(
    preferences: CymaticsWorkspacePreferences,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> CymaticsWorkspaceResult:
    """Save explicitly admitted controls under the token-attributed account.

    Parameters
    ----------
    preferences : CymaticsWorkspacePreferences
        Exact version and complete controls; no account, file or consent field.
    user_id : str
        Account identifier used to scope the operation.
    db : Session
        Database session used for persistence.

    Returns
    -------
    CymaticsWorkspaceResult
        Committed controls and mathematical provenance.

    Raises
    ------
    HTTPException
        Fixed 503 for a sealing or database failure; no false save success.
    """
    try:
        return CymaticsWorkspaceResult(preferences=_store(db).save(user_id, preferences))
    except PHISealError, SQLAlchemyError:
        logger.exception("Cymatic workspace could not be saved")
        raise HTTPException(503, _UNAVAILABLE) from None


@router.delete("")
def delete_workspace(
    user_id: str = Depends(get_current_user_id), db: Session = Depends(get_db)
) -> dict[str, bool]:
    """Delete the account's saved settings with idempotent, owner-scoped behaviour.

    Parameters
    ----------
    user_id : str
        Account identifier used to scope the operation.
    db : Session
        Database session used for persistence.

    Returns
    -------
    dict[str, bool]
        Whether the caller's preference row existed and was deleted.

    Raises
    ------
    HTTPException
        Fixed 503 if the database cannot complete the deletion.
    """
    try:
        return {"deleted": _store(db).delete(user_id)}
    except SQLAlchemyError:
        logger.exception("Cymatic workspace could not be deleted")
        raise HTTPException(503, _UNAVAILABLE) from None
