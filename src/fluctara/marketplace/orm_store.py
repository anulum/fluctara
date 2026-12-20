# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Plugin Store
"""ORM-backed plugin store — developers, plugins, installs, reviews, collections."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.models import GenericStore
from fluctara.db.persistent import PersistentEngineMixin
from fluctara.marketplace.developer_terms import (
    grant_terms,
    needs_operator_review,
    requested_terms,
    require_known_tier,
)


def _make_slug(name: str) -> str:
    """Derive a URL-friendly slug from a plugin display name."""
    return name.lower().replace(" ", "-").replace("_", "-")[:64]


class ORMPluginStore(PersistentEngineMixin):
    """Plugin marketplace with persistent storage."""

    _engine_name = "marketplace"

    def __init__(self, db: Session | None = None) -> None:
        """Initialise the store with an optional SQLAlchemy session."""
        self._init_persistent(db)

    # --- Developers ---

    def register_developer(
        self, user_id: str, display_name: str, tier: str = "free"
    ) -> dict[str, Any]:
        """Register a marketplace developer account bound to ``user_id``.

        ``tier`` is only a request: the account starts unverified at the base tier and
        base revenue share until an operator grants a tier
        (:meth:`grant_developer_tier`).

        Parameters
        ----------
        user_id : str
            Account identifier used to scope the operation.
        display_name : str
            Name shown to other users.
        tier : str
            Access level requested or granted.

        Returns
        -------
        dict[str, Any]
            Registered developer details.

        Notes
        -----
        ``fluctara.marketplace.developer_terms.UnknownDeveloperTierError`` — If ``tier``
        is not a known tier.
        """
        did = uuid.uuid4().hex[:16]
        data = {
            "developer_id": did,
            "user_id": user_id,
            "display_name": display_name,
            **requested_terms(tier),
            "plugin_count": 0,
            "total_revenue": 0,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("developer", did, data, user_id=user_id)
        return data

    def grant_developer_tier(
        self, developer_id: str, tier: str, operator_id: str
    ) -> dict[str, Any] | None:
        """Grant ``tier`` to a developer as ``operator_id``, recording the grant.

        Parameters
        ----------
        developer_id : str
            Developer account receiving the grant.
        tier : str
            Access level requested or granted.
        operator_id : str
            Operator authorising the grant.

        Returns
        -------
        dict[str, Any] | None
            The updated developer record, or ``None`` for an unknown developer.

        Notes
        -----
        ``fluctara.marketplace.developer_terms.UnknownDeveloperTierError`` — If ``tier``
        is not a known tier.
        """
        require_known_tier(tier)

        def _apply(record: dict[str, Any]) -> dict[str, Any]:
            return grant_terms(record, tier, operator_id)

        return self._mutate("developer", developer_id, _apply)

    def developers_pending_review(self) -> list[dict[str, Any]]:
        """Return developers whose tier or tier request no operator has decided yet."""
        return [d for d in self._list_entities("developer", limit=None) if needs_operator_review(d)]

    def list_developers(self) -> list[dict[str, Any]]:
        """Return all registered developer accounts."""
        return self._list_entities("developer", limit=None)

    def get_developer(self, developer_id: str) -> dict[str, Any] | None:
        """Return a developer record by ID, or ``None`` if absent."""
        return self._load("developer", developer_id)

    def developer_revenue_stats(self, developer_id: str) -> dict[str, Any] | None:
        """Return earnings and published-plugin count for a developer, or ``None`` if absent."""
        d = self._load("developer", developer_id)
        if not d:
            return None
        return {
            "developer_id": developer_id,
            "tier": d.get("tier", "free"),
            "revenue_share_pct": d.get("revenue_share_pct"),
            "total_revenue": d.get("total_revenue", 0),
            "plugin_count": d.get("plugin_count", 0),
        }

    # --- Plugins ---

    def _legacy_slug_owner(self, slug: str) -> str | None:
        """Return the ``plugin_id`` of any existing plugin already using ``slug``."""
        if self._db is not None:
            rows = (
                self._db.query(GenericStore)
                .filter(
                    GenericStore.engine == self._engine_name,
                    GenericStore.entity_type == "plugin",
                    GenericStore.data_json.contains(json.dumps(slug)),
                )
                .all()
            )
            for row in rows:
                data = self._decode_payload(row.data_json)
                if data.get("slug") == slug and data.get("plugin_id"):
                    return str(data["plugin_id"])
            return None
        for p in self._list_entities("plugin", limit=None):
            if p.get("slug") == slug and p.get("plugin_id"):
                return str(p["plugin_id"])
        return None

    def _reserve_unique_slug(self, name: str, plugin_id: str) -> str:
        """Atomically claim a unique slug for ``plugin_id`` via ``plugin_slug``.

        Backfills any legacy plugin row that already occupies a candidate slug
        without a ``plugin_slug`` index entry so newly published plugins never
        shadow legacy plugins in :meth:`get_plugin_by_slug`.
        """
        base_slug = _make_slug(name)
        candidate = base_slug
        suffix = 0
        while True:
            legacy_owner = self._legacy_slug_owner(candidate)
            if legacy_owner is not None:
                self._store_if_absent("plugin_slug", candidate, {"plugin_id": legacy_owner})
            claimed = self._store_if_absent(
                "plugin_slug",
                candidate,
                {"plugin_id": plugin_id},
            )
            if claimed.get("plugin_id") == plugin_id:
                return candidate
            suffix += 1
            candidate = f"{base_slug}-{suffix}"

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
        """Publish a plugin, record its initial version, and increment ``plugin_count``."""
        d = self._load("developer", developer_id)
        if not d:
            return None
        pid = uuid.uuid4().hex[:16]
        slug = self._reserve_unique_slug(name, pid)
        now = datetime.now(UTC).isoformat()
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
            "tags": list(tags) if tags else [],
            "installs": 0,
            "rating": 0.0,
            "rating_count": 0,
            "status": "published",
            "created_at": now,
        }
        self._store("plugin", pid, data)
        initial_vid = uuid.uuid4().hex[:16]
        self._store(
            "plugin_version",
            initial_vid,
            {
                "version_id": initial_vid,
                "plugin_id": pid,
                "version": version,
                "changelog": "",
                "created_at": now,
            },
        )
        self._mutate(
            "developer",
            developer_id,
            lambda cur: {**cur, "plugin_count": cur.get("plugin_count", 0) + 1},
        )
        return data

    def add_version(
        self, plugin_id: str, version: str, changelog: str = ""
    ) -> dict[str, Any] | None:
        """Append a version release to an existing plugin and update its current version."""
        if self._load("plugin", plugin_id) is None:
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
        self._mutate("plugin", plugin_id, lambda cur: {**cur, "version": version})
        return data

    def list_versions(self, plugin_id: str) -> list[dict[str, Any]] | None:
        """Return all recorded versions of ``plugin_id`` in chronological order, or ``None``."""
        if self._load("plugin", plugin_id) is None:
            return None
        versions = [
            v
            for v in self._list_entities("plugin_version", limit=None)
            if v.get("plugin_id") == plugin_id
        ]
        versions.sort(key=lambda v: (str(v.get("created_at", "")), str(v.get("version_id", ""))))
        return versions

    def get_plugin(self, plugin_id: str) -> dict[str, Any] | None:
        """Return a plugin record by ID, or ``None`` if absent."""
        return self._load("plugin", plugin_id)

    def get_plugin_by_slug(self, slug: str) -> dict[str, Any] | None:
        """Return a plugin record by URL slug, or ``None`` if absent."""
        idx = self._load("plugin_slug", slug)
        if idx is not None:
            return self._load("plugin", str(idx.get("plugin_id", "")))
        all_p = self._list_entities("plugin", limit=None)
        return next((p for p in all_p if p.get("slug") == slug), None)

    def search_plugins(
        self,
        query: str = "",
        category: str | None = None,
        pricing: str | None = None,
        sort: str = "installs",
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Search plugins by text, category, and pricing with configurable sort order."""
        plugins = self._list_entities("plugin", limit=None)
        if query:
            q = query.lower()
            plugins = [
                p
                for p in plugins
                if q in str(p.get("name", "")).lower()
                or q in str(p.get("description", "")).lower()
                or q in str(p.get("slug", "")).lower()
                or any(q in str(tag).lower() for tag in p.get("tags", []))
            ]
        if category:
            plugins = [p for p in plugins if p.get("category") == category]
        if pricing:
            plugins = [p for p in plugins if p.get("pricing") == pricing]
        if sort == "rating":
            plugins.sort(
                key=lambda p: (float(p.get("rating", 0.0)), int(p.get("rating_count", 0))),
                reverse=True,
            )
        elif sort == "newest":
            plugins.sort(key=lambda p: str(p.get("created_at", "")), reverse=True)
        else:
            plugins.sort(key=lambda p: int(p.get("installs", 0)), reverse=True)
        return plugins[:limit]

    def featured_plugins(self) -> list[dict[str, Any]]:
        """Return up to ten catalogue plugins for the featured shelf."""
        return self._list_entities("plugin", limit=10)

    def trending_plugins(self) -> list[dict[str, Any]]:
        """Return up to ten plugins ranked by descending install count."""
        plugins = self._list_entities("plugin", limit=None)
        plugins.sort(key=lambda p: int(p.get("installs", 0)), reverse=True)
        return plugins[:10]

    def install_plugin(self, plugin_id: str, user_id: str) -> dict[str, Any] | None:
        """Record one active install per ``(plugin_id, user_id)`` and increment ``installs``.

        Returns ``None`` when the plugin does not exist or ``user_id`` already has
        an active install of it. The check-and-insert runs under the per-pair stripe
        lock on ``{plugin_id}:{user_id}``, preventing concurrent duplicate installs
        from inflating the counter while also detecting legacy rows keyed by a random
        ``install_id``.
        """
        if self._load("plugin", plugin_id) is None:
            return None
        claim_key = f"{plugin_id}:{user_id}"
        iid = uuid.uuid4().hex[:16]
        data = {
            "install_id": iid,
            "plugin_id": plugin_id,
            "user_id": user_id,
            "installed_at": datetime.now(UTC).isoformat(),
        }
        with self._key_lock("install", claim_key):
            if self._authoritative_load("install", claim_key) is not None:
                return None
            existing_user_installs = self._list_entities("install", user_id=user_id, limit=None)
            if any(i.get("plugin_id") == plugin_id for i in existing_user_installs):
                return None
            self._store("install", claim_key, data, user_id=user_id)
        self._mutate(
            "plugin",
            plugin_id,
            lambda cur: {**cur, "installs": int(cur.get("installs", 0)) + 1},
        )
        return data

    def uninstall_plugin(self, plugin_id: str, user_id: str) -> bool:
        """Remove ``user_id``'s install of ``plugin_id`` and decrement ``installs``."""
        claim_key = f"{plugin_id}:{user_id}"
        with self._key_lock("install", claim_key):
            deleted = self._delete("install", claim_key)
            if not deleted:
                installs = self._list_entities("install", user_id=user_id, limit=None)
                for inst in installs:
                    if inst.get("plugin_id") == plugin_id:
                        deleted = self._delete("install", str(inst["install_id"]))
                        break
        if not deleted:
            return False
        self._mutate(
            "plugin",
            plugin_id,
            lambda cur: {**cur, "installs": max(0, int(cur.get("installs", 0)) - 1)},
        )
        return True

    def list_user_installs(self, user_id: str) -> list[dict[str, Any]]:
        """Return all active plugin installs owned by ``user_id``."""
        return self._list_entities("install", user_id=user_id, limit=None)

    # --- Reviews ---

    def add_review(
        self,
        plugin_id: str,
        user_id: str,
        rating: int,
        title: str = "",
        body: str = "",
    ) -> dict[str, Any] | None:
        """Upsert one 1–5 star review per ``(plugin_id, user_id)`` and recompute aggregates.

        Repeated submissions by the same user replace their existing review rather
        than adding extra rows, preventing rating-count stuffing while preserving
        the review's opaque ``review_id`` and ``helpful_votes``.

        The ``review_author`` claim, keyed by the pair, is the single authority
        for which ``review_id`` the pair owns: the first writer's get-or-create
        wins and every concurrent submission adopts its id. The review is then
        written by one ``_mutate`` on that id. Each step takes one stripe lock
        and releases it before the next, so no stripe is ever nested. Legacy
        duplicate reviews of the pair other than the claimed one are deleted.
        """
        if isinstance(rating, bool) or not isinstance(rating, int) or not 1 <= rating <= 5:
            raise ValueError("rating must be an integer between 1 and 5")
        if self._load("plugin", plugin_id) is None:
            return None
        pair_key = f"{plugin_id}:{user_id}"
        now = datetime.now(UTC).isoformat()
        existing = [
            r
            for r in self._list_entities("review", user_id=user_id, limit=None)
            if r.get("plugin_id") == plugin_id
        ]
        candidate_rid = str(existing[0]["review_id"]) if existing else uuid.uuid4().hex[:16]
        claim = self._store_if_absent(
            "review_author",
            pair_key,
            {"review_id": candidate_rid},
            user_id=user_id,
        )
        rid = str(claim["review_id"])
        for dup in existing:
            if str(dup["review_id"]) != rid:
                self._delete("review", str(dup["review_id"]))
        created = False

        def _new_review() -> dict[str, Any]:
            nonlocal created
            created = True
            return {
                "review_id": rid,
                "plugin_id": plugin_id,
                "user_id": user_id,
                "rating": rating,
                "title": title,
                "body": body,
                "helpful_votes": 0,
                "created_at": now,
            }

        def _apply(cur: dict[str, Any]) -> dict[str, Any]:
            if created:
                return cur
            return {**cur, "rating": rating, "title": title, "body": body, "updated_at": now}

        data = self._mutate("review", rid, _apply, user_id=user_id, create_default=_new_review)
        assert data is not None  # create_default and _apply always yield a review

        def _recalc(cur: dict[str, Any]) -> dict[str, Any]:
            reviews = [
                r
                for r in self._list_entities("review", limit=None)
                if r.get("plugin_id") == plugin_id
            ]
            count = len(reviews)
            avg = round(sum(int(r.get("rating", 0)) for r in reviews) / count, 2)
            return {**cur, "rating": avg, "rating_count": count}

        self._mutate("plugin", plugin_id, _recalc)
        return data

    def list_reviews(self, plugin_id: str, limit: int = 20) -> list[dict[str, Any]]:
        """Return up to ``limit`` newest reviews for ``plugin_id``."""
        all_r = self._list_entities("review", limit=None)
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
        """Create a curated collection of plugin IDs bound to ``curator_id``."""
        cid = uuid.uuid4().hex[:16]
        data = {
            "collection_id": cid,
            "name": name,
            "description": description,
            "plugin_ids": list(plugin_ids) if plugin_ids else [],
            "curator_id": curator_id,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("collection", cid, data)
        return data

    def list_collections(self) -> list[dict[str, Any]]:
        """Return all curated plugin collections."""
        return self._list_entities("collection", limit=None)

    def get_collection(self, collection_id: str) -> dict[str, Any] | None:
        """Return a curated collection by ID, or ``None`` if absent."""
        return self._load("collection", collection_id)
