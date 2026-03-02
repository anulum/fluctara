# Fluctara Engine
# Copyright (c) 2023-2026 Miroslav Sotek. All rights reserved.
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for plugin marketplace (developers, plugins, installs, reviews, collections)."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fluctara.marketplace.engine import MarketplaceEngine

router = APIRouter(prefix="/api/v1/marketplace", tags=["marketplace"])

_engine: MarketplaceEngine | None = None


def _lazy() -> MarketplaceEngine:
    global _engine
    if _engine is None:
        _engine = MarketplaceEngine()
    return _engine


class RegisterDevRequest(BaseModel):
    user_id: str
    display_name: str
    tier: str = "free"


class PublishRequest(BaseModel):
    developer_id: str
    name: str
    description: str
    category: str = "other"
    pricing: str = "free"
    price_cents: int = 0
    version: str = "1.0.0"
    tags: list[str] = []


class VersionRequest(BaseModel):
    version: str
    changelog: str = ""


class ReviewRequest(BaseModel):
    user_id: str
    rating: int = Field(..., ge=1, le=5)
    title: str = ""
    body: str = ""


class CollectionRequest(BaseModel):
    name: str
    description: str = ""
    plugin_ids: list[str] = []
    curator_id: str = ""


@router.post("/developers")
def register_developer(req: RegisterDevRequest):
    dev = _lazy().register_developer(req.user_id, req.display_name, req.tier)
    return asdict(dev)


@router.get("/developers")
def list_developers():
    return {"developers": _lazy().list_developers()}


@router.get("/developers/{developer_id}")
def get_developer(developer_id: str):
    d = _lazy().get_developer(developer_id)
    if not d:
        raise HTTPException(404, "Developer not found")
    return d


@router.get("/developers/{developer_id}/revenue")
def developer_revenue(developer_id: str):
    stats = _lazy().developer_revenue_stats(developer_id)
    if not stats:
        raise HTTPException(404, "Developer not found")
    return stats


@router.post("/plugins")
def publish_plugin(req: PublishRequest):
    p = _lazy().publish_plugin(
        req.developer_id,
        req.name,
        req.description,
        req.category,
        req.pricing,
        req.price_cents,
        req.version,
        req.tags,
    )
    if not p:
        raise HTTPException(404, "Developer not found")
    return asdict(p)


@router.post("/plugins/{plugin_id}/versions")
def add_version(plugin_id: str, req: VersionRequest):
    v = _lazy().add_version(plugin_id, req.version, req.changelog)
    if not v:
        raise HTTPException(404, "Plugin not found")
    return asdict(v)


@router.get("/plugins/{plugin_id}")
def get_plugin(plugin_id: str):
    p = _lazy().get_plugin(plugin_id)
    if not p:
        raise HTTPException(404, "Plugin not found")
    return p


@router.get("/plugins/slug/{slug}")
def get_plugin_by_slug(slug: str):
    p = _lazy().get_plugin_by_slug(slug)
    if not p:
        raise HTTPException(404, "Plugin not found")
    return p


@router.get("/search")
def search_plugins(
    query: str = "",
    category: str | None = None,
    pricing: str | None = None,
    sort: str = "installs",
    limit: int = 20,
):
    return {"plugins": _lazy().search_plugins(query, category, pricing, sort, limit)}


@router.get("/featured")
def featured():
    return {"plugins": _lazy().featured_plugins()}


@router.get("/trending")
def trending():
    return {"plugins": _lazy().trending_plugins()}


@router.post("/plugins/{plugin_id}/install")
def install_plugin(plugin_id: str, user_id: str):
    inst = _lazy().install_plugin(plugin_id, user_id)
    if not inst:
        raise HTTPException(400, "Cannot install (not found or already installed)")
    return asdict(inst)


@router.post("/plugins/{plugin_id}/uninstall")
def uninstall_plugin(plugin_id: str, user_id: str):
    if not _lazy().uninstall_plugin(plugin_id, user_id):
        raise HTTPException(404, "Install not found")
    return {"uninstalled": True}


@router.get("/installs/{user_id}")
def user_installs(user_id: str):
    return {"installs": _lazy().list_user_installs(user_id)}


@router.post("/plugins/{plugin_id}/reviews")
def add_review(plugin_id: str, req: ReviewRequest):
    r = _lazy().add_review(plugin_id, req.user_id, req.rating, req.title, req.body)
    if not r:
        raise HTTPException(404, "Plugin not found")
    return asdict(r)


@router.get("/plugins/{plugin_id}/reviews")
def list_reviews(plugin_id: str, limit: int = 20):
    return {"reviews": _lazy().list_reviews(plugin_id, limit)}


@router.post("/reviews/{review_id}/helpful")
def vote_helpful(review_id: str):
    if not _lazy().vote_helpful(review_id):
        raise HTTPException(404, "Review not found")
    return {"voted": True}


@router.post("/collections")
def create_collection(req: CollectionRequest):
    c = _lazy().create_collection(req.name, req.description, req.plugin_ids, req.curator_id)
    return asdict(c)


@router.get("/collections")
def list_collections():
    return {"collections": _lazy().list_collections()}


@router.get("/collections/{collection_id}")
def get_collection(collection_id: str):
    c = _lazy().get_collection(collection_id)
    if not c:
        raise HTTPException(404, "Collection not found")
    return c
