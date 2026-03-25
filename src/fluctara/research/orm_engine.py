# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed research engine — studies, participants, protocols."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMResearchEngine(PersistentEngineMixin):
    _engine_name = "research"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_study(self, title: str, description: str = "", owner_id: str = "") -> dict:
        sid = uuid.uuid4().hex[:16]
        data = {
            "study_id": sid,
            "title": title,
            "description": description,
            "owner_id": owner_id,
            "status": "draft",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("study", sid, data, user_id=owner_id or None)
        return data

    def get_study(self, study_id: str) -> dict | None:
        return self._load("study", study_id)

    def list_studies(self, limit: int = 50) -> list[dict]:
        return self._list_entities("study", limit=limit)

    def add_participant(self, study_id: str, user_id: str, role: str = "subject") -> dict:
        pid = uuid.uuid4().hex[:16]
        data = {
            "participant_id": pid,
            "study_id": study_id,
            "user_id": user_id,
            "role": role,
            "enrolled_at": datetime.now(UTC).isoformat(),
        }
        self._store("participant", pid, data, user_id=user_id)
        return data

    def list_participants(self, user_id: str | None = None, limit: int = 100) -> list[dict]:
        return self._list_entities("participant", user_id=user_id, limit=limit)

    def create_protocol(self, study_id: str, name: str, parameters: dict | None = None) -> dict:
        pid = uuid.uuid4().hex[:16]
        data = {
            "protocol_id": pid,
            "study_id": study_id,
            "name": name,
            "parameters": parameters or {},
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("protocol", pid, data)
        return data

    def get_protocol(self, protocol_id: str) -> dict | None:
        return self._load("protocol", protocol_id)
