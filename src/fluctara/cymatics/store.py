# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Existing SQL custody for cymatic workspace controls
"""Use the shared owner-scoped, sealed GenericStore and its privacy lifecycle."""

from __future__ import annotations

from json import JSONDecodeError

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from fluctara.cymatics.workspace import CymaticsWorkspacePreferences
from fluctara.db.field_seal import PHISealError
from fluctara.db.models import GenericStore
from fluctara.db.persistent import PersistentEngineMixin


class CymaticsWorkspaceUnavailable(Exception):
    """Stored controls cannot be decoded or admitted under the current contract."""


class CymaticsWorkspaceStore(PersistentEngineMixin):
    """One account preference row, covered by generic export and erasure."""

    _engine_name = "cymatics_workspace"
    _seal_at_rest = True

    def __init__(self, db: Session) -> None:
        """Bind the authoritative SQL session before any preference operation.

        Parameters
        ----------
        db : Session
            Existing actual SQL session; no alternate database or memory success.

        Raises
        ------
        CymaticsWorkspaceUnavailable
            The cymatics workspace cannot be opened.
        """
        if not isinstance(db, Session):
            raise CymaticsWorkspaceUnavailable
        self._session = db
        self._init_persistent(db)

    def get(self, user_id: str) -> CymaticsWorkspacePreferences | None:
        """Read the owner row; corruption and unknown versions never become defaults.

        Parameters
        ----------
        user_id : str
            Authenticated account from the existing request dependency.

        Returns
        -------
        CymaticsWorkspacePreferences | None
            Admitted controls, or None only when this account has no row.

        Raises
        ------
        CymaticsWorkspaceUnavailable
            If stored JSON, sealing or the versioned controls are invalid.
        """
        try:
            record = self._load_owned("preferences", user_id, user_id)
            if record is None:
                exists = self._session.execute(
                    select(GenericStore.id).where(
                        GenericStore.engine == self._engine_name,
                        GenericStore.entity_type == "preferences",
                        GenericStore.entity_id == user_id,
                        GenericStore.user_id == user_id,
                    )
                ).first()
                if exists is not None:
                    raise CymaticsWorkspaceUnavailable
                return None
            return CymaticsWorkspacePreferences.model_validate(record)
        except (JSONDecodeError, PHISealError, ValidationError) as exc:
            raise CymaticsWorkspaceUnavailable from exc

    def save(
        self, user_id: str, preferences: CymaticsWorkspacePreferences
    ) -> CymaticsWorkspacePreferences:
        """Atomically replace only the account's complete admitted controls.

        Parameters
        ----------
        user_id : str
            Authenticated account, never an identifier in the request body.
        preferences : CymaticsWorkspacePreferences
            Complete controls, readmitted before the first storage mutation.

        Returns
        -------
        CymaticsWorkspacePreferences
            Committed controls; a persistence failure never returns success.
        """
        admitted = CymaticsWorkspacePreferences.model_validate(preferences.model_dump())
        self._store("preferences", user_id, admitted.model_dump(mode="json"), user_id=user_id)
        return admitted

    def delete(self, user_id: str) -> bool:
        """Remove only the authenticated owner's row, returning False if absent."""
        return self._delete_owned("preferences", user_id, user_id)
