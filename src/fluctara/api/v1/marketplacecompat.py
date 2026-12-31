# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Plugin Marketplace Standalone Compatibility
"""Standalone-compatible /api/v3/marketplace/* routes.

Mirrors the contract surface of CCW Standalone `add_phase60_endpoints.py`
— developers, plugins (publish/search/featured/trending/get/update/
versions/suspend), installs (install/uninstall/list per user), reviews
(add/list/mark-helpful), and curated collections.

**Caveats (lead first):**
- Closed-form stubs only — there is NO real plugin runtime, NO real
  package signing, NO real billing for paid plugins, NO real install
  process. State lives in module-level dicts guarded by
  `threading.RLock` and resets on restart.
- Reviews use a one-per-user-per-plugin guard but otherwise have NO
  moderation, NO abuse detection, NO sentiment scoring. In particular
  `mark_helpful` mirrors the standalone exactly — repeat votes by the
  same caller keep incrementing (contract-locked; do NOT "fix" it
  here). The server throttles this surface at transport level instead:
  a per-IP rate limit over `/api/v3/marketplace/reviews/`, sharing one
  budget with the native v1 vote route (see server.py).
- Plugin versions are stored as a list with a current_version
  pointer; there is NO real semver enforcement, NO upgrade migration,
  NO downgrade safety check.
- The "trending" sort is a simple recency-weighted install count, NOT
  a real velocity model.
- Tests cover ownership, retention, counters and the route contract.
  Publication and review in this catalogue take place in one process.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from itertools import islice
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field, field_validator

from fluctara.api.retention import RECORDS_PER_ACCOUNT, AccountOrder, AccountRecords, checked
from fluctara.api.v1.deps import get_current_user_id, require_operator
from fluctara.marketplace.developer_terms import requested_terms

router = APIRouter(prefix="/api/v3/marketplace", tags=["plugin-marketplace"])
_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,119}$")


def _reject_bool(value: Any) -> Any:
    if isinstance(value, bool):
        raise ValueError("Value must be numeric")
    return value


def _normalise_slug(raw: str) -> str:
    slug = raw.strip().lower()
    if not _SLUG_RE.fullmatch(slug):
        raise HTTPException(400, "Invalid slug")
    return slug


# -----------------------------------------------------------------------------
# Enums — match standalone phase60_plugin_marketplace.py exactly
# -----------------------------------------------------------------------------


class PluginCategory(StrEnum):
    """Catalogue categories for marketplace plugins."""

    AUDIO = "audio"
    BIOFEEDBACK = "biofeedback"
    CLINICAL = "clinical"
    # Contract-locked: standalone uses American spelling for the enum
    # value `visualization` in JSON responses.
    VISUALIZATION = "visualization"
    ANALYTICS = "analytics"
    INTEGRATION = "integration"
    THEME = "theme"
    OTHER = "other"


class PricingModel(StrEnum):
    """Commercial pricing models supported for plugin listings."""

    FREE = "free"
    ONE_TIME = "one_time"
    SUBSCRIPTION = "subscription"
    FREEMIUM = "freemium"


class DeveloperTier(StrEnum):
    """Verification and commercial tier for registered plugin developers."""

    FREE = "free"
    VERIFIED = "verified"
    PREMIUM = "premium"


class PluginStatus(StrEnum):
    """Lifecycle states of a plugin listing."""

    DRAFT = "draft"
    IN_REVIEW = "in_review"
    PUBLISHED = "published"
    SUSPENDED = "suspended"
    DEPRECATED = "deprecated"


class InstallStatus(StrEnum):
    """Per-user installation states of a plugin."""

    INSTALLED = "installed"
    DISABLED = "disabled"
    UNINSTALLED = "uninstalled"


# -----------------------------------------------------------------------------
# In-memory state
# -----------------------------------------------------------------------------

_LOCK = RLock()


@dataclass(slots=True)
class _PluginLinks:
    """The records to detach when a plugin retires, without scanning other users."""

    installs: set[str] = field(default_factory=set)
    reviews: dict[str, None] = field(default_factory=dict)
    collections: set[str] = field(default_factory=set)
    rating_sum: int = 0


_plugins: dict[str, dict[str, Any]] = {}
_slug_index: dict[str, str] = {}
_collections: dict[str, dict[str, Any]] = {}
_links: dict[str, _PluginLinks] = {}
_published: AccountOrder[str] = AccountOrder()


def _drop_addition(key: tuple[str, str], _author: str) -> None:
    """Drop a plugin added to a shared collection by a contributor."""
    collection_id, plugin_id = key
    _collections[collection_id]["plugin_ids"].remove(plugin_id)
    _links[plugin_id].collections.remove(collection_id)


def _drop_collection(collection_id: str, _creator: str) -> None:
    """Release a collection, including contributions by other accounts."""
    collection = _collections.pop(collection_id)
    for plugin_id in collection["plugin_ids"]:
        _additions.pop((collection_id, plugin_id), None)
        # An initial list may contain identifiers outside the local catalogue.
        if plugin_id in _links:
            _links[plugin_id].collections.discard(collection_id)


def _drop_install(install_id: str, install: dict[str, Any]) -> None:
    """Remove one contribution to the retained install totals."""
    plugin_id = install["plugin_id"]
    plugin = _plugins.get(plugin_id)
    if plugin is not None:
        _links[plugin_id].installs.remove(install_id)
        plugin["install_count"] -= 1
        developer = _developers.get(plugin["developer_id"])
        if developer is not None:
            developer["total_installs"] -= 1


def _refresh_rating(plugin_id: str) -> None:
    """Set the public count and mean using the exact sum of retained integer votes."""
    links = _links[plugin_id]
    count = len(links.reviews)
    _plugins[plugin_id]["rating_count"] = count
    _plugins[plugin_id]["avg_rating"] = round(links.rating_sum / count, 2) if count else 0.0


def _drop_review(review_id: str, review: dict[str, Any]) -> None:
    """Forget a review and update its plugin's average if the listing survives."""
    plugin_id = review["plugin_id"]
    if plugin_id in _plugins:
        links = _links[plugin_id]
        del links.reviews[review_id]
        links.rating_sum -= review["rating"]
        _refresh_rating(plugin_id)


def _drop_plugin(plugin_id: str) -> int:
    """Retire a listing, its slug, and references from all affected accounts."""
    plugin = _plugins.pop(plugin_id)
    links = _links.pop(plugin_id)
    _slug_index.pop(plugin["slug"], None)
    developer = _developers.get(plugin["developer_id"])
    if developer is not None:
        developer["plugins_published"] -= 1
        developer["total_installs"] -= len(links.installs)
    for collection_id in links.collections:
        collection = _collections[collection_id]
        collection["plugin_ids"] = [pid for pid in collection["plugin_ids"] if pid != plugin_id]
        _additions.pop((collection_id, plugin_id), None)
    for install_id in links.installs:
        del _installs[install_id]
    for review_id in links.reviews:
        del _reviews[review_id]
    return 1 + len(links.installs) + len(links.reviews)


def _drop_developer(developer_id: str, developer: dict[str, Any]) -> int:
    """Retire listings of just this developer profile on the account."""
    user_id = developer["user_id"]
    removed = 1
    for plugin_id in _published.keys_for(user_id):
        if _plugins[plugin_id]["developer_id"] == developer_id:
            _published.discard(user_id, plugin_id)
            removed += _drop_plugin(plugin_id)
    return removed


def _store_plugin(user_id: str, candidate: dict[str, Any]) -> None:
    """Validate a complete listing before changing any of the related indices."""
    plugin_id = candidate["id"]
    _plugins[plugin_id] = checked(candidate)
    previous = _published.add(user_id, plugin_id)
    if previous is not None:
        _drop_plugin(previous)


_developers: AccountRecords[str, dict[str, Any]] = AccountRecords(
    lambda _, developer: developer["user_id"], _drop_developer
)
_installs: AccountRecords[str, dict[str, Any]] = AccountRecords(
    lambda _, install: install["user_id"], _drop_install
)
_reviews: AccountRecords[str, dict[str, Any]] = AccountRecords(
    lambda _, review: review["user_id"], _drop_review
)
_collection_creators: AccountRecords[str, str] = AccountRecords(
    lambda _, creator: creator, _drop_collection
)
_additions: AccountRecords[tuple[str, str], str] = AccountRecords(
    lambda _, author: author, _drop_addition
)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _parse_enum(value: str, enum_cls: type[StrEnum], field_name: str) -> Any:
    try:
        return enum_cls(value)
    except ValueError as exc:
        raise HTTPException(400, f"Invalid {field_name}: {value}") from exc


def _require_plugin(plugin_id: str) -> dict[str, Any]:
    plugin = _plugins.get(plugin_id)
    if plugin is None:
        raise HTTPException(404, "Plugin not found")
    return plugin


def _require_developer(dev_id: str) -> dict[str, Any]:
    dev = _developers.get(dev_id)
    if dev is None:
        raise HTTPException(404, "Developer not found")
    return dev


# The account that owns a developer record is private; the public catalogue
# (list/get developer) must not disclose which user account is behind a
# developer profile.
_PRIVATE_DEVELOPER_FIELDS = frozenset({"user_id", "tier_grants"})


def _public_developer(developer: dict[str, Any]) -> dict[str, Any]:
    """Return a developer view with the owning account id stripped."""
    return {k: v for k, v in developer.items() if k not in _PRIVATE_DEVELOPER_FIELDS}


def _public_review(review: dict[str, Any], caller_id: str) -> dict[str, Any]:
    """Return a public review view with the reviewer account id stripped."""
    view = {k: v for k, v in review.items() if k != "user_id"}
    view["is_you"] = review["user_id"] == caller_id
    return view


def _plugin_owner(plugin: dict[str, Any]) -> str | None:
    """Resolve the user account that owns ``plugin`` via its developer.

    Returns ``None`` when the developer row is missing (an orphaned plugin),
    so no caller is ever treated as its owner.
    """
    dev = _developers.get(str(plugin.get("developer_id", "")))
    return dev.get("user_id") if dev is not None else None


def _owned_plugin(plugin_id: str, user_id: str) -> dict[str, Any]:
    """Return the plugin only when ``user_id`` owns its developer account.

    Raises 404 when the plugin does not exist and 403 when it exists but is
    owned by another user (including the orphaned-developer case).
    """
    plugin = _plugins.get(plugin_id)
    if plugin is None:
        raise HTTPException(404, "Plugin not found")
    if _plugin_owner(plugin) != user_id:
        raise HTTPException(403, "Not the plugin owner")
    return plugin


# -----------------------------------------------------------------------------
# Request models
# -----------------------------------------------------------------------------


class RegisterDevRequest(BaseModel):
    """Request payload for registering a developer profile for the caller."""

    display_name: str = Field(..., min_length=1, max_length=200)
    tier: str = "free"


class PublishPluginRequest(BaseModel):
    """Request payload for publishing a new plugin under an owned developer profile."""

    model_config = ConfigDict(allow_inf_nan=False)
    name: str = Field(..., min_length=1, max_length=200)
    slug: str = Field(..., min_length=1, max_length=120)
    developer_id: str
    category: str
    description: str = ""
    short_description: str = ""
    pricing: str = "free"
    price: float = Field(0.0, ge=0.0)
    version: str = "1.0.0"
    tags: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)

    @field_validator("price", mode="before")
    @classmethod
    def _no_bool_price(cls, value: Any) -> Any:
        return _reject_bool(value)


class PublishVersionRequest(BaseModel):
    """Request payload for appending a new version entry to an owned plugin."""

    version: str = Field(..., min_length=1)
    changelog: str = ""


class UpdatePluginRequest(BaseModel):
    """Partial update payload for editable metadata on an owned plugin."""

    description: str | None = None
    short_description: str | None = None
    featured: bool | None = None
    tags: list[str] | None = None


class AddReviewRequest(BaseModel):
    """User review payload containing an integer 1–5 star rating and optional prose."""

    rating: int = Field(..., ge=1, le=5)
    title: str = ""
    body: str = ""

    @field_validator("rating", mode="before")
    @classmethod
    def _no_bool_rating(cls, value: Any) -> Any:
        return _reject_bool(value)


class CreateCollectionRequest(BaseModel):
    """Request payload for creating a curated plugin collection."""

    name: str = Field(..., min_length=1, max_length=200)
    description: str = ""
    plugin_ids: list[str] = Field(default_factory=list)
    curated_by: str = ""


class AddToCollectionRequest(BaseModel):
    """Request payload adding a plugin identifier to an existing collection."""

    plugin_id: str = Field(..., min_length=1)


# -----------------------------------------------------------------------------
# Status
# -----------------------------------------------------------------------------


@router.get("/status")
def status(_operator: str = Depends(require_operator)) -> dict[str, Any]:
    """Report developer, plugin, install and review totals; operators only.

    Availability is answered for everyone by the public ``/health`` route; these totals
    are business figures, not something a caller needs to use the marketplace.
    """
    with _LOCK:
        return {
            "status": "healthy",
            "engine": "Plugin Marketplace",
            "version": "1.0.0",
            "total_developers": len(_developers),
            "total_plugins": len(_plugins),
            "total_installs": sum(p["install_count"] for p in _plugins.values()),
            "total_reviews": len(_reviews),
            "total_collections": len(_collections),
        }


# -----------------------------------------------------------------------------
# Developers
# -----------------------------------------------------------------------------


@router.post("/developers")
def register_developer(
    request: RegisterDevRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Register a developer account bound to the authenticated caller."""
    tier = _parse_enum(request.tier, DeveloperTier, "tier")
    dev_id = f"dev_{uuid.uuid4().hex[:12]}"
    # The requested tier is only a request. This compatibility surface never grants one:
    # verification and revenue share are granted by an operator on the canonical
    # marketplace (``POST /api/v1/marketplace/developers/{developer_id}/tier``), which
    # this route family converges onto. The record keeps the canonical shape.
    record = {
        "id": dev_id,
        "user_id": user_id,
        "display_name": request.display_name,
        **requested_terms(tier.value),
        "plugins_published": 0,
        "total_installs": 0,
        "created_at": _now_iso(),
    }
    with _LOCK:
        _developers[dev_id] = record
    return dict(record)


@router.get("/developers")
def list_developers() -> dict[str, Any]:
    """List public developer profiles with private account ids omitted."""
    with _LOCK:
        return {"developers": [_public_developer(d) for d in _developers.values()]}


@router.get("/developers/{dev_id}")
def get_developer(dev_id: str) -> dict[str, Any]:
    """Return one public developer profile by id, or 404 when absent."""
    with _LOCK:
        return _public_developer(_require_developer(dev_id))


@router.get("/developers/{dev_id}/stats")
def developer_stats(dev_id: str) -> dict[str, Any]:
    """Return aggregate plugin count, install total, and mean rating for a developer."""
    with _LOCK:
        dev = _require_developer(dev_id)
        owned = [p for p in _plugins.values() if p["developer_id"] == dev_id]
        total_installs = sum(p["install_count"] for p in owned)
        avg_rating = round(sum(p["avg_rating"] for p in owned) / len(owned), 2) if owned else 0.0
    return {
        "developer_id": dev_id,
        "display_name": dev["display_name"],
        "tier": dev["tier"],
        "plugins_published": len(owned),
        "total_installs": total_installs,
        "average_plugin_rating": avg_rating,
        "revenue_share_pct": dev["revenue_share_pct"],
    }


# -----------------------------------------------------------------------------
# Plugins
# -----------------------------------------------------------------------------


def _build_plugin_record(
    request: PublishPluginRequest,
    developer_id: str,
    slug: str,
    category: PluginCategory,
    pricing: PricingModel,
) -> dict[str, Any]:
    plugin_id = f"plg_{uuid.uuid4().hex[:12]}"
    now = _now_iso()
    return {
        "id": plugin_id,
        "name": request.name,
        "slug": slug,
        "developer_id": developer_id,
        "category": category.value,
        "description": request.description,
        "short_description": request.short_description,
        "icon_url": "",
        "status": PluginStatus.PUBLISHED.value,
        "pricing": pricing.value,
        "price": request.price,
        "versions": [
            {
                "version": request.version,
                "changelog": "Initial release",
                "min_app_version": "",
                "published_at": now,
            }
        ],
        "current_version": request.version,
        "dependencies": list(request.dependencies),
        "tags": list(request.tags),
        "install_count": 0,
        "avg_rating": 0.0,
        "rating_count": 0,
        "featured": False,
        "created_at": now,
        "updated_at": now,
    }


@router.post("/plugins")
def publish_plugin(
    request: PublishPluginRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Publish a plugin under an owned developer profile with a unique canonical slug."""
    slug = _normalise_slug(request.slug)
    category = _parse_enum(request.category, PluginCategory, "category")
    pricing = _parse_enum(request.pricing, PricingModel, "pricing")
    with _LOCK:
        developer = _developers.get(request.developer_id)
        if developer is None or slug in _slug_index:
            # Conflated 400 (contract-locked with standalone): existence of a
            # developer id or slug is not disclosed to a non-owner.
            raise HTTPException(400, "Slug taken or developer not found")
        if developer.get("user_id") != user_id:
            raise HTTPException(403, "Not the developer owner")
        plugin = _build_plugin_record(request, request.developer_id, slug, category, pricing)
        _store_plugin(user_id, plugin)
        _links[plugin["id"]] = _PluginLinks()
        _slug_index[slug] = plugin["id"]
        _developers[request.developer_id]["plugins_published"] += 1
    return dict(plugin)


def _matches_search_filters(
    plugin: dict[str, Any],
    query: str | None,
    category: PluginCategory | None,
    pricing: PricingModel | None,
) -> bool:
    if plugin["status"] != PluginStatus.PUBLISHED.value:
        return False
    if category is not None and plugin["category"] != category.value:
        return False
    if pricing is not None and plugin["pricing"] != pricing.value:
        return False
    if query is not None:
        haystack = (plugin["name"] + " " + plugin["description"] + " " + plugin["slug"]).lower()
        if query.lower() not in haystack:
            return False
    return True


@router.get("/plugins")
def search_plugins(
    query: str | None = Query(None),
    category: str | None = Query(None),
    pricing: str | None = Query(None),
    sort_by: str = Query("installs"),
    limit: int = Query(50, ge=1, le=200),
) -> dict[str, Any]:
    """Search published plugins by substring, category, and pricing, sorted and capped."""
    cat = _parse_enum(category, PluginCategory, "category") if category else None
    pm = _parse_enum(pricing, PricingModel, "pricing") if pricing else None
    if sort_by not in {"installs", "rating", "newest"}:
        raise HTTPException(400, f"Invalid sort_by: {sort_by}")
    with _LOCK:
        candidates = [
            dict(p) for p in _plugins.values() if _matches_search_filters(p, query, cat, pm)
        ]
    if sort_by == "installs":
        candidates.sort(key=lambda p: p["install_count"], reverse=True)
    elif sort_by == "rating":
        candidates.sort(key=lambda p: p["avg_rating"], reverse=True)
    else:
        candidates.sort(key=lambda p: p["created_at"], reverse=True)
    return {"plugins": candidates[:limit]}


@router.get("/plugins/featured")
def featured_plugins() -> dict[str, Any]:
    """List currently published plugins flagged as featured."""
    with _LOCK:
        return {
            "plugins": [
                dict(p)
                for p in _plugins.values()
                if p["featured"] and p["status"] == PluginStatus.PUBLISHED.value
            ]
        }


@router.get("/plugins/trending")
def trending_plugins(limit: int = Query(10, ge=1, le=50)) -> dict[str, Any]:
    """List top published plugins ranked by install count and creation time."""
    with _LOCK:
        items = sorted(
            (dict(p) for p in _plugins.values() if p["status"] == PluginStatus.PUBLISHED.value),
            key=lambda p: (p["install_count"], p["created_at"]),
            reverse=True,
        )
    return {"plugins": items[:limit]}


@router.get("/plugins/slug/{slug}")
def get_plugin_by_slug(slug: str) -> dict[str, Any]:
    """Look up a plugin by canonical slug, or return 404 when absent."""
    canonical = slug.strip().lower()
    with _LOCK:
        plugin_id = _slug_index.get(canonical)
        if plugin_id is None:
            raise HTTPException(404, "Plugin not found")
        return dict(_plugins[plugin_id])


@router.get("/plugins/{plugin_id}")
def get_plugin(plugin_id: str) -> dict[str, Any]:
    """Return one plugin record by id, or 404 when absent."""
    with _LOCK:
        return dict(_require_plugin(plugin_id))


@router.put("/plugins/{plugin_id}")
def update_plugin(
    plugin_id: str,
    request: UpdatePluginRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Update editable fields on an owned plugin, or 403/404 when unauthorised/absent."""
    with _LOCK:
        plugin = _owned_plugin(plugin_id, user_id)
        updates = request.model_dump(exclude_none=True)
        plugin = {**plugin, **updates, "updated_at": _now_iso()}
        _store_plugin(user_id, plugin)
        return dict(plugin)


@router.post("/plugins/{plugin_id}/versions")
def publish_version(
    plugin_id: str,
    request: PublishVersionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Append a new release entry and update ``current_version`` on an owned plugin."""
    with _LOCK:
        plugin = _owned_plugin(plugin_id, user_id)
        now = _now_iso()
        entry = {
            "version": request.version,
            "changelog": request.changelog,
            "min_app_version": "",
            "published_at": now,
        }
        _store_plugin(
            user_id,
            {
                **plugin,
                "versions": [*plugin["versions"], entry][-RECORDS_PER_ACCOUNT:],
                "current_version": request.version,
                "updated_at": now,
            },
        )
    return {"ok": True, "version": request.version}


@router.post("/plugins/{plugin_id}/suspend")
def suspend_plugin(
    plugin_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Suspend an owned active plugin so it is excluded from discovery and installs."""
    with _LOCK:
        plugin = _plugins.get(plugin_id)
        if plugin is None or plugin["status"] == PluginStatus.SUSPENDED.value:
            raise HTTPException(400, "Cannot suspend")
        if _plugin_owner(plugin) != user_id:
            raise HTTPException(403, "Not the plugin owner")
        _store_plugin(
            user_id, {**plugin, "status": PluginStatus.SUSPENDED.value, "updated_at": _now_iso()}
        )
    return {"ok": True}


# -----------------------------------------------------------------------------
# Installs
# -----------------------------------------------------------------------------


@router.post("/plugins/{plugin_id}/install")
def install_plugin(
    plugin_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Record a plugin installation for the caller when the plugin is published."""
    with _LOCK:
        plugin = _plugins.get(plugin_id)
        if plugin is None or plugin["status"] != PluginStatus.PUBLISHED.value:
            raise HTTPException(400, "Cannot install")
        install_id = f"ins_{uuid.uuid4().hex[:12]}"
        record = {
            "id": install_id,
            "plugin_id": plugin_id,
            "user_id": user_id,
            "version": plugin["current_version"],
            "status": InstallStatus.INSTALLED.value,
            "installed_at": _now_iso(),
        }
        _installs[install_id] = checked(record)
        _links.setdefault(plugin_id, _PluginLinks()).installs.add(install_id)
        plugin["install_count"] += 1
        developer = _developers.get(plugin["developer_id"])
        if developer is not None:
            developer["total_installs"] += 1
    return dict(record)


@router.post("/plugins/{plugin_id}/uninstall")
def uninstall_plugin(
    plugin_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Mark the caller's active installation of a plugin as uninstalled, or 400."""
    with _LOCK:
        for inst in _installs.values_for(user_id):
            if (
                inst["plugin_id"] == plugin_id
                and inst["user_id"] == user_id
                and inst["status"] == InstallStatus.INSTALLED.value
            ):
                _installs[inst["id"]] = checked({**inst, "status": InstallStatus.UNINSTALLED.value})
                return {"ok": True}
    raise HTTPException(400, "Not installed")


@router.get("/users/{path_user_id}/installs")
def user_installs(
    path_user_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List the authenticated caller's currently installed plugins."""
    # A user's install list is private to the token user.
    del path_user_id
    with _LOCK:
        owned = [
            dict(i)
            for i in _installs.values_for(user_id)
            if i["user_id"] == user_id and i["status"] == InstallStatus.INSTALLED.value
        ]
    return {"installs": owned}


# -----------------------------------------------------------------------------
# Reviews
# -----------------------------------------------------------------------------


@router.post("/plugins/{plugin_id}/reviews")
def add_review(
    plugin_id: str,
    request: AddReviewRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Record one review per caller per plugin and recompute the plugin mean rating."""
    with _LOCK:
        plugin = _plugins.get(plugin_id)
        if plugin is None:
            raise HTTPException(400, "Invalid rating, plugin not found, or already reviewed")
        # one-per-user-per-plugin guard
        for r in _reviews.values_for(user_id):
            if r["plugin_id"] == plugin_id and r["user_id"] == user_id:
                raise HTTPException(400, "Invalid rating, plugin not found, or already reviewed")
        review_id = f"rev_{uuid.uuid4().hex[:12]}"
        record = {
            "id": review_id,
            "plugin_id": plugin_id,
            "user_id": user_id,
            "rating": request.rating,
            "title": request.title,
            "body": request.body,
            "status": "visible",
            "helpful_count": 0,
            "created_at": _now_iso(),
        }
        _reviews[review_id] = checked(record)
        links = _links.setdefault(plugin_id, _PluginLinks())
        links.reviews[review_id] = None
        links.rating_sum += request.rating
        _refresh_rating(plugin_id)
    return dict(record)


@router.get("/plugins/{plugin_id}/reviews")
def get_reviews(
    plugin_id: str,
    limit: int = Query(50, ge=1, le=200),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List up to ``limit`` public review views submitted for one plugin."""
    with _LOCK:
        links = _links.get(plugin_id)
        items = (
            [_public_review(_reviews[rid], user_id) for rid in islice(links.reviews, limit)]
            if links is not None
            else []
        )
    return {"reviews": items}


@router.post("/reviews/{review_id}/helpful")
def mark_helpful(review_id: str) -> dict[str, Any]:
    """Increment the helpful counter on one review, or return 404 when absent."""
    with _LOCK:
        review = _reviews.get(review_id)
        if review is None:
            raise HTTPException(404, "Review not found")
        review["helpful_count"] += 1
    return {"ok": True}


# -----------------------------------------------------------------------------
# Collections
# -----------------------------------------------------------------------------


@router.post("/collections")
def create_collection(
    request: CreateCollectionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Create a curated collection grouping plugin identifiers."""
    col_id = f"col_{uuid.uuid4().hex[:12]}"
    record = {
        "id": col_id,
        "name": request.name,
        "description": request.description,
        "plugin_ids": list(request.plugin_ids),
        "curated_by": request.curated_by,
        "created_at": _now_iso(),
    }
    with _LOCK:
        _collections[col_id] = checked(record)
        _collection_creators[col_id] = user_id
        for pid in request.plugin_ids:
            if pid in _links:
                _links[pid].collections.add(col_id)
    return dict(record)


@router.get("/collections")
def list_collections() -> dict[str, Any]:
    """List all curated plugin collections."""
    with _LOCK:
        return {"collections": [dict(c) for c in _collections.values()]}


@router.get("/collections/{col_id}")
def get_collection(col_id: str) -> dict[str, Any]:
    """Return one curated collection by id, or 404 when absent."""
    with _LOCK:
        col = _collections.get(col_id)
        if col is None:
            raise HTTPException(404, "Collection not found")
        return dict(col)


@router.post("/collections/{col_id}/plugins")
def add_to_collection(
    col_id: str, request: AddToCollectionRequest, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Add an existing plugin to a collection idempotently, or 400 when missing."""
    with _LOCK:
        col = _collections.get(col_id)
        if col is None or request.plugin_id not in _plugins:
            raise HTTPException(400, "Collection or plugin not found")
        if request.plugin_id not in col["plugin_ids"]:
            checked({**col, "plugin_ids": [*col["plugin_ids"], request.plugin_id]})
            _additions[col_id, request.plugin_id] = user_id
            col["plugin_ids"].append(request.plugin_id)
            _links.setdefault(request.plugin_id, _PluginLinks()).collections.add(col_id)
    return {"ok": True}


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s developer profiles, owned plugins, installs, and reviews.

    Recomputes surviving plugins' install counts, developer install totals,
    review counts, and average ratings under :data:`_LOCK`.
    """
    removed = 0
    with _LOCK:
        for cid in _collection_creators.keys_for(user_id):
            _drop_collection(cid, _collection_creators.pop(cid))
            removed += 1
        for key in _additions.keys_for(user_id):
            _drop_addition(key, _additions.pop(key))
            removed += 1
        for did in _developers.keys_for(user_id):
            removed += _drop_developer(did, _developers.pop(did))
        for iid in _installs.keys_for(user_id):
            _drop_install(iid, _installs.pop(iid))
            removed += 1
        for rid in _reviews.keys_for(user_id):
            _drop_review(rid, _reviews.pop(rid))
            removed += 1
    return removed
