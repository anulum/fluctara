# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Saved SSGF controls API
"""Account-attributed preferences independent of compiled-engine availability."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.exc import SQLAlchemyError

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.db.field_seal import PHISealError
from fluctara.scpn.ssgf_workspace import (
    SSGFWorkspacePreferences,
    SSGFWorkspaceStore,
    SSGFWorkspaceUnavailable,
)

router = APIRouter(prefix="/workspace")
logger = logging.getLogger(__name__)


def _envelope(preferences: SSGFWorkspacePreferences | None) -> dict[str, object]:
    return {
        "basis": "synthetic_geometry_model",
        "implementation": "compiled-rust",
        "physiological_measurement": False,
        "emitted_audio": False,
        "geometry_persisted": False,
        "preferences": None if preferences is None else preferences.model_dump(mode="json"),
    }


@router.get("")
def get_ssgf_workspace(
    user_id: str = Depends(get_current_user_id), db: Session = Depends(get_db)
) -> dict[str, object]:
    """Read the caller's saved controls without initialising native geometry.

    Parameters
    ----------
    user_id : str
        Account identifier used to scope the operation.
    db : Session
        Database session used for persistence.

    Returns
    -------
    dict[str, object]
        Simulation provenance and admitted controls, or null when unsaved.

    Raises
    ------
    HTTPException
        Fixed503 refusal for corrupt, unsupported or inaccessible storage.
    """
    try:
        return _envelope(SSGFWorkspaceStore(db).get(user_id))
    except SSGFWorkspaceUnavailable, SQLAlchemyError:
        logger.exception("Saved SSGF controls could not be loaded")
        raise HTTPException(503, "Saved SSGF settings are unavailable.") from None


@router.put("")
def save_ssgf_workspace(
    preferences: SSGFWorkspacePreferences,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Commit only admitted controls under the authenticated account.

    Parameters
    ----------
    preferences : SSGFWorkspacePreferences
        Complete versioned controls with exact decimal seed text.
    user_id : str
        Account identifier used to scope the operation.
    db : Session
        Database session used for persistence.

    Returns
    -------
    dict[str, object]
        The committed controls and explicit transient simulation provenance.

    Raises
    ------
    HTTPException
        Fixed503 refusal when storage or at-rest sealing cannot accept a write.
    """
    try:
        return _envelope(SSGFWorkspaceStore(db).save(user_id, preferences))
    except SQLAlchemyError, PHISealError:
        logger.exception("Saved SSGF controls could not be committed")
        raise HTTPException(503, "SSGF settings could not be saved.") from None


@router.delete("")
def delete_ssgf_workspace(
    user_id: str = Depends(get_current_user_id), db: Session = Depends(get_db)
) -> dict[str, bool]:
    """Erase only the caller's saved controls, without resetting native geometry.

    Parameters
    ----------
    user_id : str
        Account identifier used to scope the operation.
    db : Session
        Database session used for persistence.

    Returns
    -------
    dict[str, bool]
        Whether an owned preference row was actually removed.

    Raises
    ------
    HTTPException
        Fixed503 refusal when the deletion cannot be committed.
    """
    try:
        return {"deleted": SSGFWorkspaceStore(db).delete(user_id)}
    except SQLAlchemyError:
        logger.exception("Saved SSGF controls could not be removed")
        raise HTTPException(503, "SSGF settings could not be removed.") from None
