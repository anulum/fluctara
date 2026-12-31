# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Content Library Standalone Compatibility
"""Standalone-compatible /api/v3/content/* routes.

Mirrors the contract surface of CCW Standalone
`add_phase47_50_endpoints.py router_content` — content browse,
featured, item lookup, recommendations, play tracking, favourites,
playlists, and category catalogue. Includes the three "library/users"
client-side aliases the standalone exposes for backwards compatibility.

**Contract-locked American spellings:** the URL paths
`/favorites/{user_id}/{content_id}` and `/users/{user_id}/favorites`
plus the JSON response key `"favorites"` use American spelling
because they MUST match the standalone contract exactly. The internal
helper variables and prose comments use British (`favourites`).

**Caveats (lead first):**
- Closed-form stub only — there is NO real content delivery, NO
  audio streaming, NO real recommendation engine. The catalogue is
  a small static seed list of representative items; "recommendations"
  are simply the highest-rated items the user has not played yet.
- Play tracking, favourites, per-account ratings, and playlists live in
  module-level dicts guarded by `threading.RLock` and reset on restart.
  Each account keeps one rating per catalogue item (a repeat replaces its
  earlier rating over the bundled seed baseline, since 2026-11-24), per-user
  play history is capped at :data:`MAX_PLAY_HISTORY_PER_USER` recent entries,
  and recommendations consult an account's played-id set directly.
- Tests verify SHAPE and per-account invariants (key set, types, status
  codes, browse filter behaviour, per-account rating replacement, bounded
  play history, alias parity, 404 paths). They do NOT verify recommendation
  quality or content fidelity.
"""

from __future__ import annotations

import math
import uuid
from collections import deque
from datetime import UTC, datetime
from enum import StrEnum
from threading import RLock
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, BeforeValidator, Field

from fluctara.api.retention import RECORDS_PER_ACCOUNT, checked
from fluctara.api.v1.deps import get_current_user_id, require_operator

router = APIRouter(prefix="/api/v3/content", tags=["content-library"])


# -----------------------------------------------------------------------------
# Enums — match standalone phase47_content_library.py
# -----------------------------------------------------------------------------


class ContentCategory(StrEnum):
    """Supported content library category identifiers."""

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
    SPIRITUAL = "spiritual"
    COGNITIVE = "cognitive"
    ATHLETIC = "athletic"
    THERAPY = "therapy"


class ContentDifficulty(StrEnum):
    """Supported experience-level tags for content items."""

    BEGINNER = "beginner"
    INTERMEDIATE = "intermediate"
    ADVANCED = "advanced"
    EXPERT = "expert"


class ContentFormat(StrEnum):
    """Supported audio delivery formats for content items."""

    PURE_AUDIO = "pure_audio"
    GUIDED = "guided"
    MIXED = "mixed"
    AMBIENT = "ambient"
    BINAURAL_ONLY = "binaural_only"


# -----------------------------------------------------------------------------
# Seed catalogue — small representative content set
# -----------------------------------------------------------------------------


_DEFAULT_AUDIO_PARAMS: dict[str, int] = {"channels": 2, "sample_rate": 48_000}


def _seed_sleep() -> dict[str, Any]:
    return {
        "content_id": "sleep_deep_01",
        "title": "Deep Delta Sleep",
        "description": "60-minute delta-band sleep induction",
        "category": ContentCategory.SLEEP.value,
        "difficulty": ContentDifficulty.BEGINNER.value,
        "format": ContentFormat.BINAURAL_ONLY.value,
        "duration_minutes": 60,
        "scpn_layers": [3, 4],
        "base_frequency": 110.0,
        "beat_frequency": 2.5,
        "tags": ["sleep", "delta", "evening"],
        "author": "Fluctara",
        "rating": 4.7,
        "rating_count": 18,
        "play_count": 0,
        "featured": True,
        "premium": False,
        "audio_params": dict(_DEFAULT_AUDIO_PARAMS),
    }


def _seed_focus() -> dict[str, Any]:
    return {
        "content_id": "focus_morning_01",
        "title": "Morning Beta Boost",
        "description": "30-minute beta-band morning focus",
        "category": ContentCategory.FOCUS.value,
        "difficulty": ContentDifficulty.INTERMEDIATE.value,
        "format": ContentFormat.PURE_AUDIO.value,
        "duration_minutes": 30,
        "scpn_layers": [6, 7],
        "base_frequency": 220.0,
        "beat_frequency": 18.0,
        "tags": ["focus", "morning", "beta"],
        "author": "Fluctara",
        "rating": 4.4,
        "rating_count": 12,
        "play_count": 0,
        "featured": True,
        "premium": False,
        "audio_params": dict(_DEFAULT_AUDIO_PARAMS),
    }


def _seed_meditation() -> dict[str, Any]:
    return {
        "content_id": "med_alpha_01",
        "title": "Alpha Meditation",
        "description": "20-minute alpha-band meditation",
        "category": ContentCategory.MEDITATION.value,
        "difficulty": ContentDifficulty.BEGINNER.value,
        "format": ContentFormat.GUIDED.value,
        "duration_minutes": 20,
        "scpn_layers": [5, 6],
        "base_frequency": 432.0,
        "beat_frequency": 10.0,
        "tags": ["meditation", "alpha", "calm"],
        "author": "Fluctara",
        "rating": 4.9,
        "rating_count": 26,
        "play_count": 0,
        "featured": False,
        "premium": False,
        "audio_params": dict(_DEFAULT_AUDIO_PARAMS),
    }


def _seed_stress_release() -> dict[str, Any]:
    return {
        "content_id": "stress_release_01",
        "title": "Stress Release",
        "description": "45-minute stress-relief soundscape",
        "category": ContentCategory.STRESS_RELIEF.value,
        "difficulty": ContentDifficulty.BEGINNER.value,
        "format": ContentFormat.AMBIENT.value,
        "duration_minutes": 45,
        "scpn_layers": [4, 5],
        "base_frequency": 174.0,
        "beat_frequency": 6.0,
        "tags": ["stress", "relax", "ambient"],
        "author": "Fluctara",
        "rating": 4.2,
        "rating_count": 9,
        "play_count": 0,
        "featured": False,
        "premium": True,
        "audio_params": dict(_DEFAULT_AUDIO_PARAMS),
    }


def _build_catalogue() -> dict[str, dict[str, Any]]:
    items = [_seed_sleep(), _seed_focus(), _seed_meditation(), _seed_stress_release()]
    for item in items:
        item["_base_rating"] = float(item["rating"])
        item["_base_rating_count"] = int(item["rating_count"])
    return {item["content_id"]: item for item in items}


#: Maximum recent play events retained per account in :data:`_play_history`.
MAX_PLAY_HISTORY_PER_USER: int = 200

_LOCK = RLock()
_CATALOGUE: dict[str, dict[str, Any]] = _build_catalogue()
_favourites: dict[str, set[str]] = {}
_playlists: dict[str, list[dict[str, Any]]] = {}
_play_history: dict[str, deque[dict[str, Any]]] = {}
_played_ids: dict[str, set[str]] = {}
_user_ratings: dict[str, dict[str, int]] = {}


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _parse_enum(value: str, enum_cls: type[StrEnum], field_name: str) -> Any:
    try:
        return enum_cls(value)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid {field_name}") from exc


def _reject_bool(value: Any) -> Any:
    if isinstance(value, bool):
        raise ValueError("Boolean values are not valid integer inputs")
    return value


_NonBoolInt = Annotated[int, BeforeValidator(_reject_bool)]


def _summarise(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "content_id": item["content_id"],
        "title": item["title"],
        "description": item["description"],
        "category": item["category"],
        "difficulty": item["difficulty"],
        "duration_minutes": item["duration_minutes"],
        "rating": item["rating"],
        "play_count": item["play_count"],
        "featured": item["featured"],
        "premium": item["premium"],
        "tags": list(item["tags"]),
    }


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


class PlayRecordRequest(BaseModel):
    """Request body for recording a content playback event and optional rating."""

    content_id: str = Field(..., min_length=1)
    completed: bool = True
    duration_listened: _NonBoolInt = Field(0, ge=0)
    rating: _NonBoolInt | None = Field(None, ge=1, le=5)


class CreatePlaylistRequest(BaseModel):
    """Request body for creating a caller-owned content playlist."""

    title: str = Field(..., min_length=1, max_length=200)
    description: str = ""
    content_ids: list[str] = Field(default_factory=list)
    is_public: bool = False


# -----------------------------------------------------------------------------
# Routes — status / browse / featured / item / recommendations
# -----------------------------------------------------------------------------


@router.get("/status")
def content_status(_operator: str = Depends(require_operator)) -> dict[str, Any]:
    """Report catalogue size, plays and playlists across the platform; operators only."""
    with _LOCK:
        total_items = len(_CATALOGUE)
        total_plays = sum(item["play_count"] for item in _CATALOGUE.values())
        total_playlists = sum(len(p) for p in _playlists.values())
    return {
        "status": "healthy",
        "engine": "Content Library",
        "version": "1.0.0",
        "total_items": total_items,
        "total_plays": total_plays,
        "total_playlists": total_playlists,
    }


def _matches_browse_filters(
    item: dict[str, Any],
    category: ContentCategory | None,
    difficulty: ContentDifficulty | None,
    format_: ContentFormat | None,
    featured: bool,
    premium: bool | None,
    min_rating: float,
    max_duration: int | None,
    tag_list: list[str] | None,
    search: str | None,
) -> bool:
    if category is not None and item["category"] != category.value:
        return False
    if difficulty is not None and item["difficulty"] != difficulty.value:
        return False
    if format_ is not None and item["format"] != format_.value:
        return False
    if featured and not item["featured"]:
        return False
    if premium is not None and item["premium"] != premium:
        return False
    if item["rating"] < min_rating:
        return False
    if max_duration is not None and item["duration_minutes"] > max_duration:
        return False
    if tag_list is not None and not any(t in item["tags"] for t in tag_list):
        return False
    if search is not None:
        haystack = (item["title"] + " " + item["description"]).lower()
        if search.lower() not in haystack:
            return False
    return True


@router.get("/browse")
def browse_content(
    category: str | None = Query(None),
    difficulty: str | None = Query(None),
    format: str | None = Query(None),
    featured: bool = Query(False),
    premium: bool | None = Query(None),
    min_rating: float = Query(0.0, ge=0.0, le=5.0, allow_inf_nan=False),
    max_duration: int | None = Query(None, ge=1),
    tags: str | None = Query(None),
    search: str | None = Query(None),
    sort_by: str = Query("rating"),
    limit: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    """Filter, sort, and paginate items from the content library catalogue."""
    cat = _parse_enum(category, ContentCategory, "category") if category is not None else None
    diff = (
        _parse_enum(difficulty, ContentDifficulty, "difficulty") if difficulty is not None else None
    )
    fmt = _parse_enum(format, ContentFormat, "format") if format is not None else None
    if sort_by not in {"rating", "plays", "duration", "title"}:
        raise HTTPException(400, "Invalid sort_by")
    tag_list = [t.strip() for t in tags.split(",")] if tags else None
    with _LOCK:
        items = [
            dict(item)
            for item in _CATALOGUE.values()
            if _matches_browse_filters(
                item,
                cat,
                diff,
                fmt,
                featured,
                premium,
                min_rating,
                max_duration,
                tag_list,
                search,
            )
        ]
    sort_key: dict[str, Any] = {
        "rating": lambda x: x["rating"],
        "plays": lambda x: x["play_count"],
        "duration": lambda x: x["duration_minutes"],
        "title": lambda x: x["title"],
    }
    items.sort(key=sort_key[sort_by], reverse=sort_by != "title")
    page = items[:limit]
    return {"count": len(page), "content": [_summarise(i) for i in page]}


@router.get("/featured")
def get_featured() -> dict[str, Any]:
    """Return featured items from the content library catalogue."""
    with _LOCK:
        items = [
            {
                "content_id": i["content_id"],
                "title": i["title"],
                "category": i["category"],
            }
            for i in _CATALOGUE.values()
            if i["featured"]
        ]
    return {"count": len(items), "featured": items}


@router.get("/categories")
def get_categories() -> dict[str, Any]:
    """Return all supported content category identifiers."""
    return {"categories": [c.value for c in ContentCategory]}


@router.get("/recommendations/{path_user_id}")
def get_recommendations(
    path_user_id: str,
    limit: int = Query(10, ge=1, le=50),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return highest-rated unplayed content items for the authenticated caller."""
    # Recommendations are derived from the token user's own played-id set.
    del path_user_id
    with _LOCK:
        played = _played_ids.get(user_id, set())
        candidates = [
            {
                "content_id": item["content_id"],
                "title": item["title"],
                "category": item["category"],
                "rating": item["rating"],
            }
            for item in _CATALOGUE.values()
            if item["content_id"] not in played
        ]
    candidates.sort(key=lambda i: i["rating"], reverse=True)
    page = candidates[:limit]
    return {"count": len(page), "recommendations": page}


@router.get("/item/{content_id}")
def get_content_item(content_id: str) -> dict[str, Any]:
    """Return full metadata for a single content library item."""
    with _LOCK:
        item = _CATALOGUE.get(content_id)
        if item is None:
            raise HTTPException(404, "Content not found")
        return {
            "content_id": item["content_id"],
            "title": item["title"],
            "description": item["description"],
            "category": item["category"],
            "difficulty": item["difficulty"],
            "format": item["format"],
            "duration_minutes": item["duration_minutes"],
            "scpn_layers": list(item["scpn_layers"]),
            "base_frequency": item["base_frequency"],
            "beat_frequency": item["beat_frequency"],
            "tags": list(item["tags"]),
            "author": item["author"],
            "rating": item["rating"],
            "rating_count": item["rating_count"],
            "play_count": item["play_count"],
            "premium": item["premium"],
            "audio_params": dict(item["audio_params"]),
        }


# -----------------------------------------------------------------------------
# Routes — play / favourites / playlists
# -----------------------------------------------------------------------------


@router.post("/play")
def record_play(
    request: PlayRecordRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Record a playback event and optional per-account rating for the caller.

    Per-user play history retains at most :data:`MAX_PLAY_HISTORY_PER_USER`
    most recent entries while :data:`_played_ids` tracks distinct played items
    in O(1) for recommendations. Ratings are stored once per
    ``(content_id, user_id)``: a repeat rating from the same account replaces
    its earlier rating and recomputes the item average over the seed baseline.
    """
    with _LOCK:
        item = _CATALOGUE.get(request.content_id)
        if item is None:
            raise HTTPException(404, "Content not found")
        item["play_count"] += 1
        play_count = item["play_count"]
        history = _play_history.setdefault(user_id, deque(maxlen=MAX_PLAY_HISTORY_PER_USER))
        history.append(
            {
                "content_id": request.content_id,
                "completed": request.completed,
                "duration_listened": request.duration_listened,
                "rating": request.rating,
                "played_at": _now_iso(),
            }
        )
        _played_ids.setdefault(user_id, set()).add(request.content_id)
        if request.rating is not None:
            ratings = _user_ratings.setdefault(request.content_id, {})
            ratings[user_id] = request.rating
            base_rating = float(item.get("_base_rating", item["rating"]))
            base_count = int(item.get("_base_rating_count", item["rating_count"]))
            total = math.fsum((base_rating * base_count, *ratings.values()))
            new_count = base_count + len(ratings)
            item["rating"] = round(total / new_count, 2)
            item["rating_count"] = new_count
    return {
        "recorded": True,
        "content_id": request.content_id,
        "play_count": play_count,
    }


@router.post("/favorites/{path_user_id}/{content_id}")
def add_favorite(
    path_user_id: str,
    content_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Add a content item to the authenticated caller's favourites."""
    # A user can only favourite content into their own (token) collection.
    del path_user_id
    with _LOCK:
        if content_id not in _CATALOGUE:
            raise HTTPException(404, "Content not found")
        _favourites.setdefault(user_id, set()).add(content_id)
    return {"added": True, "user_id": user_id, "content_id": content_id}


@router.delete("/favorites/{path_user_id}/{content_id}")
def remove_favorite(
    path_user_id: str,
    content_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Remove a content item from the authenticated caller's favourites."""
    del path_user_id
    with _LOCK:
        favs = _favourites.get(user_id, set())
        if content_id not in favs:
            raise HTTPException(404, "Favourite not found")
        favs.discard(content_id)
    return {"removed": True, "user_id": user_id, "content_id": content_id}


def _favorites_payload(user_id: str) -> dict[str, Any]:
    with _LOCK:
        ids = list(_favourites.get(user_id, set()))
        items = [
            {"content_id": cid, "title": _CATALOGUE[cid]["title"]}
            for cid in ids
            if cid in _CATALOGUE
        ]
    return {"count": len(items), "favorites": items}


@router.get("/favorites/{path_user_id}")
def get_favorites(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List the authenticated caller's favourite content items."""
    # A user's favourites are private; serve the token user's own.
    del path_user_id
    return _favorites_payload(user_id)


@router.post("/playlists")
def create_playlist(
    request: CreatePlaylistRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Create a new content playlist owned by the authenticated caller."""
    playlist_id = f"pl_{uuid.uuid4().hex[:12]}"
    record = {
        "playlist_id": playlist_id,
        "user_id": user_id,
        "title": request.title,
        "description": request.description,
        "content_ids": list(request.content_ids),
        "is_public": request.is_public,
        "created_at": _now_iso(),
    }
    checked(record)
    with _LOCK:
        playlists = _playlists.setdefault(user_id, [])
        playlists.append(record)
        del playlists[:-RECORDS_PER_ACCOUNT]
    return {"created": True, "playlist_id": playlist_id}


def _playlists_payload(user_id: str) -> dict[str, Any]:
    with _LOCK:
        items = [
            {
                "playlist_id": p["playlist_id"],
                "title": p["title"],
                "content_count": len(p["content_ids"]),
            }
            for p in _playlists.get(user_id, [])
        ]
    return {"count": len(items), "playlists": items}


@router.get("/playlists/{path_user_id}")
def get_user_playlists(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List the authenticated caller's playlists."""
    # A user's playlists are private; serve the token user's own.
    del path_user_id
    return _playlists_payload(user_id)


# -----------------------------------------------------------------------------
# Aliases — client-side compatibility paths
# -----------------------------------------------------------------------------


@router.get("/library")
def content_library_alias(
    category: str | None = Query(None),
    search: str | None = Query(None),
    limit: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    """Alias for /browse — clients call /library."""
    return browse_content(
        category=category,
        difficulty=None,
        format=None,
        featured=False,
        premium=None,
        min_rating=0.0,
        max_duration=None,
        tags=None,
        search=search,
        sort_by="rating",
        limit=limit,
    )


@router.get("/users/{path_user_id}/favorites")
def user_favorites_alias(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Compatibility alias returning the authenticated caller's favourites."""
    del path_user_id
    return _favorites_payload(user_id)


@router.get("/users/{path_user_id}/playlists")
def user_playlists_alias(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Compatibility alias returning the authenticated caller's playlists."""
    del path_user_id
    return _playlists_payload(user_id)


def erase_user_data(user_id: str) -> int:
    """Erase all process-memory content records keyed to ``user_id``.

    Removes favourites, playlists, play history, played-id history, and
    per-account item ratings under :data:`_LOCK`, recomputing each affected
    catalogue item's average over its seed baseline and remaining ratings.
    """
    removed = 0
    with _LOCK:
        for bucket in (_favourites, _playlists, _play_history, _played_ids):
            entry = bucket.pop(user_id, None)
            if entry is not None:
                removed += len(entry) or 1
        for cid, ratings in list(_user_ratings.items()):
            if user_id in ratings:
                del ratings[user_id]
                removed += 1
                item = _CATALOGUE.get(cid)
                if item is not None:
                    base_rating = float(item.get("_base_rating", item["rating"]))
                    base_count = int(item.get("_base_rating_count", item["rating_count"]))
                    total = math.fsum((base_rating * base_count, *ratings.values()))
                    new_count = base_count + len(ratings)
                    item["rating"] = round(total / new_count, 2) if new_count > 0 else 0.0
                    item["rating_count"] = new_count
                if not ratings:
                    del _user_ratings[cid]
    return removed
