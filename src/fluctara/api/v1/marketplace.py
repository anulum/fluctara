# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Marketplace
"""REST endpoints for plugin marketplace — ORM-backed."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id, require_operator
from fluctara.db.deps import Session, get_db
from fluctara.marketplace.developer_terms import UnknownDeveloperTierError
from fluctara.marketplace.orm_store import ORMPluginStore

router = APIRouter(prefix="/api/v1/marketplace", tags=["marketplace"])


def _engine(db: Session = Depends(get_db)) -> ORMPluginStore:
    return ORMPluginStore(db=db)


# A developer profile is a public marketplace listing, but the owning account and
# its earnings are private — never surface them on the catalogue read views.
_PRIVATE_DEVELOPER_FIELDS = frozenset({"user_id", "total_revenue", "tier_grants"})


def _public_developer(developer: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in developer.items() if k not in _PRIVATE_DEVELOPER_FIELDS}


def _owned_developer(eng: ORMPluginStore, developer_id: str, user_id: str) -> dict[str, Any]:
    """Return the developer only if the caller owns it, else raise 404/403.

    A developer id is public (it appears in the catalogue), so an existing but
    unowned developer yields 403; a non-existent one yields 404.
    """
    developer = eng.get_developer(developer_id)
    if developer is None:
        raise HTTPException(404, "Developer not found")
    if developer.get("user_id") != user_id:
        raise HTTPException(403, "Not the developer owner")
    return developer


def _owned_plugin(eng: ORMPluginStore, plugin_id: str, user_id: str) -> dict[str, Any]:
    """Return the plugin only if the caller owns its developer, else raise 404/403."""
    plugin = eng.get_plugin(plugin_id)
    if plugin is None:
        raise HTTPException(404, "Plugin not found")
    developer = eng.get_developer(str(plugin.get("developer_id", "")))
    owner = developer.get("user_id") if developer is not None else None
    if owner != user_id:
        raise HTTPException(403, "Not the plugin owner")
    return plugin


class RegisterDevRequest(BaseModel):
    display_name: str
    tier: str = "free"


class TierGrantRequest(BaseModel):
    """An operator's grant of a developer tier (``free``, ``verified`` or ``premium``)."""

    tier: str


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
    rating: int = Field(..., ge=1, le=5)
    title: str = ""
    body: str = ""


class CollectionRequest(BaseModel):
    name: str
    description: str = ""
    plugin_ids: list[str] = []


@router.post("/developers")
def register_developer(
    req: RegisterDevRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPluginStore = Depends(_engine),
) -> Any:
    """Register the caller as a developer; the requested tier awaits an operator.

    The account starts unverified at the base tier and base revenue share.
    """
    try:
        return eng.register_developer(user_id, req.display_name, req.tier)
    except UnknownDeveloperTierError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.get("/developers")
def list_developers(eng: ORMPluginStore = Depends(_engine)) -> Any:
    return {"developers": [_public_developer(d) for d in eng.list_developers()]}


@router.get("/developers/review")
def developers_pending_review(
    _operator: str = Depends(require_operator), eng: ORMPluginStore = Depends(_engine)
) -> Any:
    """List developers whose tier or tier request awaits an operator decision."""
    return {"developers": eng.developers_pending_review()}


@router.post("/developers/{developer_id}/tier")
def grant_developer_tier(
    developer_id: str,
    req: TierGrantRequest,
    operator_id: str = Depends(require_operator),
    eng: ORMPluginStore = Depends(_engine),
) -> Any:
    """Grant a tier (verification and revenue share) to a developer; operators only."""
    try:
        granted = eng.grant_developer_tier(developer_id, req.tier, operator_id)
    except UnknownDeveloperTierError as exc:
        raise HTTPException(422, str(exc)) from exc
    if granted is None:
        raise HTTPException(404, "Developer not found")
    return granted


@router.get("/developers/{developer_id}")
def get_developer(developer_id: str, eng: ORMPluginStore = Depends(_engine)) -> Any:
    d = eng.get_developer(developer_id)
    if not d:
        raise HTTPException(404, "Developer not found")
    return _public_developer(d)


@router.get("/developers/{developer_id}/revenue")
def developer_revenue(
    developer_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPluginStore = Depends(_engine),
) -> Any:
    # Earnings are private to the owning developer.
    _owned_developer(eng, developer_id, user_id)
    return eng.developer_revenue_stats(developer_id)


@router.post("/plugins")
def publish_plugin(
    req: PublishRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPluginStore = Depends(_engine),
) -> Any:
    # Publishing is bound to the caller's own developer identity; the body's
    # developer_id cannot be used to publish under someone else's account.
    _owned_developer(eng, req.developer_id, user_id)
    return eng.publish_plugin(
        req.developer_id,
        req.name,
        req.description,
        req.category,
        req.pricing,
        req.price_cents,
        req.version,
        req.tags,
    )


@router.post("/plugins/{plugin_id}/versions")
def add_version(
    plugin_id: str,
    req: VersionRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPluginStore = Depends(_engine),
) -> Any:
    # Only the plugin's own developer may ship new versions of it.
    _owned_plugin(eng, plugin_id, user_id)
    return eng.add_version(plugin_id, req.version, req.changelog)


@router.get("/plugins")
def list_plugins(eng: ORMPluginStore = Depends(_engine)) -> Any:
    """List published plugins ordered by install count."""
    return eng.search_plugins("", None)


@router.get("/plugins/{plugin_id}/versions")
def list_versions(plugin_id: str, eng: ORMPluginStore = Depends(_engine)) -> Any:
    """List recorded versions for a plugin in chronological order (404 if absent)."""
    versions = eng.list_versions(plugin_id)
    if versions is None:
        raise HTTPException(404, "Plugin not found")
    return versions


@router.get("/plugins/{plugin_id}")
def get_plugin(plugin_id: str, eng: ORMPluginStore = Depends(_engine)) -> Any:
    p = eng.get_plugin(plugin_id)
    if not p:
        raise HTTPException(404, "Plugin not found")
    return p


@router.get("/plugins/slug/{slug}")
def get_plugin_by_slug(slug: str, eng: ORMPluginStore = Depends(_engine)) -> Any:
    p = eng.get_plugin_by_slug(slug)
    if not p:
        raise HTTPException(404, "Plugin not found")
    return p


@router.get("/search")
def search_plugins(
    query: str = "",
    category: str | None = None,
    pricing: str | None = None,
    sort: str = "installs",
    limit: int = Query(20, ge=1, le=200),
    eng: ORMPluginStore = Depends(_engine),
) -> Any:
    return {"plugins": eng.search_plugins(query, category, pricing, sort, limit)}


@router.get("/featured")
def featured(eng: ORMPluginStore = Depends(_engine)) -> Any:
    return {"plugins": eng.featured_plugins()}


@router.get("/trending")
def trending(eng: ORMPluginStore = Depends(_engine)) -> Any:
    return {"plugins": eng.trending_plugins()}


@router.post("/plugins/{plugin_id}/install")
def install_plugin(
    plugin_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPluginStore = Depends(_engine),
) -> Any:
    inst = eng.install_plugin(plugin_id, user_id)
    if not inst:
        raise HTTPException(400, "Cannot install (not found or already installed)")
    return inst


@router.post("/plugins/{plugin_id}/uninstall")
def uninstall_plugin(
    plugin_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPluginStore = Depends(_engine),
) -> Any:
    if not eng.uninstall_plugin(plugin_id, user_id):
        raise HTTPException(404, "Install not found")
    return {"uninstalled": True}


@router.get("/installs")
def user_installs(
    user_id: str = Depends(get_current_user_id),
    eng: ORMPluginStore = Depends(_engine),
) -> Any:
    return {"installs": eng.list_user_installs(user_id)}


@router.post("/plugins/{plugin_id}/reviews")
def add_review(
    plugin_id: str,
    req: ReviewRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPluginStore = Depends(_engine),
) -> Any:
    r = eng.add_review(plugin_id, user_id, req.rating, req.title, req.body)
    if not r:
        raise HTTPException(404, "Plugin not found")
    return r


@router.get("/plugins/{plugin_id}/reviews")
def list_reviews(
    plugin_id: str,
    limit: int = Query(20, ge=1, le=200),
    eng: ORMPluginStore = Depends(_engine),
) -> Any:
    return {"reviews": eng.list_reviews(plugin_id, limit)}


@router.post("/reviews/{review_id}/helpful")
def vote_helpful(
    review_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMPluginStore = Depends(_engine),
) -> Any:
    """Mark a review helpful — one vote per user per review.

    The voter is bound from the caller's token, so a single account cannot
    inflate the counter: a repeat vote returns ``{"voted": false}`` with the
    count unchanged (idempotent, not an error). A per-IP rate limit on the
    ``/reviews/`` prefix (see server.py) additionally throttles bulk voting
    across many accounts. Voter identities are never exposed in responses.
    """
    voted = eng.vote_helpful(review_id, user_id)
    if voted is None:
        raise HTTPException(404, "Review not found")
    return {"voted": voted}


@router.post("/collections")
def create_collection(
    req: CollectionRequest,
    curator_id: str = Depends(get_current_user_id),
    eng: ORMPluginStore = Depends(_engine),
) -> Any:
    return eng.create_collection(req.name, req.description, req.plugin_ids, curator_id)


@router.get("/collections")
def list_collections(eng: ORMPluginStore = Depends(_engine)) -> Any:
    return {"collections": eng.list_collections()}


@router.get("/collections/{collection_id}")
def get_collection(collection_id: str, eng: ORMPluginStore = Depends(_engine)) -> Any:
    c = eng.get_collection(collection_id)
    if not c:
        raise HTTPException(404, "Collection not found")
    return c
