# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""ORM-backed reporting engine — report CRUD."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMReportingEngine(PersistentEngineMixin):
    _engine_name = "reporting"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_report(
        self, user_id: str, title: str, body: str = "", report_type: str = "summary"
    ) -> dict:
        rid = uuid.uuid4().hex[:16]
        data = {
            "report_id": rid,
            "user_id": user_id,
            "title": title,
            "body": body,
            "report_type": report_type,
            "status": "draft",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("report", rid, data, user_id=user_id)
        return data

    def get_report(self, report_id: str) -> dict | None:
        return self._load("report", report_id)

    def update_report(self, report_id: str, **fields) -> dict | None:
        r = self._load("report", report_id)
        if not r:
            return None
        r.update(fields)
        r["updated_at"] = datetime.now(UTC).isoformat()
        self._store("report", report_id, r)
        return r

    def delete_report(self, report_id: str) -> bool:
        return self._delete("report", report_id)

    def list_reports(self, user_id: str | None = None, limit: int = 50) -> list[dict]:
        return self._list_entities("report", user_id=user_id, limit=limit)
