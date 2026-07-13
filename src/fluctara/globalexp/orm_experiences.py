# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Global Experience Store
"""ORM-backed global experience store — experiences and their translations."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMGlobalExperienceStore(PersistentEngineMixin):
    """Persistent global experience store: experiences and their translations."""

    _engine_name = "globalexp"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_experience(self, name: str, region: str, description: str = "") -> dict[str, Any]:
        eid = uuid.uuid4().hex[:16]
        data = {
            "experience_id": eid,
            "name": name,
            "region": region,
            "description": description,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("experience", eid, data)
        return data

    def get_experience(self, experience_id: str) -> dict[str, Any] | None:
        return self._load("experience", experience_id)

    def list_experiences(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("experience", limit=limit)

    def add_translation(
        self, experience_id: str, locale: str, translated_name: str, translated_desc: str = ""
    ) -> dict[str, Any]:
        tid = uuid.uuid4().hex[:16]
        data = {
            "translation_id": tid,
            "experience_id": experience_id,
            "locale": locale,
            "translated_name": translated_name,
            "translated_desc": translated_desc,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("translation", tid, data)
        return data

    def list_translations(self, limit: int = 100) -> list[dict[str, Any]]:
        return self._list_entities("translation", limit=limit)

    def delete_experience(self, experience_id: str) -> bool:
        return self._delete("experience", experience_id)
