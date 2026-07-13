# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Voice AI Store
"""ORM-backed voice AI store — persists soundscapes and analyses."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMVoiceAIStore(PersistentEngineMixin):
    _engine_name = "voiceai"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_soundscape(
        self, name: str, description: str = "", layers: list[str] | None = None
    ) -> dict[str, Any]:
        sid = uuid.uuid4().hex[:16]
        data = {
            "soundscape_id": sid,
            "name": name,
            "description": description,
            "layers": layers or [],
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("soundscape", sid, data)
        return data

    def get_soundscape(self, soundscape_id: str) -> dict[str, Any] | None:
        return self._load("soundscape", soundscape_id)

    def list_soundscapes(self, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("soundscape", limit=limit)

    def delete_soundscape(self, soundscape_id: str) -> bool:
        return self._delete("soundscape", soundscape_id)

    def create_analysis(
        self, user_id: str, source_id: str, results: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        aid = uuid.uuid4().hex[:16]
        data = {
            "analysis_id": aid,
            "user_id": user_id,
            "source_id": source_id,
            "results": results or {},
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("analysis", aid, data, user_id=user_id)
        return data

    def get_analysis(self, analysis_id: str) -> dict[str, Any] | None:
        return self._load("analysis", analysis_id)
