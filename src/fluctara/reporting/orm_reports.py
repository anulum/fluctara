# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — ORM Report Store
"""ORM-backed report store — owner-scoped report/schedule/submission CRUD.

**Ownership model (lead first):** every report, schedule and submission row is
owned by the account that created it, recorded on the ``GenericStore.user_id``
column (never on the JSON payload, so the returned wire dicts are unchanged).
Each read/mutate/delete-by-id method takes the requesting ``owner`` and resolves
through :meth:`~fluctara.db.persistent.PersistentEngineMixin._load_owned` /
``_delete_owned``, so another account's row is indistinguishable from a missing
one (``None`` / ``False`` → 404 at the REST boundary — no existence oracle). The
list and dashboard aggregates are scoped to the caller's own rows; a
``tenant_id`` is a free-text label filter *within* the caller's own records, not
an owner key. A submission may only be created against a report the caller owns.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin

NO_CONTENT_REASON = (
    "No compliance rule is evaluated and no document is compiled here; the record is the "
    "request. Personal-data exports live under /api/v1/privacy."
)
"""Why a report record carries no content."""


class ORMReportStore(PersistentEngineMixin):
    """Persistent report store: reports, schedules, submissions (owner-scoped)."""

    _engine_name = "reporting"

    def __init__(self, db: Session | None = None):
        self._init_persistent(db)

    # ------------------------------------------------------------------ reports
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

    def get_report(self, report_id: str, owner: str) -> dict[str, Any] | None:
        return self._load_owned("report", report_id, owner)

    def update_report(self, report_id: str, owner: str, **fields: Any) -> dict[str, Any] | None:
        r = self._load_owned("report", report_id, owner)
        if not r:
            return None
        r.update(fields)
        r["updated_at"] = datetime.now(UTC).isoformat()
        self._store("report", report_id, r)
        return r

    def delete_report(self, report_id: str, owner: str) -> bool:
        return self._delete_owned("report", report_id, owner)

    def list_reports(
        self, owner: str, limit: int = 50, tenant_id: str | None = None
    ) -> list[dict[str, Any]]:
        reports = self._list_entities("report", user_id=owner, limit=limit)
        if tenant_id:
            reports = [r for r in reports if r.get("tenant_id") == tenant_id]
        return reports

    def available_types(self) -> list[str]:
        return ["summary", "compliance", "clinical", "operational"]

    def request_report(
        self,
        report_type: str,
        title: str = "",
        tenant_id: str = "",
        metadata: dict[str, Any] | None = None,
        *,
        owner: str,
    ) -> dict[str, Any]:
        """Record one report request owned by ``owner``.

        The record is the request, not a report: nothing compiles a document or evaluates
        a compliance rule, so ``status`` is ``requested`` and ``content_status`` is
        ``not_generated`` with :data:`NO_CONTENT_REASON`.
        """
        rid = uuid.uuid4().hex[:16]
        data = {
            "report_id": rid,
            "report_type": report_type,
            "title": title or f"{report_type} report",
            "tenant_id": tenant_id,
            "metadata": metadata or {},
            "status": "requested",
            "content_status": "not_generated",
            "content_reason": NO_CONTENT_REASON,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("report", rid, data, user_id=owner)
        return data

    # ---------------------------------------------------------------- schedules
    def create_schedule(
        self, report_type: str, frequency: str, tenant_id: str, owner: str
    ) -> dict[str, Any]:
        sid = uuid.uuid4().hex[:16]
        data = {
            "schedule_id": sid,
            "report_type": report_type,
            "frequency": frequency,
            "tenant_id": tenant_id,
            "active": True,
            "created_at": datetime.now(UTC).isoformat(),
        }
        self._store("schedule", sid, data, user_id=owner)
        return data

    def list_schedules(self, owner: str, tenant_id: str | None = None) -> list[dict[str, Any]]:
        schedules = self._list_entities("schedule", user_id=owner, limit=100)
        if tenant_id:
            schedules = [s for s in schedules if s.get("tenant_id") == tenant_id]
        return schedules

    def get_schedule(self, schedule_id: str, owner: str) -> dict[str, Any] | None:
        return self._load_owned("schedule", schedule_id, owner)

    def toggle_schedule(self, schedule_id: str, owner: str) -> dict[str, Any] | None:
        s = self._load_owned("schedule", schedule_id, owner)
        if not s:
            return None
        s["active"] = not s.get("active", True)
        self._store("schedule", schedule_id, s)
        return s

    def delete_schedule(self, schedule_id: str, owner: str) -> bool:
        return self._delete_owned("schedule", schedule_id, owner)

    # -------------------------------------------------------------- submissions
    def create_submission(
        self, report_id: str, authority: str, notes: str = "", *, owner: str
    ) -> dict[str, Any] | None:
        if self._load_owned("report", report_id, owner) is None:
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
        self._store("submission", sid, data, user_id=owner)
        return data

    def submit(self, submission_id: str, owner: str) -> dict[str, Any] | None:
        s = self._load_owned("submission", submission_id, owner)
        if not s:
            return None
        s["status"] = "submitted"
        s["submitted_at"] = datetime.now(UTC).isoformat()
        self._store("submission", submission_id, s)
        return s

    def update_submission_status(
        self, submission_id: str, status: str, owner: str
    ) -> dict[str, Any] | None:
        s = self._load_owned("submission", submission_id, owner)
        if not s:
            return None
        s["status"] = status
        self._store("submission", submission_id, s)
        return s

    def list_submissions(self, owner: str, report_id: str | None = None) -> list[dict[str, Any]]:
        subs = self._list_entities("submission", user_id=owner, limit=200)
        if report_id:
            subs = [s for s in subs if s.get("report_id") == report_id]
        return subs

    def get_submission(self, submission_id: str, owner: str) -> dict[str, Any] | None:
        return self._load_owned("submission", submission_id, owner)

    # ---------------------------------------------------------------- dashboard
    def dashboard_metrics(self, owner: str, tenant_id: str = "") -> dict[str, Any]:
        reports = self.list_reports(owner, limit=10000, tenant_id=tenant_id or None)
        return {"total_reports": len(reports), "tenant_id": tenant_id}
