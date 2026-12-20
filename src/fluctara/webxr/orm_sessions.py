# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM XR Session Store
"""ORM-backed XR session store — sessions and rooms for ``/api/v1/webxr``.

Serves the exact wire contract of the native WebXR routes. Sessions are a
per-caller resource: the owner lives in the ``GenericStore.user_id`` column
(never in the payload), so owner-scoped reads fold a foreign caller and a
missing id into the same ``None`` — no existence oracle. Rooms are an
intentionally shared primitive; membership mutations go through the mixin's
atomic ``_mutate`` so two concurrent joins cannot lose one another.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMXRSessionStore(PersistentEngineMixin):
    """Persistent XR store behind the native WebXR routes."""

    _engine_name = "webxr"
    _seal_at_rest = True

    def __init__(self, db: Session | None = None):
        """Select the database session backing the WebXR routes."""
        self._init_persistent(db)

    # --- Sessions (owner-scoped) ---

    def create_session(self, session_type: str, user_id: str) -> dict[str, Any]:
        """Create a session owned by ``user_id`` and return its wire record.

        Parameters
        ----------
        session_type : str
            XR mode requested by the caller (e.g. ``"immersive_vr"``).
        user_id : str
            Owning account, recorded on the store column only — the wire
            payload stays owner-free.

        Returns
        -------
        dict[str, Any]
            ``{"session_id", "session_type", "status", "audio_sources"}``.
        """
        sid = uuid.uuid4().hex[:12]
        data = {
            "session_id": sid,
            "session_type": session_type,
            "status": "active",
            "audio_sources": [],
        }
        self._store("session", sid, data, user_id=user_id)
        return data

    def get_session(self, session_id: str, user_id: str) -> dict[str, Any] | None:
        """Return the caller's session; a foreign or missing id is ``None``."""
        return self._load_owned("session", session_id, user_id)

    def list_sessions(self, user_id: str) -> list[dict[str, Any]]:
        """List only the sessions owned by ``user_id``."""
        return self._list_entities("session", user_id=user_id)

    def end_session(self, session_id: str, user_id: str) -> dict[str, Any] | None:
        """Mark the caller's session ended; foreign/missing ids are ``None``.

        The ownership check reads the store column; the status flip then runs
        under the per-key lock (ownership cannot change concurrently — the
        upsert coalesce preserves the owner).
        """
        if self._load_owned("session", session_id, user_id) is None:
            return None

        def _end(session: dict[str, Any]) -> dict[str, Any]:
            session["status"] = "ended"
            return session

        return self._mutate("session", session_id, _end)

    # --- Rooms (intentionally shared) ---

    def create_room(self, room_name: str) -> dict[str, Any]:
        """Create a shared room and return its wire record."""
        rid = uuid.uuid4().hex[:12]
        data = {"room_id": rid, "room_name": room_name, "participants": []}
        self._store("room", rid, data)
        return data

    def get_room(self, room_id: str) -> dict[str, Any] | None:
        """Return a room by id, or ``None``."""
        return self._load("room", room_id)

    def list_rooms(self, limit: int = 100) -> list[dict[str, Any]]:
        """List rooms, newest first on the DB backend."""
        return self._list_entities("room", limit=limit)

    def join_room(self, room_id: str, session_id: str) -> dict[str, Any] | None:
        """Append ``session_id`` to the room's participants atomically.

        Returns the updated room, or ``None`` for a missing room. The append
        is not deduplicated — the route contract records every join.
        """

        def _join(room: dict[str, Any]) -> dict[str, Any]:
            room["participants"].append(session_id)
            return room

        return self._mutate("room", room_id, _join)

    def leave_room(self, room_id: str, session_id: str) -> dict[str, Any] | None:
        """Remove one occurrence of ``session_id`` from the room, if present."""

        def _leave(room: dict[str, Any]) -> dict[str, Any]:
            if session_id in room["participants"]:
                room["participants"].remove(session_id)
            return room

        return self._mutate("room", room_id, _leave)
