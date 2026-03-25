# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed marketplace engine — plugins, installs, reviews, collections."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMMarketplaceEngine(PersistentEngineMixin):
    """Marketplace engine with persistent storage.

    Stores plugins, installations, reviews, and curated collections.
    """

    _engine_name = "marketplace"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def register_plugin(
        self,
        developer_id: str,
        name: str,
        slug: str,
        category: str = "general",
        description: str = "",
    ) -> dict:
        pid = uuid.uuid4().hex[:16]
        data = {
            "plugin_id": pid,
            "developer_id": developer_id,
            "name": name,
            "slug": slug,
            "category": category,
            "description": description,
            "status": "draft",
            "install_count": 0,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("plugin", pid, data, user_id=developer_id)
        return data

    def list_plugins(self, category: str | None = None, limit: int = 50) -> list[dict]:
        plugins = self._list_entities("plugin", limit=limit)
        if category:
            plugins = [p for p in plugins if p.get("category") == category]
        return plugins

    def install_plugin(self, user_id: str, plugin_id: str) -> dict:
        iid = uuid.uuid4().hex[:16]
        data = {
            "install_id": iid,
            "user_id": user_id,
            "plugin_id": plugin_id,
            "installed_at": datetime.now(UTC).isoformat(),
        }
        self._store("install", iid, data, user_id=user_id)
        return data

    def get_installs(self, user_id: str) -> list[dict]:
        return self._list_entities("install", user_id=user_id)

    def add_review(self, user_id: str, plugin_id: str, rating: int, comment: str = "") -> dict:
        rid = uuid.uuid4().hex[:16]
        data = {
            "review_id": rid,
            "user_id": user_id,
            "plugin_id": plugin_id,
            "rating": rating,
            "comment": comment,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("review", rid, data, user_id=user_id)
        return data

    def get_reviews(self, plugin_id: str) -> list[dict]:
        all_reviews = self._list_entities("review")
        return [r for r in all_reviews if r.get("plugin_id") == plugin_id]
