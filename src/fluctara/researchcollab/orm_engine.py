# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed research collaboration engine — collaborations, shared data."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMResearchCollabEngine(PersistentEngineMixin):
    _engine_name = "researchcollab"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_collaboration(self, title: str, owner_id: str, study_id: str = "") -> dict:
        cid = uuid.uuid4().hex[:16]
        data = {
            "collab_id": cid,
            "title": title,
            "owner_id": owner_id,
            "study_id": study_id,
            "members": [owner_id],
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("collaboration", cid, data, user_id=owner_id)
        return data

    def get_collaboration(self, collab_id: str) -> dict | None:
        return self._load("collaboration", collab_id)

    def add_member(self, collab_id: str, user_id: str) -> dict | None:
        c = self._load("collaboration", collab_id)
        if not c:
            return None
        if user_id not in c["members"]:
            c["members"].append(user_id)
        self._store("collaboration", collab_id, c)
        return c

    def list_collaborations(self, user_id: str | None = None, limit: int = 50) -> list[dict]:
        return self._list_entities("collaboration", user_id=user_id, limit=limit)

    def share_data(self, collab_id: str, user_id: str, label: str, payload: dict) -> dict:
        did = uuid.uuid4().hex[:16]
        data = {
            "share_id": did,
            "collab_id": collab_id,
            "user_id": user_id,
            "label": label,
            "payload": payload,
            "shared_at": datetime.now(UTC).isoformat(),
        }
        self._store("shared_data", did, data, user_id=user_id)
        return data

    def list_shared_data(self, user_id: str | None = None, limit: int = 100) -> list[dict]:
        return self._list_entities("shared_data", user_id=user_id, limit=limit)
