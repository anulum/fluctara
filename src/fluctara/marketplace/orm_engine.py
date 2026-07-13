# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Orm Engine
"""ORM-backed marketplace engine — developers, plugins, installs, reviews, collections."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMMarketplaceEngine(PersistentEngineMixin):
    """Marketplace engine with persistent storage."""

    _engine_name = "marketplace"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    # --- Developers ---

    def register_developer(
        self, user_id: str, display_name: str, tier: str = "free"
    ) -> dict[str, Any]:
        did = uuid.uuid4().hex[:16]
        data = {
            "developer_id": did,
            "user_id": user_id,
            "display_name": display_name,
            "tier": tier,
            "plugin_count": 0,
            "total_revenue": 0,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("developer", did, data, user_id=user_id)
        return data

    def list_developers(self) -> list[dict[str, Any]]:
        return self._list_entities("developer", limit=100)

    def get_developer(self, developer_id: str) -> dict[str, Any] | None:
        return self._load("developer", developer_id)

    def developer_revenue_stats(self, developer_id: str) -> dict[str, Any] | None:
        d = self._load("developer", developer_id)
        if not d:
            return None
        return {
            "developer_id": developer_id,
            "total_revenue": d.get("total_revenue", 0),
            "plugin_count": d.get("plugin_count", 0),
        }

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
    ) -> dict[str, Any] | None:
        d = self._load("developer", developer_id)
        if not d:
            return None
        pid = uuid.uuid4().hex[:16]
        slug = name.lower().replace(" ", "-")
        data = {
            "plugin_id": pid,
            "developer_id": developer_id,
            "name": name,
            "slug": slug,
            "description": description,
            "category": category,
            "pricing": pricing,
            "price_cents": price_cents,
            "version": version,
            "tags": tags or [],
            "installs": 0,
            "rating": 0.0,
            "rating_count": 0,
            "status": "published",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("plugin", pid, data)
        return data

    def add_version(
        self, plugin_id: str, version: str, changelog: str = ""
    ) -> dict[str, Any] | None:
        p = self._load("plugin", plugin_id)
        if not p:
            return None
        vid = uuid.uuid4().hex[:16]
        data = {
            "version_id": vid,
            "plugin_id": plugin_id,
            "version": version,
            "changelog": changelog,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("plugin_version", vid, data)
        p["version"] = version
        self._store("plugin", plugin_id, p)
        return data

    def get_plugin(self, plugin_id: str) -> dict[str, Any] | None:
        return self._load("plugin", plugin_id)

    def get_plugin_by_slug(self, slug: str) -> dict[str, Any] | None:
        all_p = self._list_entities("plugin", limit=500)
        return next((p for p in all_p if p.get("slug") == slug), None)

    def search_plugins(
        self,
        query: str = "",
        category: str | None = None,
        pricing: str | None = None,
        sort: str = "installs",
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        plugins = self._list_entities("plugin", limit=500)
        if query:
            q = query.lower()
            plugins = [
                p
                for p in plugins
                if q in p.get("name", "").lower() or q in p.get("description", "").lower()
            ]
        if category:
            plugins = [p for p in plugins if p.get("category") == category]
        if pricing:
            plugins = [p for p in plugins if p.get("pricing") == pricing]
        return plugins[:limit]

    def featured_plugins(self) -> list[dict[str, Any]]:
        return self._list_entities("plugin", limit=10)

    def trending_plugins(self) -> list[dict[str, Any]]:
        plugins = self._list_entities("plugin", limit=50)
        plugins.sort(key=lambda p: p.get("installs", 0), reverse=True)
        return plugins[:10]

    def install_plugin(self, plugin_id: str, user_id: str) -> dict[str, Any] | None:
        p = self._load("plugin", plugin_id)
        if not p:
            return None
        iid = uuid.uuid4().hex[:16]
        data = {
            "install_id": iid,
            "plugin_id": plugin_id,
            "user_id": user_id,
            "installed_at": datetime.now(UTC).isoformat(),
        }
        self._store("install", iid, data, user_id=user_id)
        p["installs"] = p.get("installs", 0) + 1
        self._store("plugin", plugin_id, p)
        return data

    def uninstall_plugin(self, plugin_id: str, user_id: str) -> bool:
        installs = self._list_entities("install", user_id=user_id, limit=500)
        for i in installs:
            if i.get("plugin_id") == plugin_id:
                return self._delete("install", i["install_id"])
        return False

    def list_user_installs(self, user_id: str) -> list[dict[str, Any]]:
        return self._list_entities("install", user_id=user_id, limit=100)

    # --- Reviews ---

    def add_review(
        self,
        plugin_id: str,
        user_id: str,
        rating: int,
        title: str = "",
        body: str = "",
    ) -> dict[str, Any] | None:
        p = self._load("plugin", plugin_id)
        if not p:
            return None
        rid = uuid.uuid4().hex[:16]
        data = {
            "review_id": rid,
            "plugin_id": plugin_id,
            "user_id": user_id,
            "rating": rating,
            "title": title,
            "body": body,
            "helpful_votes": 0,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("review", rid, data, user_id=user_id)
        return data

    def list_reviews(self, plugin_id: str, limit: int = 20) -> list[dict[str, Any]]:
        all_r = self._list_entities("review", limit=500)
        return [r for r in all_r if r.get("plugin_id") == plugin_id][:limit]

    def vote_helpful(self, review_id: str, voter_id: str) -> bool | None:
        """Count one helpful vote per voter per review (vote-stuffing guard).

        The vote claim is a separate ``review_vote`` entity keyed by
        ``{review_id}:{voter_id}`` so voter identities never appear in review
        payloads, and inserted via the get-or-create ``_store_if_absent`` — a
        fresh nonce distinguishes "this call inserted the claim" from "another
        vote already held it", so two concurrent repeats cannot both count.
        The counter itself increments under ``_mutate`` (per-key serialised),
        so concurrent votes by different users all survive.

        Returns ``True`` when the vote was counted, ``False`` when this voter
        already voted (count unchanged — repeats are idempotent, not an
        error), and ``None`` when the review does not exist.
        """
        if self._load("review", review_id) is None:
            return None
        nonce = uuid.uuid4().hex
        claim = {
            "review_id": review_id,
            "voter_id": voter_id,
            "voted_at": datetime.now(UTC).isoformat(),
            "nonce": nonce,
        }
        stored = self._store_if_absent(
            "review_vote", f"{review_id}:{voter_id}", claim, user_id=voter_id
        )
        if stored.get("nonce") != nonce:
            return False
        self._mutate(
            "review",
            review_id,
            lambda r: {**r, "helpful_votes": r.get("helpful_votes", 0) + 1},
        )
        return True

    # --- Collections ---

    def create_collection(
        self,
        name: str,
        description: str = "",
        plugin_ids: list[str] | None = None,
        curator_id: str = "",
    ) -> dict[str, Any]:
        cid = uuid.uuid4().hex[:16]
        data = {
            "collection_id": cid,
            "name": name,
            "description": description,
            "plugin_ids": plugin_ids or [],
            "curator_id": curator_id,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("collection", cid, data)
        return data

    def list_collections(self) -> list[dict[str, Any]]:
        return self._list_entities("collection", limit=100)

    def get_collection(self, collection_id: str) -> dict[str, Any] | None:
        return self._load("collection", collection_id)
