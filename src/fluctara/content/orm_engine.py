# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed content library — persists playlists, play history, favorites via GenericStore."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMContentLibrary(PersistentEngineMixin):
    """Content library with persistent storage for user-created data.

    Content catalog items are still loaded from defaults (read-only).
    User playlists, play history, and favorites persist to GenericStore.
    """

    _engine_name = "content"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_playlist(
        self,
        user_id: str,
        title: str,
        description: str = "",
        content_ids: list[str] | None = None,
    ) -> dict:
        pid = uuid.uuid4().hex[:16]
        data = {
            "playlist_id": pid,
            "user_id": user_id,
            "title": title,
            "description": description,
            "content_ids": content_ids or [],
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("playlist", pid, data, user_id=user_id)
        return data

    def get_playlists(self, user_id: str) -> list[dict]:
        return self._list_entities("playlist", user_id=user_id)

    def delete_playlist(self, playlist_id: str) -> bool:
        return self._delete("playlist", playlist_id)

    def record_play(
        self,
        user_id: str,
        content_id: str,
        completed: bool = True,
        rating: int | None = None,
    ) -> dict:
        play_id = uuid.uuid4().hex[:16]
        data = {
            "play_id": play_id,
            "user_id": user_id,
            "content_id": content_id,
            "completed": completed,
            "rating": rating,
            "played_at": datetime.now(UTC).isoformat(),
        }
        self._store("play_history", play_id, data, user_id=user_id)
        return data

    def get_history(self, user_id: str, limit: int = 50) -> list[dict]:
        return self._list_entities("play_history", user_id=user_id, limit=limit)

    def toggle_favorite(self, user_id: str, content_id: str) -> dict:
        key = f"{user_id}_{content_id}"
        existing = self._load("favorite", key)
        if existing:
            self._delete("favorite", key)
            return {"content_id": content_id, "favorited": False}
        data = {"user_id": user_id, "content_id": content_id}
        self._store("favorite", key, data, user_id=user_id)
        return {"content_id": content_id, "favorited": True}

    def get_favorites(self, user_id: str) -> list[dict]:
        return self._list_entities("favorite", user_id=user_id)
