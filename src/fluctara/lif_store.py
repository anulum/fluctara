# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Account-owned single-neuron preferences
"""Persist validated controls in the existing owner-scoped generic SQL store."""

from __future__ import annotations

from json import JSONDecodeError

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from fluctara.api.v1.lif_contracts import LIFWorkspacePreferences
from fluctara.db.field_seal import PHISealError
from fluctara.db.models import GenericStore
from fluctara.db.persistent import PersistentEngineMixin


class LIFWorkspaceUnavailable(Exception):
    """Stored controls cannot be decoded or admitted under the current contract."""


class LIFWorkspaceStore(PersistentEngineMixin):
    """One preference row per account, included in generic export and erasure."""

    _engine_name = "lif_workspace"
    _seal_at_rest = True

    def __init__(self, db: Session) -> None:
        """Bind the actual account-data session without inventing another store.

        Parameters
        ----------
        db : Session
            Real SQL session; an in-memory fallback is deliberately unavailable.

        Raises
        ------
        LIFWorkspaceUnavailable
            The neuron workspace cannot be opened.
        """
        if not isinstance(db, Session):
            raise LIFWorkspaceUnavailable
        self._session = db
        self._init_persistent(db)

    def get(self, user_id: str) -> LIFWorkspacePreferences | None:
        """Read only the owner row, refusing corrupt or unsupported saved controls.

        Parameters
        ----------
        user_id : str
            Authenticated account supplied by the route's existing dependency.

        Returns
        -------
        LIFWorkspacePreferences | None
            Validated saved preferences, or None when no owner row exists.

        Raises
        ------
        LIFWorkspaceUnavailable
            If stored JSON, sealing or preference validation is invalid.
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
                    raise LIFWorkspaceUnavailable
                return None
            if not isinstance(record, dict) or record.get("schema_version") != (
                "fluctara.lif.workspace.v1"
            ):
                raise LIFWorkspaceUnavailable
            return LIFWorkspacePreferences.model_validate(record)
        except (JSONDecodeError, PHISealError, ValidationError) as exc:
            raise LIFWorkspaceUnavailable from exc

    def save(self, user_id: str, preferences: LIFWorkspacePreferences) -> LIFWorkspacePreferences:
        """Atomically replace the owner's complete, admitted preference document.

        Parameters
        ----------
        user_id : str
            Authenticated owner; never read from the preference body.
        preferences : LIFWorkspacePreferences
            Validated versioned controls to save under the same owner.

        Returns
        -------
        LIFWorkspacePreferences
            The committed document; persistence faults do not return success.
        """
        validated = LIFWorkspacePreferences.model_validate(preferences.model_dump())
        self._store("preferences", user_id, validated.model_dump(mode="json"), user_id=user_id)
        return validated

    def delete(self, user_id: str) -> bool:
        """Delete only the authenticated owner's row; absent rows return False."""
        return self._delete_owned("preferences", user_id, user_id)
