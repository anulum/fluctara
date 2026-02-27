# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for curated content library."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fluctara.content.engine import ContentLibrary

router = APIRouter(prefix="/api/v1/content", tags=["content"])

_lib: ContentLibrary | None = None


def _lazy() -> ContentLibrary:
    global _lib
    if _lib is None:
        _lib = ContentLibrary()
    return _lib


class PlayRequest(BaseModel):
    user_id: str = "default"
    content_id: str
    completed: bool = True


class RateRequest(BaseModel):
    rating: int = Field(..., ge=1, le=5)


class CreatePlaylistRequest(BaseModel):
    user_id: str = "default"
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
    limit: int = 50,
):
    return {"items": _lazy().list_content(category, difficulty, featured, search, limit)}


@router.get("/items/{content_id}")
def get_content(content_id: str):
    item = _lazy().get_content(content_id)
    if not item:
        raise HTTPException(404, "Content not found")
    return item


@router.get("/categories")
def get_categories():
    return {"categories": _lazy().get_categories()}


@router.get("/featured")
def get_featured():
    return {"items": _lazy().get_featured()}


@router.post("/items/{content_id}/rate")
def rate_content(content_id: str, req: RateRequest):
    result = _lazy().rate_content(content_id, req.rating)
    if not result:
        raise HTTPException(404, "Content not found")
    return result


@router.post("/play")
def record_play(req: PlayRequest):
    return _lazy().record_play(req.user_id, req.content_id, req.completed)


@router.get("/history/{user_id}")
def get_history(user_id: str, limit: int = 20):
    return {"history": _lazy().get_history(user_id, limit)}


@router.post("/favorites/{user_id}/{content_id}")
def toggle_favorite(user_id: str, content_id: str):
    return _lazy().toggle_favorite(user_id, content_id)


@router.get("/favorites/{user_id}")
def get_favorites(user_id: str):
    return {"favorites": _lazy().get_favorites(user_id)}


@router.get("/recommendations/{user_id}")
def get_recommendations(user_id: str, limit: int = 5):
    return {"recommendations": _lazy().get_recommendations(user_id, limit)}


@router.post("/playlists")
def create_playlist(req: CreatePlaylistRequest):
    return _lazy().create_playlist(
        req.user_id, req.title, req.description, req.content_ids, req.is_public
    )


@router.get("/playlists")
def list_playlists(user_id: str | None = None, public: bool = False):
    return {"playlists": _lazy().list_playlists(user_id, public)}


@router.get("/playlists/{playlist_id}")
def get_playlist(playlist_id: str):
    pl = _lazy().get_playlist(playlist_id)
    if not pl:
        raise HTTPException(404, "Playlist not found")
    return pl


@router.post("/playlists/{playlist_id}/add/{content_id}")
def add_to_playlist(playlist_id: str, content_id: str):
    pl = _lazy().add_to_playlist(playlist_id, content_id)
    if not pl:
        raise HTTPException(404, "Playlist not found")
    return pl
