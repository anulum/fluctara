# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed data collection engine — consent records, data points."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMDataCollectionEngine(PersistentEngineMixin):
    _engine_name = "datacollection"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def record_consent(
        self, user_id: str, study_id: str, scope: str = "full", version: str = "1.0"
    ) -> dict:
        cid = uuid.uuid4().hex[:16]
        data = {
            "consent_id": cid,
            "user_id": user_id,
            "study_id": study_id,
            "scope": scope,
            "version": version,
            "granted": True,
            "granted_at": datetime.now(UTC).isoformat(),
        }
        self._store("consent", cid, data, user_id=user_id)
        return data

    def revoke_consent(self, consent_id: str) -> dict | None:
        c = self._load("consent", consent_id)
        if not c:
            return None
        c["granted"] = False
        c["revoked_at"] = datetime.now(UTC).isoformat()
        self._store("consent", consent_id, c)
        return c

    def list_consents(self, user_id: str | None = None, limit: int = 100) -> list[dict]:
        return self._list_entities("consent", user_id=user_id, limit=limit)

    def store_data_point(
        self, user_id: str, metric: str, value: float, tags: dict | None = None
    ) -> dict:
        dpid = uuid.uuid4().hex[:16]
        data = {
            "data_point_id": dpid,
            "user_id": user_id,
            "metric": metric,
            "value": value,
            "tags": tags or {},
            "recorded_at": datetime.now(UTC).isoformat(),
        }
        self._store("data_point", dpid, data, user_id=user_id)
        return data

    def list_data_points(self, user_id: str, limit: int = 100) -> list[dict]:
        return self._list_entities("data_point", user_id=user_id, limit=limit)

    def delete_data_point(self, data_point_id: str) -> bool:
        return self._delete("data_point", data_point_id)
