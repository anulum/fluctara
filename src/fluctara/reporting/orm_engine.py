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
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ORMReportingEngine(PersistentEngineMixin):
    _engine_name = "reporting"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    def create_report(
        self, user_id: str, title: str, body: str = "", report_type: str = "summary"
    ) -> dict[str, Any]:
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

    def get_report(self, report_id: str) -> dict[str, Any] | None:
        return self._load("report", report_id)

    def update_report(self, report_id: str, **fields: Any) -> dict[str, Any] | None:
        r = self._load("report", report_id)
        if not r:
            return None
        r.update(fields)
        r["updated_at"] = datetime.now(UTC).isoformat()
        self._store("report", report_id, r)
        return r

    def delete_report(self, report_id: str) -> bool:
        return self._delete("report", report_id)

    def list_reports(self, user_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        return self._list_entities("report", user_id=user_id, limit=limit)

    def available_types(self) -> list[str]:
        return ["summary", "compliance", "clinical", "operational"]

    def generate_report(
        self,
        report_type: str,
        title: str = "",
        tenant_id: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        rid = uuid.uuid4().hex[:16]
        data = {
            "report_id": rid,
            "report_type": report_type,
            "title": title or f"{report_type} report",
            "tenant_id": tenant_id,
            "metadata": metadata or {},
            "status": "generated",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("report", rid, data, user_id=tenant_id or None)
        return data

    def create_schedule(self, report_type: str, frequency: str, tenant_id: str) -> dict[str, Any]:
        sid = uuid.uuid4().hex[:16]
        data = {
            "schedule_id": sid,
            "report_type": report_type,
            "frequency": frequency,
            "tenant_id": tenant_id,
            "active": True,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("schedule", sid, data)
        return data

    def list_schedules(self, tenant_id: str | None = None) -> list[dict[str, Any]]:
        schedules = self._list_entities("schedule", limit=100)
        if tenant_id:
            schedules = [s for s in schedules if s.get("tenant_id") == tenant_id]
        return schedules

    def get_schedule(self, schedule_id: str) -> dict[str, Any] | None:
        return self._load("schedule", schedule_id)

    def toggle_schedule(self, schedule_id: str) -> dict[str, Any] | None:
        s = self._load("schedule", schedule_id)
        if not s:
            return None
        s["active"] = not s.get("active", True)
        self._store("schedule", schedule_id, s)
        return s

    def delete_schedule(self, schedule_id: str) -> bool:
        return self._delete("schedule", schedule_id)

    def create_submission(
        self, report_id: str, authority: str, notes: str = ""
    ) -> dict[str, Any] | None:
        r = self._load("report", report_id)
        if not r:
            return None
        sid = uuid.uuid4().hex[:16]
        data = {
            "submission_id": sid,
            "report_id": report_id,
            "authority": authority,
            "notes": notes,
            "status": "draft",
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("submission", sid, data)
        return data

    def submit(self, submission_id: str) -> dict[str, Any] | None:
        s = self._load("submission", submission_id)
        if not s:
            return None
        s["status"] = "submitted"
        s["submitted_at"] = datetime.now(UTC).isoformat()
        self._store("submission", submission_id, s)
        return s

    def update_submission_status(self, submission_id: str, status: str) -> dict[str, Any] | None:
        s = self._load("submission", submission_id)
        if not s:
            return None
        s["status"] = status
        self._store("submission", submission_id, s)
        return s

    def list_submissions(self, report_id: str | None = None) -> list[dict[str, Any]]:
        subs = self._list_entities("submission", limit=200)
        if report_id:
            subs = [s for s in subs if s.get("report_id") == report_id]
        return subs

    def get_submission(self, submission_id: str) -> dict[str, Any] | None:
        return self._load("submission", submission_id)

    def dashboard_metrics(self, tenant_id: str = "") -> dict[str, Any]:
        reports = self.list_reports()
        if tenant_id:
            reports = [r for r in reports if r.get("tenant_id") == tenant_id]
        return {"total_reports": len(reports), "tenant_id": tenant_id}
