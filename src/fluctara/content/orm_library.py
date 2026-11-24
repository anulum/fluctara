# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Content Library
"""ORM-backed content library — persists ratings, plays, playlists, history, and favourites."""

from __future__ import annotations

import uuid
from dataclasses import asdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.content.library import _DEFAULT_CONTENT, ContentItem
from fluctara.db.persistent import PersistentEngineMixin


class ORMContentLibrary(PersistentEngineMixin):
    """Content library with persistent storage for user and aggregate state.

    Catalogue items load from bundled defaults while submitted ratings, play
    counts, playlists, play history, and favourites persist to ``GenericStore``
    so updates survive across requests and restarts.
    """

    _engine_name = "content"

    def __init__(self, db: Session | None = None) -> None:
        """Initialise the content library with an optional SQLAlchemy session."""
        self._init_persistent(db)
        self._items: dict[str, ContentItem] = {}
        self._load_defaults()

    def _load_defaults(self) -> None:
        for d in _DEFAULT_CONTENT:
            self._items[d["content_id"]] = ContentItem(**d)

    def _default_stats(self, item: ContentItem) -> dict[str, Any]:
        return {
            "content_id": item.content_id,
            "rating": item.rating,
            "rating_count": item.rating_count,
            "rating_sum": item.rating * item.rating_count,
            "play_count": item.play_count,
        }

    def _stats_by_id(self) -> dict[str, dict[str, Any]]:
        return {
            str(row["content_id"]): row
            for row in self._list_entities("content_stats", limit=None)
            if "content_id" in row
        }

    def _serialize_item(
        self,
        item: ContentItem,
        stats: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = asdict(item)
        if stats is not None:
            payload["rating"] = stats.get("rating", item.rating)
            payload["rating_count"] = stats.get("rating_count", item.rating_count)
            payload["play_count"] = stats.get("play_count", item.play_count)
        return payload

    # --- Catalog ---

    def list_content(
        self,
        category: str | None = None,
        difficulty: str | None = None,
        featured: bool | None = None,
        search: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """List catalogue items filtered by category, difficulty, featured flag, or search query."""
        stats = self._stats_by_id()
        items = [self._serialize_item(i, stats.get(i.content_id)) for i in self._items.values()]
        if category:
            items = [i for i in items if i["category"] == category]
        if difficulty:
            items = [i for i in items if i["difficulty"] == difficulty]
        if featured is not None:
            items = [i for i in items if i["featured"] == featured]
        if search:
            q = search.lower()
            items = [
                i
                for i in items
                if q in str(i["title"]).lower()
                or q in str(i["description"]).lower()
                or any(q in str(t).lower() for t in i["tags"])
            ]
        items.sort(key=lambda i: int(i["play_count"]), reverse=True)
        return items[:limit]

    def get_content(self, content_id: str) -> dict[str, Any] | None:
        """Return a single catalogue item with persisted rating and play counts, or ``None``."""
        item = self._items.get(content_id)
        if item is None:
            return None
        return self._serialize_item(item, self._load("content_stats", content_id))

    def get_categories(self) -> list[dict[str, Any]]:
        """Return sorted category names with their catalogue item counts."""
        cats: dict[str, int] = {}
        for item in self._items.values():
            cats[item.category] = cats.get(item.category, 0) + 1
        return [{"category": c, "count": n} for c, n in sorted(cats.items())]

    def get_featured(self) -> list[dict[str, Any]]:
        """Return all featured catalogue items with persisted rating and play counts."""
        stats = self._stats_by_id()
        return [
            self._serialize_item(i, stats.get(i.content_id))
            for i in self._items.values()
            if i.featured
        ]

    def rate_content(self, content_id: str, rating: int, user_id: str) -> dict[str, Any] | None:
        """Persist one 1–5 star rating per ``(content_id, user_id)`` and return the aggregate.

        Repeated calls by the same ``user_id`` replace their earlier rating rather
        than inflating ``rating_count``. The catalogue item's bundled default
        ``rating`` and ``rating_count`` are preserved as the baseline, with all
        per-user ratings overlaid deterministically.
        """
        if isinstance(rating, bool) or not isinstance(rating, int) or not 1 <= rating <= 5:
            raise ValueError("rating must be an integer between 1 and 5")
        if not user_id or not user_id.strip():
            raise ValueError("user_id must be non-empty")
        item = self._items.get(content_id)
        if item is None:
            return None

        pair_key = f"{len(user_id)}:{user_id}:{content_id}"
        with self._key_lock("content_rating", pair_key):
            self._store(
                "content_rating",
                pair_key,
                {
                    "content_id": content_id,
                    "user_id": user_id,
                    "rating": rating,
                    "updated_at": datetime.now(UTC).isoformat(),
                },
                user_id=user_id,
            )

        def _recalc(cur: dict[str, Any]) -> dict[str, Any]:
            user_ratings = [
                int(r["rating"])
                for r in self._list_entities("content_rating", limit=None)
                if r.get("content_id") == content_id
            ]
            count = item.rating_count + len(user_ratings)
            total = (item.rating * item.rating_count) + sum(user_ratings)
            avg = round(total / count, 2)
            return {**cur, "rating_count": count, "rating_sum": total, "rating": avg}

        updated = self._mutate(
            "content_stats",
            content_id,
            _recalc,
            create_default=lambda: self._default_stats(item),
        )
        assert updated is not None
        return {
            "content_id": content_id,
            "rating": updated["rating"],
            "count": updated["rating_count"],
        }

    def get_recommendations(self, user_id: str, limit: int = 5) -> list[dict[str, Any]]:
        """Recommend unplayed items in ``user_id``'s most-played category, or featured items."""
        history = self._list_entities("play_history", user_id=user_id, limit=None)
        played_ids = {h["content_id"] for h in history}
        cats: dict[str, int] = {}
        for h in history:
            item = self._items.get(h["content_id"])
            if item:
                cats[item.category] = cats.get(item.category, 0) + 1

        stats = self._stats_by_id()
        if not cats:
            return [
                self._serialize_item(i, stats.get(i.content_id))
                for i in self._items.values()
                if i.featured
            ][:limit]

        top_cat = max(cats, key=cats.__getitem__)
        recs = [
            self._serialize_item(i, stats.get(i.content_id))
            for i in self._items.values()
            if i.category == top_cat and i.content_id not in played_ids
        ]
        recs.sort(key=lambda i: float(i["rating"]), reverse=True)
        return recs[:limit]

    # --- Playlists (persistent) ---

    def create_playlist(
        self,
        user_id: str,
        title: str,
        description: str = "",
        content_ids: list[str] | None = None,
        is_public: bool = False,
    ) -> dict[str, Any]:
        """Create a persistent playlist owned by ``user_id``."""
        pid = uuid.uuid4().hex[:16]
        data = {
            "playlist_id": pid,
            "user_id": user_id,
            "title": title,
            "description": description,
            "content_ids": list(content_ids) if content_ids else [],
            "is_public": is_public,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("playlist", pid, data, user_id=user_id)
        return data

    def list_playlists(
        self, user_id: str | None = None, public_only: bool = False
    ) -> list[dict[str, Any]]:
        """List persistent playlists, optionally scoped to ``user_id`` or public items only."""
        pls = self._list_entities("playlist", user_id=user_id, limit=None)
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
        stats = self._stats_by_id()
        items = [
            self._serialize_item(self._items[cid], stats.get(cid))
            for cid in pl.get("content_ids", [])
            if cid in self._items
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
        cids = list(pl.get("content_ids", []))
        if content_id not in cids:
            cids.append(content_id)
            pl["content_ids"] = cids
        self._store("playlist", playlist_id, pl, user_id=pl.get("user_id"))
        return pl

    def get_playlists(self, user_id: str) -> list[dict[str, Any]]:
        """Return all persistent playlists owned by ``user_id``."""
        return self._list_entities("playlist", user_id=user_id, limit=None)

    def delete_playlist(self, playlist_id: str, owner: str | None = None) -> bool:
        """Delete a playlist, scoped to ``owner`` when supplied."""
        if owner is not None:
            return self._delete_owned("playlist", playlist_id, owner)
        return self._delete("playlist", playlist_id)

    # --- Play history (persistent) ---

    def record_play(
        self,
        user_id: str,
        content_id: str,
        completed: bool = True,
        rating: int | None = None,
    ) -> dict[str, Any]:
        """Record a play-history event and persist the incremented catalogue ``play_count``."""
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
        item = self._items.get(content_id)
        if item is not None:
            self._mutate(
                "content_stats",
                content_id,
                lambda cur: {**cur, "play_count": int(cur.get("play_count", 0)) + 1},
                create_default=lambda: self._default_stats(item),
            )
        return {"recorded": True}

    def get_history(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        """Return up to ``limit`` most recent play-history entries for ``user_id``."""
        return self._list_entities("play_history", user_id=user_id, limit=limit)

    # --- Favorites (persistent) ---

    def toggle_favorite(self, user_id: str, content_id: str) -> dict[str, Any]:
        """Toggle a favourite for ``(user_id, content_id)`` using a collision-free key.

        Uses the bijective length-prefixed key ``{len(user_id)}:{user_id}:{content_id}``
        and owner-scoped reads/deletes so distinct ``(user_id, content_id)`` pairs
        containing underscores cannot collide across accounts, while still honouring
        legacy ``{user_id}_{content_id}`` rows owned by ``user_id``.
        """
        key = f"{len(user_id)}:{user_id}:{content_id}"
        legacy_key = f"{user_id}_{content_id}"
        with self._key_lock("favorite", key):
            if self._load_owned("favorite", key, user_id) is not None:
                self._delete_owned("favorite", key, user_id)
                return {"content_id": content_id, "favorited": False}
            if self._load_owned("favorite", legacy_key, user_id) is not None:
                self._delete_owned("favorite", legacy_key, user_id)
                return {"content_id": content_id, "favorited": False}
            data = {"user_id": user_id, "content_id": content_id}
            self._store("favorite", key, data, user_id=user_id)
            return {"content_id": content_id, "favorited": True}

    def get_favorites(self, user_id: str) -> list[dict[str, Any]]:
        """Return all persistent favourites owned by ``user_id``."""
        return self._list_entities("favorite", user_id=user_id, limit=None)
