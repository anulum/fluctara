# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Wellness Store
"""ORM-backed wellness store — persists data records and recommendations."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMWellnessStore(PersistentEngineMixin):
    _engine_name = "wellnessai"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_record(
        self, user_id: str, category: str, value: float, notes: str = ""
    ) -> dict[str, Any]:
        rid = uuid.uuid4().hex[:16]
        data = {
            "record_id": rid,
            "user_id": user_id,
            "category": category,
            "value": value,
            "notes": notes,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("record", rid, data, user_id=user_id)
        return data

    def get_record(self, record_id: str) -> dict[str, Any] | None:
        return self._load("record", record_id)

    def list_records(self, user_id: str, limit: int = 100) -> list[dict[str, Any]]:
        return self._list_entities("record", user_id=user_id, limit=limit)

    def create_recommendation(
        self, user_id: str, title: str, body: str = "", priority: int = 0
    ) -> dict[str, Any]:
        rid = uuid.uuid4().hex[:16]
        data = {
            "recommendation_id": rid,
            "user_id": user_id,
            "title": title,
            "body": body,
            "priority": priority,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("recommendation", rid, data, user_id=user_id)
        return data

    def list_recommendations(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("recommendation", user_id=user_id, limit=limit)

    def delete_recommendation(self, recommendation_id: str) -> bool:
        return self._delete("recommendation", recommendation_id)
