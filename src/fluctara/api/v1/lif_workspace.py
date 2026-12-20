# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Personal single-neuron workspace API
"""Token-attributed preference operations; SQL imports stay at request time."""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

from fastapi import APIRouter, Depends, HTTPException

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.lif_contracts import LIFWorkspacePreferences
from fluctara.db.deps import Session, get_db
from fluctara.lif import MODEL_VERSION

if TYPE_CHECKING:
    from fluctara.lif_store import LIFWorkspaceStore

router = APIRouter(prefix="/workspace")
logger = logging.getLogger(__name__)


def _store(db: Session) -> LIFWorkspaceStore:
    from fluctara.lif_store import LIFWorkspaceStore

    return LIFWorkspaceStore(db)


def _envelope(preferences: LIFWorkspacePreferences | None) -> dict[str, object]:
    return {
        "basis": "synthetic_single_neuron_model",
        "model_version": MODEL_VERSION,
        "implementation": "python-standard-library",
        "physiological_measurement": False,
        "preferences": None if preferences is None else preferences.model_dump(mode="json"),
        "seed_decimal": None if preferences is None else str(preferences.simulation.seed),
    }


@router.get("")
def get_lif_workspace(
    user_id: str = Depends(get_current_user_id), db: Session = Depends(get_db)
) -> dict[str, object]:
    """Load the caller's saved controls with a lossless decimal seed.

    Parameters
    ----------
    user_id : str
        Account identifier used to scope the operation.
    db : Session
        Database session used for persistence.

    Returns
    -------
    dict[str, object]
        Synthetic model metadata and the saved preferences, or null if absent.

    Raises
    ------
    HTTPException
        503 with a fixed sentence for corrupt or unsupported saved controls.
    """
    from fluctara.lif_store import LIFWorkspaceUnavailable

    try:
        return _envelope(_store(db).get(user_id))
    except LIFWorkspaceUnavailable:
        logger.exception("Stored single-neuron workspace could not be loaded")
        raise HTTPException(503, "Saved model settings are unavailable") from None


@router.put("")
def save_lif_workspace(
    preferences: LIFWorkspacePreferences,
    user_id: str = Depends(get_current_user_id),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Save admitted model and sweep controls under the authenticated account.

    Parameters
    ----------
    preferences : LIFWorkspacePreferences
        Complete finite controls; the body cannot name an account.
    user_id : str
        Account identifier used to scope the operation.
    db : Session
        Database session used for persistence.

    Returns
    -------
    dict[str, object]
        The committed preferences and exact decimal seed, never rounded text.
    """
    return _envelope(_store(db).save(user_id, preferences))


@router.delete("")
def delete_lif_workspace(
    user_id: str = Depends(get_current_user_id), db: Session = Depends(get_db)
) -> dict[str, bool]:
    """Remove only the caller's saved settings and report whether a row existed."""
    return {"deleted": _store(db).delete(user_id)}
