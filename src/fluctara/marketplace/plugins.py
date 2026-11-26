# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Plugin Marketplace
"""Plugin marketplace.

Developer accounts, publishing, search, installs, reviews, collections.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from fluctara.marketplace.developer_terms import (
    grant_terms,
    needs_operator_review,
    requested_terms,
    require_known_tier,
)


class PluginCategory(StrEnum):
    AUDIO = "audio"
    BIOFEEDBACK = "biofeedback"
    CLINICAL = "clinical"
    VISUALIZATION = "visualization"
    ANALYTICS = "analytics"
    INTEGRATION = "integration"
    THEME = "theme"
    OTHER = "other"


class PluginStatus(StrEnum):
    DRAFT = "draft"
    IN_REVIEW = "in_review"
    PUBLISHED = "published"
    SUSPENDED = "suspended"
    DEPRECATED = "deprecated"


class PricingModel(StrEnum):
    FREE = "free"
    ONE_TIME = "one_time"
    SUBSCRIPTION = "subscription"
    FREEMIUM = "freemium"


class DeveloperTier(StrEnum):
    FREE = "free"
    VERIFIED = "verified"
    PREMIUM = "premium"


@dataclass
class DeveloperAccount:
    developer_id: str
    user_id: str
    display_name: str
    tier: str = "free"
    verified: bool = False
    plugin_ids: list[str] = field(default_factory=list)
    total_installs: int = 0
    revenue_share_pct: float = 70.0
    created_at: str = ""
    requested_tier: str = "free"
    tier_grants: list[dict[str, Any]] = field(default_factory=list)


@dataclass
class PluginVersion:
    version: str
    changelog: str = ""
    min_fluctara_version: str = ""
    published_at: str = ""


@dataclass
class Plugin:
    plugin_id: str
    developer_id: str
    name: str
    slug: str
    description: str
    category: str = "other"
    status: str = "draft"
    pricing: str = "free"
    price_cents: int = 0
    current_version: str = "0.1.0"
    versions: list[PluginVersion] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    install_count: int = 0
    avg_rating: float = 0.0
    rating_count: int = 0
    featured: bool = False
    created_at: str = ""
    updated_at: str = ""


@dataclass
class PluginInstall:
    install_id: str
    plugin_id: str
    user_id: str
    version: str
    installed_at: str = ""
    uninstalled_at: str | None = None


@dataclass
class PluginReview:
    review_id: str
    plugin_id: str
    user_id: str
    rating: int
    title: str = ""
    body: str = ""
    helpful_votes: int = 0
    created_at: str = ""


@dataclass
class Collection:
    collection_id: str
    name: str
    description: str = ""
    plugin_ids: list[str] = field(default_factory=list)
    curator_id: str = ""
    created_at: str = ""


def _make_slug(name: str) -> str:
    return name.lower().replace(" ", "-").replace("_", "-")[:64]


class PluginMarketplace:
    """In-memory plugin marketplace: developers, plugins, installs, reviews, collections."""

    def __init__(self) -> None:
        self._developers: dict[str, DeveloperAccount] = {}
        self._plugins: dict[str, Plugin] = {}
        self._slug_index: dict[str, str] = {}
        self._installs: dict[str, list[PluginInstall]] = {}
        self._reviews: dict[str, list[PluginReview]] = {}
        # Voter identities are kept OUTSIDE the PluginReview dataclass so that
        # asdict()-based review payloads can never leak who voted.
        self._helpful_voters: dict[str, set[str]] = {}
        self._collections: dict[str, Collection] = {}

    # --- Developers ---

    def register_developer(
        self, user_id: str, display_name: str, tier: str = "free"
    ) -> DeveloperAccount:
        """Register a developer; ``tier`` is only a request an operator decides on.

        Raises
        ------
        fluctara.marketplace.developer_terms.UnknownDeveloperTierError
            If ``tier`` is not a known tier.
        """
        did = uuid.uuid4().hex[:12]
        dev = DeveloperAccount(
            developer_id=did,
            user_id=user_id,
            display_name=display_name,
            created_at=datetime.now(UTC).isoformat(),
            **requested_terms(tier),
        )
        self._developers[did] = dev
        return dev

    def grant_developer_tier(
        self, developer_id: str, tier: str, operator_id: str
    ) -> DeveloperAccount | None:
        """Grant ``tier`` to a developer as ``operator_id`` and record the grant.

        Raises
        ------
        fluctara.marketplace.developer_terms.UnknownDeveloperTierError
            If ``tier`` is not a known tier.
        """
        require_known_tier(tier)
        dev = self._developers.get(developer_id)
        if dev is None:
            return None
        terms = grant_terms(asdict(dev), tier, operator_id)
        dev.tier = terms["tier"]
        dev.verified = terms["verified"]
        dev.revenue_share_pct = terms["revenue_share_pct"]
        dev.tier_grants = terms["tier_grants"]
        return dev

    def developers_pending_review(self) -> list[dict[str, Any]]:
        """Return developers whose tier or tier request no operator has decided yet."""
        return [
            d for d in (asdict(x) for x in self._developers.values()) if needs_operator_review(d)
        ]

    def get_developer(self, developer_id: str) -> dict[str, Any] | None:
        d = self._developers.get(developer_id)
        return asdict(d) if d else None

    def list_developers(self) -> list[dict[str, Any]]:
        return [asdict(d) for d in self._developers.values()]

    # --- Plugins ---

    def publish_plugin(
        self,
        developer_id: str,
        name: str,
        description: str,
        category: str = "other",
        pricing: str = "free",
        price_cents: int = 0,
        version: str = "1.0.0",
        tags: list[str] | None = None,
    ) -> Plugin | None:
        dev = self._developers.get(developer_id)
        if not dev:
            return None
        pid = uuid.uuid4().hex[:12]
        slug = _make_slug(name)
        suffix = 0
        base_slug = slug
        while slug in self._slug_index:
            suffix += 1
            slug = f"{base_slug}-{suffix}"

        now = datetime.now(UTC).isoformat()
        ver = PluginVersion(version=version, published_at=now)
        plugin = Plugin(
            plugin_id=pid,
            developer_id=developer_id,
            name=name,
            slug=slug,
            description=description,
            category=category,
            status="published",
            pricing=pricing,
            price_cents=price_cents,
            current_version=version,
            versions=[ver],
            tags=tags or [],
            created_at=now,
            updated_at=now,
        )
        self._plugins[pid] = plugin
        self._slug_index[slug] = pid
        dev.plugin_ids.append(pid)
        return plugin

    def add_version(
        self, plugin_id: str, version: str, changelog: str = ""
    ) -> PluginVersion | None:
        p = self._plugins.get(plugin_id)
        if not p:
            return None
        ver = PluginVersion(
            version=version, changelog=changelog, published_at=datetime.now(UTC).isoformat()
        )
        p.versions.append(ver)
        p.current_version = version
        p.updated_at = datetime.now(UTC).isoformat()
        return ver

    def get_plugin(self, plugin_id: str) -> dict[str, Any] | None:
        p = self._plugins.get(plugin_id)
        return asdict(p) if p else None

    def get_plugin_by_slug(self, slug: str) -> dict[str, Any] | None:
        pid = self._slug_index.get(slug)
        return self.get_plugin(pid) if pid else None

    def search_plugins(
        self,
        query: str = "",
        category: str | None = None,
        pricing: str | None = None,
        sort: str = "installs",
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        results = [p for p in self._plugins.values() if p.status == "published"]
        if query:
            q = query.lower()
            results = [
                p
                for p in results
                if q in p.name.lower() or q in p.description.lower() or q in p.slug
            ]
        if category:
            results = [p for p in results if p.category == category]
        if pricing:
            results = [p for p in results if p.pricing == pricing]

        key_map = {
            "installs": lambda p: p.install_count,
            "rating": lambda p: p.avg_rating,
            "newest": lambda p: p.created_at,
            "updated": lambda p: p.updated_at,
        }
        results.sort(key=key_map.get(sort, key_map["installs"]), reverse=True)
        return [asdict(p) for p in results[:limit]]

    def featured_plugins(self, limit: int = 10) -> list[dict[str, Any]]:
        return [asdict(p) for p in self._plugins.values() if p.featured][:limit]

    def trending_plugins(self, limit: int = 10) -> list[dict[str, Any]]:
        ranked = sorted(self._plugins.values(), key=lambda p: p.install_count, reverse=True)
        return [asdict(p) for p in ranked if p.status == "published"][:limit]

    # --- Installs ---

    def install_plugin(self, plugin_id: str, user_id: str) -> PluginInstall | None:
        p = self._plugins.get(plugin_id)
        if not p:
            return None
        existing = self._installs.get(plugin_id, [])
        if any(i.user_id == user_id and i.uninstalled_at is None for i in existing):
            return None
        iid = uuid.uuid4().hex[:12]
        inst = PluginInstall(
            iid, plugin_id, user_id, p.current_version, datetime.now(UTC).isoformat()
        )
        self._installs.setdefault(plugin_id, []).append(inst)
        p.install_count += 1
        dev = self._developers.get(p.developer_id)
        if dev:
            dev.total_installs += 1
        return inst

    def uninstall_plugin(self, plugin_id: str, user_id: str) -> bool:
        for inst in self._installs.get(plugin_id, []):
            if inst.user_id == user_id and inst.uninstalled_at is None:
                inst.uninstalled_at = datetime.now(UTC).isoformat()
                p = self._plugins.get(plugin_id)
                if p:
                    p.install_count = max(0, p.install_count - 1)
                return True
        return False

    def list_user_installs(self, user_id: str) -> list[dict[str, Any]]:
        out = []
        for installs in self._installs.values():
            for i in installs:
                if i.user_id == user_id and i.uninstalled_at is None:
                    out.append(asdict(i))
        return out

    # --- Reviews ---

    def add_review(
        self, plugin_id: str, user_id: str, rating: int, title: str = "", body: str = ""
    ) -> PluginReview | None:
        if plugin_id not in self._plugins:
            return None
        rating = max(1, min(5, rating))
        rid = uuid.uuid4().hex[:12]
        review = PluginReview(
            rid, plugin_id, user_id, rating, title, body, 0, datetime.now(UTC).isoformat()
        )
        self._reviews.setdefault(plugin_id, []).append(review)
        self._recalc_rating(plugin_id)
        return review

    def list_reviews(self, plugin_id: str, limit: int = 20) -> list[dict[str, Any]]:
        revs = self._reviews.get(plugin_id, [])
        return [asdict(r) for r in sorted(revs, key=lambda r: r.created_at, reverse=True)[:limit]]

    def vote_helpful(self, review_id: str, voter_id: str) -> bool | None:
        """Count one helpful vote per voter per review (vote-stuffing guard).

        Returns ``True`` when the vote was counted, ``False`` when this voter
        already voted on the review (the count is unchanged — repeat votes are
        idempotent, not an error), and ``None`` when the review does not exist.
        """
        for revs in self._reviews.values():
            for r in revs:
                if r.review_id == review_id:
                    voters = self._helpful_voters.setdefault(review_id, set())
                    if voter_id in voters:
                        return False
                    voters.add(voter_id)
                    r.helpful_votes += 1
                    return True
        return None

    def _recalc_rating(self, plugin_id: str) -> None:
        revs = self._reviews.get(plugin_id, [])
        p = self._plugins.get(plugin_id)
        if not revs or not p:
            return
        p.rating_count = len(revs)
        p.avg_rating = round(sum(r.rating for r in revs) / len(revs), 2)

    # --- Collections ---

    def create_collection(
        self,
        name: str,
        description: str = "",
        plugin_ids: list[str] | None = None,
        curator_id: str = "",
    ) -> Collection:
        cid = uuid.uuid4().hex[:12]
        coll = Collection(
            cid, name, description, plugin_ids or [], curator_id, datetime.now(UTC).isoformat()
        )
        self._collections[cid] = coll
        return coll

    def list_collections(self) -> list[dict[str, Any]]:
        return [asdict(c) for c in self._collections.values()]

    def get_collection(self, collection_id: str) -> dict[str, Any] | None:
        c = self._collections.get(collection_id)
        return asdict(c) if c else None

    # --- Revenue stats ---

    def developer_revenue_stats(self, developer_id: str) -> dict[str, Any]:
        dev = self._developers.get(developer_id)
        if not dev:
            return {}
        plugins = [self._plugins[pid] for pid in dev.plugin_ids if pid in self._plugins]
        total_installs = sum(p.install_count for p in plugins)
        paid_installs = sum(p.install_count for p in plugins if p.pricing != "free")
        return {
            "developer_id": developer_id,
            "tier": dev.tier,
            "revenue_share_pct": dev.revenue_share_pct,
            "total_plugins": len(plugins),
            "total_installs": total_installs,
            "paid_installs": paid_installs,
        }
