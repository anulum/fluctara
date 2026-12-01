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
    _seal_at_rest = True

    def __init__(self, db: Session | None = None) -> None:
        """Initialise the reporting store with an optional SQLAlchemy session."""
        self._init_persistent(db)

    # ------------------------------------------------------------------ reports
    def create_report(
        self, user_id: str, title: str, body: str = "", report_type: str = "summary"
    ) -> dict[str, Any]:
        """Create and persist a draft report owned by ``user_id``."""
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
        """Return ``owner``'s report by ID, or ``None`` if missing or foreign."""
        return self._load_owned("report", report_id, owner)

    def update_report(self, report_id: str, owner: str, **fields: Any) -> dict[str, Any] | None:
        """Atomically update mutable fields on ``owner``'s report.

        Immutable identity and creation fields (``user_id`` and ``created_at``)
        are ignored so callers cannot reassign recorded ownership or creation time.
        """
        if self._load_owned("report", report_id, owner) is None:
            return None
        safe_fields = {k: v for k, v in fields.items() if k not in {"user_id", "created_at"}}

        def _update(report: dict[str, Any]) -> dict[str, Any]:
            report.update(safe_fields)
            report["updated_at"] = datetime.now(UTC).isoformat()
            return report

        return self._mutate("report", report_id, _update)

    def delete_report(self, report_id: str, owner: str) -> bool:
        """Delete ``owner``'s report by ID, returning ``False`` if missing or foreign."""
        return self._delete_owned("report", report_id, owner)

    def list_reports(
        self, owner: str, limit: int | None = 50, tenant_id: str | None = None
    ) -> list[dict[str, Any]]:
        """List up to ``limit`` reports owned by ``owner``.

        When ``tenant_id`` is given, every report owned by ``owner`` is scanned
        before applying ``limit`` so newer records for other tenant labels
        cannot hide matching older reports.
        """
        if tenant_id:
            reports = [
                r
                for r in self._list_entities("report", user_id=owner, limit=None)
                if r.get("tenant_id") == tenant_id
            ]
            return reports[:limit]
        return self._list_entities("report", user_id=owner, limit=limit)

    def available_types(self) -> list[str]:
        """Return the catalogue of supported report types."""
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
            "metadata": dict(metadata) if metadata else {},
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
        """Create and persist an active report schedule owned by ``owner``."""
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
        """List every schedule owned by ``owner``, optionally filtered by ``tenant_id``."""
        schedules = self._list_entities("schedule", user_id=owner, limit=None)
        if tenant_id:
            schedules = [s for s in schedules if s.get("tenant_id") == tenant_id]
        return schedules

    def get_schedule(self, schedule_id: str, owner: str) -> dict[str, Any] | None:
        """Return ``owner``'s schedule by ID, or ``None`` if missing or foreign."""
        return self._load_owned("schedule", schedule_id, owner)

    def toggle_schedule(self, schedule_id: str, owner: str) -> dict[str, Any] | None:
        """Atomically flip the ``active`` flag on ``owner``'s schedule."""
        if self._load_owned("schedule", schedule_id, owner) is None:
            return None

        def _toggle(schedule: dict[str, Any]) -> dict[str, Any]:
            schedule["active"] = not schedule.get("active", True)
            return schedule

        return self._mutate("schedule", schedule_id, _toggle)

    def delete_schedule(self, schedule_id: str, owner: str) -> bool:
        """Delete ``owner``'s schedule by ID, returning ``False`` if missing or foreign."""
        return self._delete_owned("schedule", schedule_id, owner)

    # -------------------------------------------------------------- submissions
    def create_submission(
        self, report_id: str, authority: str, notes: str = "", *, owner: str
    ) -> dict[str, Any] | None:
        """Create a draft submission attached to a report owned by ``owner``."""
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
        """Atomically mark ``owner``'s submission as submitted."""
        if self._load_owned("submission", submission_id, owner) is None:
            return None

        def _mark_submitted(submission: dict[str, Any]) -> dict[str, Any]:
            submission["status"] = "submitted"
            submission["submitted_at"] = datetime.now(UTC).isoformat()
            return submission

        return self._mutate("submission", submission_id, _mark_submitted)

    def update_submission_status(
        self, submission_id: str, status: str, owner: str
    ) -> dict[str, Any] | None:
        """Atomically update the status of ``owner``'s submission."""
        if self._load_owned("submission", submission_id, owner) is None:
            return None

        def _set_status(submission: dict[str, Any]) -> dict[str, Any]:
            submission["status"] = status
            return submission

        return self._mutate("submission", submission_id, _set_status)

    def list_submissions(self, owner: str, report_id: str | None = None) -> list[dict[str, Any]]:
        """List every submission owned by ``owner``, optionally filtered by ``report_id``."""
        subs = self._list_entities("submission", user_id=owner, limit=None)
        if report_id:
            subs = [s for s in subs if s.get("report_id") == report_id]
        return subs

    def get_submission(self, submission_id: str, owner: str) -> dict[str, Any] | None:
        """Return ``owner``'s submission by ID, or ``None`` if missing or foreign."""
        return self._load_owned("submission", submission_id, owner)

    # ---------------------------------------------------------------- dashboard
    def dashboard_metrics(self, owner: str, tenant_id: str = "") -> dict[str, Any]:
        """Count every report owned by ``owner``, optionally filtered by ``tenant_id``."""
        reports = self.list_reports(owner, limit=None, tenant_id=tenant_id or None)
        return {"total_reports": len(reports), "tenant_id": tenant_id}
