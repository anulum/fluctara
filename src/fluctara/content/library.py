# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Content Library
"""Curated content library: protocols, playlists, ratings, history."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class ContentCategory(StrEnum):
    """Identify catalogue items by intended listening context."""

    SLEEP = "sleep"
    FOCUS = "focus"
    RELAXATION = "relaxation"
    MEDITATION = "meditation"
    CREATIVITY = "creativity"
    ENERGY = "energy"
    HEALING = "healing"
    STRESS_RELIEF = "stress_relief"
    PAIN_MANAGEMENT = "pain_management"
    LUCID_DREAMING = "lucid_dreaming"
    COGNITIVE = "cognitive"
    THERAPY = "therapy"


class ContentDifficulty(StrEnum):
    """Identify the audience experience level attached to catalogue items."""

    BEGINNER = "beginner"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"
    EXPERT = "expert"


@dataclass
class ContentItem:
    """Store the bundled metadata and aggregate counters for a catalogue item.

    Duration is expressed in minutes. Base and beat frequencies are
    expressed in hertz. SCPN layers and tags describe the item, and ratings
    and play counts may start with values supplied by the catalogue.
    """

    content_id: str
    title: str
    description: str
    category: str
    difficulty: str
    duration_minutes: int
    base_frequency: float
    beat_frequency: float
    scpn_layers: list[int]
    tags: list[str]
    author: str = "Fluctara Studio"
    rating: float = 0.0
    rating_count: int = 0
    play_count: int = 0
    featured: bool = False
    premium: bool = False


@dataclass
class Playlist:
    """Store an owner's ordered content IDs and playlist metadata.

    The public flag labels the playlist for catalogue filtering. The
    library stores the creation timestamp as an ISO 8601 string in UTC.
    """

    playlist_id: str
    user_id: str
    title: str
    description: str
    content_ids: list[str]
    is_public: bool = False
    created_at: str = ""


@dataclass
class PlayHistory:
    """Store a user's playback event for a content ID.

    The event records an ISO 8601 time in UTC and whether playback
    completed. Its optional rating is separate from the catalogue average.
    """

    user_id: str
    content_id: str
    played_at: str
    completed: bool
    rating: int | None = None


_DEFAULT_CONTENT: list[dict[str, Any]] = [
    dict(
        content_id="sleep-deep-delta-001",
        title="Deep Delta Sleep Journey",
        description="Gentle descent into restorative delta sleep with ocean waves",
        category="sleep",
        difficulty="beginner",
        duration_minutes=45,
        base_frequency=200,
        beat_frequency=2.0,
        scpn_layers=[1, 2, 4],
        tags=["sleep", "delta", "ocean"],
        rating=4.8,
        rating_count=1250,
        play_count=15420,
        featured=True,
    ),
    dict(
        content_id="sleep-onset-001",
        title="10-Minute Sleep Onset",
        description="Quick protocol for falling asleep fast",
        category="sleep",
        difficulty="beginner",
        duration_minutes=10,
        base_frequency=180,
        beat_frequency=3.5,
        scpn_layers=[1, 4],
        tags=["sleep", "quick", "insomnia"],
        rating=4.6,
        rating_count=890,
        play_count=12300,
    ),
    dict(
        content_id="focus-deep-work-001",
        title="Deep Work Focus",
        description="90-minute productivity session with alpha-beta transitions",
        category="focus",
        difficulty="intermediate",
        duration_minutes=90,
        base_frequency=250,
        beat_frequency=14.0,
        scpn_layers=[6, 7],
        tags=["focus", "productivity", "deep work"],
        rating=4.7,
        rating_count=2100,
        play_count=28500,
        featured=True,
    ),
    dict(
        content_id="focus-study-001",
        title="Study Session Enhancer",
        description="Memory retention and learning optimization",
        category="focus",
        difficulty="beginner",
        duration_minutes=60,
        base_frequency=220,
        beat_frequency=12.0,
        scpn_layers=[3, 7],
        tags=["study", "memory", "learning"],
        rating=4.5,
        rating_count=1680,
        play_count=22100,
    ),
    dict(
        content_id="meditation-theta-001",
        title="Deep Theta Meditation",
        description="Classic theta state for profound meditation",
        category="meditation",
        difficulty="intermediate",
        duration_minutes=30,
        base_frequency=200,
        beat_frequency=6.0,
        scpn_layers=[5, 6, 7],
        tags=["meditation", "theta", "mindfulness"],
        rating=4.9,
        rating_count=3200,
        play_count=45000,
        featured=True,
    ),
    dict(
        content_id="meditation-guided-001",
        title="Guided Body Scan",
        description="Guided relaxation with binaural support",
        category="meditation",
        difficulty="beginner",
        duration_minutes=20,
        base_frequency=180,
        beat_frequency=8.0,
        scpn_layers=[5, 6],
        tags=["guided", "body scan", "relaxation"],
        rating=4.7,
        rating_count=1890,
        play_count=24500,
    ),
    dict(
        content_id="relax-stress-001",
        title="Instant Stress Relief",
        description="Quick calming session for acute stress",
        category="stress_relief",
        difficulty="beginner",
        duration_minutes=15,
        base_frequency=174,
        beat_frequency=7.83,
        scpn_layers=[5, 6],
        tags=["stress", "anxiety", "calm"],
        rating=4.8,
        rating_count=2850,
        play_count=38000,
        featured=True,
    ),
    dict(
        content_id="creativity-flow-001",
        title="Creative Flow State",
        description="Alpha-theta crossover for artistic inspiration",
        category="creativity",
        difficulty="intermediate",
        duration_minutes=45,
        base_frequency=256,
        beat_frequency=9.5,
        scpn_layers=[6, 7, 9],
        tags=["creativity", "flow", "art"],
        rating=4.6,
        rating_count=1240,
        play_count=16800,
    ),
    dict(
        content_id="energy-morning-001",
        title="Morning Energy Boost",
        description="Wake up alert and energized with beta entrainment",
        category="energy",
        difficulty="beginner",
        duration_minutes=15,
        base_frequency=300,
        beat_frequency=18.0,
        scpn_layers=[2, 6, 7],
        tags=["energy", "morning", "alertness"],
        rating=4.5,
        rating_count=1560,
        play_count=21000,
    ),
    dict(
        content_id="healing-528-001",
        title="528Hz Cellular Repair",
        description="Solfeggio frequency for cellular healing",
        category="healing",
        difficulty="beginner",
        duration_minutes=30,
        base_frequency=528,
        beat_frequency=7.83,
        scpn_layers=[1, 5, 7],
        tags=["healing", "solfeggio", "528hz"],
        rating=4.7,
        rating_count=2100,
        play_count=29000,
        featured=True,
    ),
    dict(
        content_id="cognitive-gamma-001",
        title="Gamma Cognitive Enhancement",
        description="40Hz gamma for mental clarity and processing speed",
        category="cognitive",
        difficulty="advanced",
        duration_minutes=30,
        base_frequency=250,
        beat_frequency=40.0,
        scpn_layers=[6, 7, 16],
        tags=["gamma", "cognitive", "clarity"],
        rating=4.4,
        rating_count=980,
        play_count=11200,
    ),
    dict(
        content_id="pain-gate-001",
        title="Pain Gate Protocol",
        description="Theta-alpha entrainment for chronic pain management",
        category="pain_management",
        difficulty="intermediate",
        duration_minutes=25,
        base_frequency=200,
        beat_frequency=6.5,
        scpn_layers=[1, 4, 5],
        tags=["pain", "relief", "chronic"],
        rating=4.6,
        rating_count=760,
        play_count=8900,
    ),
    dict(
        content_id="lucid-001",
        title="Lucid Dream Induction",
        description="Theta-gamma protocol for lucid dreaming",
        category="lucid_dreaming",
        difficulty="advanced",
        duration_minutes=60,
        base_frequency=200,
        beat_frequency=6.3,
        scpn_layers=[5, 6, 9],
        tags=["lucid", "dreaming", "theta"],
        rating=4.3,
        rating_count=620,
        play_count=7200,
    ),
    dict(
        content_id="therapy-ptsd-001",
        title="PTSD Relief Protocol",
        description="Bilateral stimulation with calming entrainment",
        category="therapy",
        difficulty="intermediate",
        duration_minutes=30,
        base_frequency=174,
        beat_frequency=4.0,
        scpn_layers=[1, 4, 5],
        tags=["therapy", "PTSD", "bilateral"],
        rating=4.5,
        rating_count=430,
        play_count=5100,
        premium=True,
    ),
]


class ContentLibrary:
    """Manage catalogue metadata and user activity in memory.

    Each instance seeds its own catalogue from the bundled defaults and
    keeps ratings, playback history, favourites and playlists for its
    lifetime. Use ORMContentLibrary for database-backed activity.
    """

    def __init__(self) -> None:
        """Load the default items and start with empty user activity."""
        self._items: dict[str, ContentItem] = {}
        self._playlists: dict[str, Playlist] = {}
        self._history: dict[str, list[PlayHistory]] = {}
        self._favorites: dict[str, set[str]] = {}
        self._load_defaults()

    def _load_defaults(self) -> None:
        for d in _DEFAULT_CONTENT:
            self._items[d["content_id"]] = ContentItem(**d)

    def list_content(
        self,
        category: str | None = None,
        difficulty: str | None = None,
        featured: bool | None = None,
        search: str | None = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        """Return matching items as dictionaries in descending play-count order.

        Category and difficulty are exact filters. Featured accepts either
        Boolean value. Search lowercases the query and matches substrings
        against lowercased titles and descriptions and against stored tags.
        The limit applies after filtering and sorting.
        """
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
        """Return a serialised item by ID or None if the ID is unknown."""
        item = self._items.get(content_id)
        return asdict(item) if item else None

    def get_categories(self) -> list[dict[str, Any]]:
        """Return counts of catalogue items by category, ordered by name."""
        cats: dict[str, int] = {}
        for item in self._items.values():
            cats[item.category] = cats.get(item.category, 0) + 1
        return [{"category": c, "count": n} for c, n in sorted(cats.items())]

    def rate_content(self, content_id: str, rating: int) -> dict[str, Any] | None:
        """Add a rating to the item's running average, rounded to two decimals.

        Each call with a known ID counts as a new rating. Return the item ID,
        updated average and total count, or None for an unknown ID.
        """
        item = self._items.get(content_id)
        if not item:
            return None
        total = item.rating * item.rating_count + rating
        item.rating_count += 1
        item.rating = round(total / item.rating_count, 2)
        return {"content_id": content_id, "rating": item.rating, "count": item.rating_count}

    def record_play(self, user_id: str, content_id: str, completed: bool = True) -> dict[str, bool]:
        """Append a timestamped playback event to the user's history.

        A known catalogue item also gains one play in its aggregate count.
        History accepts unknown IDs and records the supplied completion flag.
        The returned dictionary confirms that the history entry was stored.
        """
        item = self._items.get(content_id)
        if item:
            item.play_count += 1
        entry = PlayHistory(
            user_id=user_id,
            content_id=content_id,
            played_at=datetime.now(UTC).isoformat(),
            completed=completed,
        )
        self._history.setdefault(user_id, []).append(entry)
        return {"recorded": True}

    def get_history(self, user_id: str, limit: int = 20) -> list[dict[str, Any]]:
        """Return up to limit serialised playback events, newest first."""
        entries = self._history.get(user_id, [])
        return [asdict(e) for e in sorted(entries, key=lambda e: e.played_at, reverse=True)[:limit]]

    def toggle_favorite(self, user_id: str, content_id: str) -> dict[str, bool]:
        """Toggle membership of the supplied ID in the user's favourites.

        This accepts IDs independently of the catalogue. The favourited
        flag in the result describes membership after the operation.
        """
        favs = self._favorites.setdefault(user_id, set())
        if content_id in favs:
            favs.discard(content_id)
            return {"favorited": False}
        favs.add(content_id)
        return {"favorited": True}

    def get_favorites(self, user_id: str) -> list[dict[str, Any]]:
        """Return serialised catalogue items favourited by the user."""
        favs = self._favorites.get(user_id, set())
        return [asdict(self._items[cid]) for cid in favs if cid in self._items]

    # --- Playlists ---

    def create_playlist(
        self,
        user_id: str,
        title: str,
        description: str = "",
        content_ids: list[str] | None = None,
        is_public: bool = False,
    ) -> dict[str, Any]:
        """Store and return a playlist with a generated ID and UTC creation time.

        The supplied content IDs retain their order. An omitted list creates
        an empty playlist, and the playlist is private by default.
        """
        pid = uuid.uuid4().hex[:12]
        pl = Playlist(
            playlist_id=pid,
            user_id=user_id,
            title=title,
            description=description,
            content_ids=content_ids or [],
            is_public=is_public,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._playlists[pid] = pl
        return asdict(pl)

    def list_playlists(
        self, user_id: str | None = None, public_only: bool = False
    ) -> list[dict[str, Any]]:
        """Return serialised playlists in creation order with optional filters.

        A supplied nonempty user ID restricts the owner. Set public_only to
        restrict the results to playlists marked public.
        """
        pls = list(self._playlists.values())
        if user_id:
            pls = [p for p in pls if p.user_id == user_id]
        if public_only:
            pls = [p for p in pls if p.is_public]
        return [asdict(p) for p in pls]

    def get_playlist(self, playlist_id: str) -> dict[str, Any] | None:
        """Return a serialised playlist with its resolved catalogue items.

        The items field preserves the order of known content IDs and omits
        unknown catalogue IDs. An unknown playlist ID returns None.
        """
        pl = self._playlists.get(playlist_id)
        if not pl:
            return None
        items = [asdict(self._items[cid]) for cid in pl.content_ids if cid in self._items]
        return {**asdict(pl), "items": items}

    def add_to_playlist(self, playlist_id: str, content_id: str) -> dict[str, Any] | None:
        """Append a content ID to a playlist if it is absent and return the record.

        Adding an existing ID preserves its position. Unknown playlist IDs
        return None. Any content ID can be stored in an existing playlist.
        """
        pl = self._playlists.get(playlist_id)
        if not pl:
            return None
        if content_id not in pl.content_ids:
            pl.content_ids.append(content_id)
        return asdict(pl)

    def get_featured(self) -> list[dict[str, Any]]:
        """Return serialised featured items in catalogue order."""
        return [asdict(i) for i in self._items.values() if i.featured]

    def get_recommendations(self, user_id: str, limit: int = 5) -> list[dict[str, Any]]:
        """Recommend unplayed items from the user's most-played known category.

        Items in that category are ordered by decreasing rating. If the user
        has no history for a known catalogue item, return featured items in
        catalogue order. Apply the limit to either result.
        """
        history = self._history.get(user_id, [])
        played_ids = {h.content_id for h in history}
        cats: dict[str, int] = {}
        for h in history:
            item = self._items.get(h.content_id)
            if item:
                cats[item.category] = cats.get(item.category, 0) + 1

        if not cats:
            return [asdict(i) for i in self._items.values() if i.featured][:limit]

        top_cat = max(cats, key=lambda k: cats[k])
        recs = [
            i
            for i in self._items.values()
            if i.category == top_cat and i.content_id not in played_ids
        ]
        recs.sort(key=lambda i: i.rating, reverse=True)
        return [asdict(i) for i in recs[:limit]]
