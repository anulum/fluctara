# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Content
"""REST endpoints for curated content library — ORM-backed."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import ListLimit, get_current_user_id
from fluctara.content.orm_library import ORMContentLibrary
from fluctara.db.deps import Session, get_db

router = APIRouter(prefix="/api/v1/content", tags=["content"])


def _engine(db: Session = Depends(get_db)) -> ORMContentLibrary:
    return ORMContentLibrary(db=db)


class PlayRequest(BaseModel):
    """Request body for recording a content playback event."""

    content_id: str
    completed: bool = True


class RateRequest(BaseModel):
    """Request body for submitting a 1–5 star content rating."""

    rating: int = Field(..., ge=1, le=5)


class CreatePlaylistRequest(BaseModel):
    """Request body for creating a curated content playlist."""

    title: str
    description: str = ""
    content_ids: list[str] = Field(default_factory=list)
    is_public: bool = False


@router.get("/items")
def list_content(
    category: str | None = None,
    difficulty: str | None = None,
    featured: bool | None = None,
    search: str | None = None,
    limit: ListLimit = 50,
    eng: ORMContentLibrary = Depends(_engine),
) -> Any:
    """List curated content items with optional category, difficulty, or search filters."""
    return {"items": eng.list_content(category, difficulty, featured, search, limit)}


@router.get("/items/{content_id}")
def get_content(
    content_id: str,
    eng: ORMContentLibrary = Depends(_engine),
) -> Any:
    """Return a single content item by identifier, or HTTP 404 when absent."""
    item = eng.get_content(content_id)
    if not item:
        raise HTTPException(404, "Content not found")
    return item


@router.get("/categories")
def get_categories(eng: ORMContentLibrary = Depends(_engine)) -> Any:
    """Return sorted content categories with item counts."""
    return {"categories": eng.get_categories()}


@router.get("/featured")
def get_featured(eng: ORMContentLibrary = Depends(_engine)) -> Any:
    """Return all featured content items."""
    return {"items": eng.get_featured()}


@router.post("/items/{content_id}/rate")
def rate_content(
    content_id: str,
    req: RateRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMContentLibrary = Depends(_engine),
) -> Any:
    """Record or update the authenticated caller's 1–5 star rating for a content item."""
    result = eng.rate_content(content_id, req.rating, user_id=user_id)
    if not result:
        raise HTTPException(404, "Content not found")
    return result


@router.post("/play")
def record_play(
    req: PlayRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMContentLibrary = Depends(_engine),
) -> Any:
    """Record a playback event for the authenticated caller."""
    return eng.record_play(user_id, req.content_id, req.completed)


@router.get("/history")
def get_history(
    user_id: str = Depends(get_current_user_id),
    limit: ListLimit = 20,
    eng: ORMContentLibrary = Depends(_engine),
) -> Any:
    """Return the authenticated caller's recent content playback history."""
    return {"history": eng.get_history(user_id, limit)}


@router.post("/favorites/{content_id}")
def toggle_favorite(
    content_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMContentLibrary = Depends(_engine),
) -> Any:
    """Toggle a content item in the authenticated caller's favourites."""
    return eng.toggle_favorite(user_id, content_id)


@router.get("/favorites")
def get_favorites(
    user_id: str = Depends(get_current_user_id),
    eng: ORMContentLibrary = Depends(_engine),
) -> Any:
    """Return all content items currently saved in the caller's favourites."""
    return {"favorites": eng.get_favorites(user_id)}


@router.get("/recommendations")
def get_recommendations(
    user_id: str = Depends(get_current_user_id),
    limit: ListLimit = 5,
    eng: ORMContentLibrary = Depends(_engine),
) -> Any:
    """Return personalised content recommendations for the authenticated caller."""
    return {"recommendations": eng.get_recommendations(user_id, limit)}


@router.post("/playlists")
def create_playlist(
    req: CreatePlaylistRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMContentLibrary = Depends(_engine),
) -> Any:
    """Create a playlist owned by the authenticated caller."""
    return eng.create_playlist(
        user_id,
        req.title,
        req.description,
        req.content_ids,
        req.is_public,
    )


@router.get("/playlists")
def list_playlists(
    public: bool = False,
    user_id: str = Depends(get_current_user_id),
    eng: ORMContentLibrary = Depends(_engine),
) -> Any:
    """List the caller's playlists, or public playlists when ``public`` is true."""
    return {"playlists": eng.list_playlists(user_id, public)}


@router.get("/playlists/{playlist_id}")
def get_playlist(
    playlist_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMContentLibrary = Depends(_engine),
) -> Any:
    """Return a playlist visible to the caller, or HTTP 404 when absent or private."""
    pl = eng.get_playlist(playlist_id, owner=user_id)
    if not pl:
        raise HTTPException(404, "Playlist not found")
    return pl


@router.post("/playlists/{playlist_id}/add/{content_id}")
def add_to_playlist(
    playlist_id: str,
    content_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMContentLibrary = Depends(_engine),
) -> Any:
    """Append a content item to a playlist owned by the authenticated caller."""
    pl = eng.add_to_playlist(playlist_id, content_id, owner=user_id)
    if not pl:
        raise HTTPException(404, "Playlist not found")
    return pl
