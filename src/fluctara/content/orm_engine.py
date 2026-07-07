# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Orm Engine
"""ORM-backed content library — persists playlists, play history, favorites via GenericStore."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.content.engine import _DEFAULT_CONTENT, ContentItem
from fluctara.db.persistent import PersistentEngineMixin


class ORMContentLibrary(PersistentEngineMixin):
    """Content library with persistent storage for user-created data.

    Content catalog items are still loaded from defaults (read-only).
    User playlists, play history, and favorites persist to GenericStore.
    """

    _engine_name = "content"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)
        self._items: dict[str, ContentItem] = {}
        self._load_defaults()

    def _load_defaults(self) -> None:
        for d in _DEFAULT_CONTENT:
            self._items[d["content_id"]] = ContentItem(**d)

    # --- Catalog (read-only from defaults) ---

    def list_content(
        self,
        category: str | None = None,
        difficulty: str | None = None,
        featured: bool | None = None,
        search: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        items = list(self._items.values())
        if category:
            items = [i for i in items if i.category == category]
        if difficulty:
            items = [i for i in items if i.difficulty == difficulty]
        if featured is not None:
            items = [i for i in items if i.featured == featured]
        if search:
            q = search.lower()
            items = [
                i
                for i in items
                if q in i.title.lower() or q in i.description.lower() or any(q in t for t in i.tags)
            ]
        items.sort(key=lambda i: i.play_count, reverse=True)
        return [asdict(i) for i in items[:limit]]

    def get_content(self, content_id: str) -> dict[str, Any] | None:
        item = self._items.get(content_id)
        return asdict(item) if item else None

    def get_categories(self) -> list[dict[str, Any]]:
        cats: dict[str, int] = {}
        for item in self._items.values():
            cats[item.category] = cats.get(item.category, 0) + 1
        return [{"category": c, "count": n} for c, n in sorted(cats.items())]

    def get_featured(self) -> list[dict[str, Any]]:
        return [asdict(i) for i in self._items.values() if i.featured]

    def rate_content(self, content_id: str, rating: int) -> dict[str, Any] | None:
        item = self._items.get(content_id)
        if not item:
            return None
        total = item.rating * item.rating_count + rating
        item.rating_count += 1
        item.rating = round(total / item.rating_count, 2)
        return {
            "content_id": content_id,
            "rating": item.rating,
            "count": item.rating_count,
        }

    def get_recommendations(self, user_id: str, limit: int = 5) -> list[dict[str, Any]]:
        history = self._list_entities("play_history", user_id=user_id)
        played_ids = {h["content_id"] for h in history}
        cats: dict[str, int] = {}
        for h in history:
            item = self._items.get(h["content_id"])
            if item:
                cats[item.category] = cats.get(item.category, 0) + 1

        if not cats:
            return [asdict(i) for i in self._items.values() if i.featured][:limit]

        top_cat = max(cats, key=cats.get)  # type: ignore[arg-type]
        recs = [
            i
            for i in self._items.values()
            if i.category == top_cat and i.content_id not in played_ids
        ]
        recs.sort(key=lambda i: i.rating, reverse=True)
        return [asdict(i) for i in recs[:limit]]

    # --- Playlists (persistent) ---

    def create_playlist(
        self,
        user_id: str,
        title: str,
        description: str = "",
        content_ids: list[str] | None = None,
        is_public: bool = False,
    ) -> dict[str, Any]:
        pid = uuid.uuid4().hex[:16]
        data = {
            "playlist_id": pid,
            "user_id": user_id,
            "title": title,
            "description": description,
            "content_ids": content_ids or [],
            "is_public": is_public,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("playlist", pid, data, user_id=user_id)
        return data

    def list_playlists(
        self, user_id: str | None = None, public_only: bool = False
    ) -> list[dict[str, Any]]:
        if user_id:
            pls = self._list_entities("playlist", user_id=user_id)
        else:
            pls = self._list_entities("playlist")
        if public_only:
            pls = [p for p in pls if p.get("is_public")]
        return pls

    def get_playlist(self, playlist_id: str, owner: str | None = None) -> dict[str, Any] | None:
        """Return a playlist, scoped to ``owner`` unless it is public.

        With ``owner`` supplied a private playlist owned by someone else folds
        into the same ``None`` a missing id returns (no existence oracle over
        another tenant's private playlists), while public playlists stay
        readable by anyone — they are already discoverable via
        :meth:`list_playlists`. ``owner=None`` keeps the unscoped legacy path.
        """
        pl = self._load("playlist", playlist_id)
        if not pl:
            return None
        if owner is not None and pl.get("user_id") != owner and not pl.get("is_public"):
            return None
        items = [
            asdict(self._items[cid]) for cid in pl.get("content_ids", []) if cid in self._items
        ]
        return {**pl, "items": items}

    def add_to_playlist(
        self, playlist_id: str, content_id: str, owner: str | None = None
    ) -> dict[str, Any] | None:
        """Append a content item to a playlist, mutation-scoped to ``owner``.

        A foreign owner (even of a public playlist) folds into the same ``None``
        a missing id returns, so no tenant can mutate another's playlist.
        ``owner=None`` keeps the unscoped legacy path.
        """
        pl = self._load("playlist", playlist_id)
        if not pl or (owner is not None and pl.get("user_id") != owner):
            return None
        cids = pl.get("content_ids", [])
        if content_id not in cids:
            cids.append(content_id)
            pl["content_ids"] = cids
        self._store("playlist", playlist_id, pl, user_id=pl.get("user_id"))
        return pl

    def get_playlists(self, user_id: str) -> list[dict[str, Any]]:
        return self._list_entities("playlist", user_id=user_id)

    def delete_playlist(self, playlist_id: str) -> bool:
        return self._delete("playlist", playlist_id)

    # --- Play history (persistent) ---

    def record_play(
        self,
        user_id: str,
        content_id: str,
        completed: bool = True,
        rating: int | None = None,
    ) -> dict[str, Any]:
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
        return {"recorded": True}

    def get_history(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("play_history", user_id=user_id, limit=limit)

    # --- Favorites (persistent) ---

    def toggle_favorite(self, user_id: str, content_id: str) -> dict[str, Any]:
        key = f"{user_id}_{content_id}"
        existing = self._load("favorite", key)
        if existing:
            self._delete("favorite", key)
            return {"content_id": content_id, "favorited": False}
        data = {"user_id": user_id, "content_id": content_id}
        self._store("favorite", key, data, user_id=user_id)
        return {"content_id": content_id, "favorited": True}

    def get_favorites(self, user_id: str) -> list[dict[str, Any]]:
        return self._list_entities("favorite", user_id=user_id)
