# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Immersive Scene Store
"""ORM-backed immersive scene store — scenes and sessions."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMImmersiveSceneStore(PersistentEngineMixin):
    """Persistent immersive scene store: scenes and sessions."""

    _engine_name = "immersive"

    def __init__(self, db: Session | None = None):
        """Use the supplied database session, or keep records in this instance.

        Parameters
        ----------
        db : Session | None
            SQLAlchemy session for the shared store. Writes commit through this session.
        """
        self._init_persistent(db)

    def create_scene(
        self, name: str, scene_type: str = "visual", config: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Store a scene and return its record with a generated ID and UTC creation time.

        Parameters
        ----------
        name : str
            Display name of the scene.
        scene_type : str
            Caller-defined category, defaulting to visual.
        config : dict[str, Any] | None
            Scene settings. Use JSON-compatible values for database round trips.

        Returns
        -------
        dict[str, Any]
            Scene ID, name, category, settings and creation timestamp.
        """
        sid = uuid.uuid4().hex[:16]
        data = {
            "scene_id": sid,
            "name": name,
            "scene_type": scene_type,
            "config": config or {},
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("scene", sid, data)
        return data

    def get_scene(self, scene_id: str) -> dict[str, Any] | None:
        """Return the scene identified by ``scene_id``, or None for an unknown ID."""
        return self._load("scene", scene_id)

    def list_scenes(self, limit: int = 50) -> list[dict[str, Any]]:
        """List up to ``limit`` scenes in storage order.

        Database reads order by descending creation time. In-memory reads follow
        insertion order.
        """
        return self._list_entities("scene", limit=limit)

    def start_session(self, user_id: str, scene_id: str) -> dict[str, Any]:
        """Record the start of a user's scene session.

        Parameters
        ----------
        user_id : str
            Owner used to filter subsequent session listings.
        scene_id : str
            Scene reference supplied by the caller. The store accepts it without a lookup.

        Returns
        -------
        dict[str, Any]
            Active session with a generated ID, both references and the UTC start time.
        """
        sid = uuid.uuid4().hex[:16]
        data = {
            "session_id": sid,
            "user_id": user_id,
            "scene_id": scene_id,
            "status": "active",
            "started_at": datetime.now(UTC).isoformat(),
        }
        self._store("session", sid, data, user_id=user_id)
        return data

    def end_session(self, session_id: str) -> dict[str, Any] | None:
        """Mark the session completed and persist the current UTC end time.

        Return the updated record, or None for an unknown ID. Repeating the call
        updates the end time and preserves the stored owner.
        """
        s = self._load("session", session_id)
        if not s:
            return None
        s["status"] = "completed"
        s["ended_at"] = datetime.now(UTC).isoformat()
        self._store("session", session_id, s)
        return s

    def list_sessions(self, user_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        """List sessions for one owner, or all owners when ``user_id`` is None.

        The owner filter precedes the result limit. Both active and completed
        sessions count toward the limit.
        """
        return self._list_entities("session", user_id=user_id, limit=limit)
