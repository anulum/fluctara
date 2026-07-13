# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Voice Recording Store
"""ORM-backed voice recording store — persists recordings and analyses."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMVoiceRecordingStore(PersistentEngineMixin):
    _engine_name = "voice"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_recording(
        self, user_id: str, duration_sec: float, format: str = "wav"
    ) -> dict[str, Any]:
        rid = uuid.uuid4().hex[:16]
        data = {
            "recording_id": rid,
            "user_id": user_id,
            "duration_sec": duration_sec,
            "format": format,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("recording", rid, data, user_id=user_id)
        return data

    def get_recording(self, recording_id: str) -> dict[str, Any] | None:
        return self._load("recording", recording_id)

    def list_recordings(self, user_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("recording", user_id=user_id, limit=limit)

    def delete_recording(self, recording_id: str) -> bool:
        return self._delete("recording", recording_id)

    def create_analysis(
        self, recording_id: str, metrics: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        aid = uuid.uuid4().hex[:16]
        data = {
            "analysis_id": aid,
            "recording_id": recording_id,
            "metrics": metrics or {},
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("analysis", aid, data)
        return data

    def get_analysis(self, analysis_id: str) -> dict[str, Any] | None:
        return self._load("analysis", analysis_id)
