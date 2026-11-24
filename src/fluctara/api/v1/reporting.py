# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reporting
"""REST endpoints for reporting and compliance — ORM-backed.

**No report content is produced here.** A request records what was asked for; no
document is compiled and no compliance rule is evaluated, so every record carries
``content_status`` ``not_generated`` with the reason, and the route charges no export
unit. Scheduling records a wish, not a job: nothing runs a schedule on its own.

**Authorisation (lead first):** every report, schedule and submission is owned
by the account that created it (the authenticated caller), and every route below
binds ``Depends(get_current_user_id)`` and passes that caller as the owner to
:class:`~fluctara.reporting.orm_reports.ORMReportStore`. A read/mutate/delete
by id resolves through the owner column, so one account cannot read, list,
toggle, submit or delete another's records — a foreign or unknown id folds into
the same 404 a missing one gives (no existence oracle). The list, submissions
and dashboard aggregates are scoped to the caller; a ``tenant_id`` is only a
free-text label filter *within* the caller's own records, never an owner key
(previously the client-supplied ``tenant_id`` was trusted as the owner, letting
any caller read and destroy another tenant's reports and schedules). A
submission may only be created against a report the caller owns. The stateless
``/types`` route carries no per-user state and is guarded by bearer
authentication alone.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.reporting.orm_reports import ORMReportStore

router = APIRouter(prefix="/api/v1/reporting", tags=["reporting"])


def _engine(db: Session = Depends(get_db)) -> ORMReportStore:
    return ORMReportStore(db=db)


class ReportRequest(BaseModel):
    """Payload for recording a new report request."""

    report_type: str
    title: str = ""
    tenant_id: str = ""
    metadata: dict[str, Any] | None = None


class ScheduleRequest(BaseModel):
    """Payload for creating a recurring report schedule."""

    report_type: str
    frequency: str
    tenant_id: str


class SubmissionRequest(BaseModel):
    """Payload for creating a regulatory submission linked to an owned report."""

    report_id: str
    authority: str
    notes: str = ""


@router.get("/types")
def list_types(eng: ORMReportStore = Depends(_engine)) -> Any:
    """List the available report types."""
    return {"types": eng.available_types()}


@router.post("/reports")
def request_report(
    req: ReportRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMReportStore = Depends(_engine),
) -> Any:
    """Record a report request owned by the caller.

    Nothing here compiles a document or evaluates a compliance rule, so the record
    carries ``content_status`` ``not_generated`` with the reason, and no export unit is
    charged: an export unit pays for a deliverable, and there is none.
    """
    return eng.request_report(
        req.report_type, req.title, req.tenant_id, req.metadata, owner=user_id
    )


@router.get("/reports")
def list_reports(
    tenant_id: str | None = None,
    limit: int = Query(20, ge=1, le=500),
    user_id: str = Depends(get_current_user_id),
    eng: ORMReportStore = Depends(_engine),
) -> Any:
    """List up to ``limit`` reports owned by the caller, optionally filtered by ``tenant_id``."""
    return {"reports": eng.list_reports(user_id, limit, tenant_id)}


@router.get("/reports/{report_id}")
def get_report(
    report_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMReportStore = Depends(_engine),
) -> Any:
    """Return one report owned by the caller, or HTTP 404."""
    r = eng.get_report(report_id, user_id)
    if not r:
        raise HTTPException(404, "Report not found")
    return r


@router.post("/schedules")
def create_schedule(
    req: ScheduleRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMReportStore = Depends(_engine),
) -> Any:
    """Create a report schedule owned by the caller."""
    return eng.create_schedule(req.report_type, req.frequency, req.tenant_id, user_id)


@router.get("/schedules")
def list_schedules(
    tenant_id: str | None = None,
    user_id: str = Depends(get_current_user_id),
    eng: ORMReportStore = Depends(_engine),
) -> Any:
    """List schedules owned by the caller, optionally filtered by ``tenant_id``."""
    return {"schedules": eng.list_schedules(user_id, tenant_id)}


@router.get("/schedules/{schedule_id}")
def get_schedule(
    schedule_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMReportStore = Depends(_engine),
) -> Any:
    """Return one schedule owned by the caller, or HTTP 404."""
    s = eng.get_schedule(schedule_id, user_id)
    if not s:
        raise HTTPException(404, "Schedule not found")
    return s


@router.patch("/schedules/{schedule_id}/toggle")
def toggle_schedule(
    schedule_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMReportStore = Depends(_engine),
) -> Any:
    """Toggle active state on one schedule owned by the caller, or return HTTP 404."""
    s = eng.toggle_schedule(schedule_id, user_id)
    if not s:
        raise HTTPException(404, "Schedule not found")
    return s


@router.delete("/schedules/{schedule_id}")
def delete_schedule(
    schedule_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMReportStore = Depends(_engine),
) -> Any:
    """Delete one schedule owned by the caller, or return HTTP 404."""
    if not eng.delete_schedule(schedule_id, user_id):
        raise HTTPException(404, "Schedule not found")
    return {"deleted": True}


@router.post("/submissions")
def create_submission(
    req: SubmissionRequest,
    user_id: str = Depends(get_current_user_id),
    eng: ORMReportStore = Depends(_engine),
) -> Any:
    """Create a submission linked to an owned report, or return HTTP 404."""
    s = eng.create_submission(req.report_id, req.authority, req.notes, owner=user_id)
    if not s:
        raise HTTPException(404, "Report not found")
    return s


@router.post("/submissions/{submission_id}/submit")
def submit(
    submission_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMReportStore = Depends(_engine),
) -> Any:
    """Mark one owned submission as submitted, or return HTTP 404."""
    s = eng.submit(submission_id, user_id)
    if not s:
        raise HTTPException(404, "Submission not found")
    return s


@router.patch("/submissions/{submission_id}/status")
def update_submission_status(
    submission_id: str,
    status: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMReportStore = Depends(_engine),
) -> Any:
    """Update the status of one owned submission, or return HTTP 404."""
    s = eng.update_submission_status(submission_id, status, user_id)
    if not s:
        raise HTTPException(404, "Submission not found")
    return s


@router.get("/submissions")
def list_submissions(
    report_id: str | None = None,
    user_id: str = Depends(get_current_user_id),
    eng: ORMReportStore = Depends(_engine),
) -> Any:
    """List submissions owned by the caller, optionally filtered by ``report_id``."""
    return {"submissions": eng.list_submissions(user_id, report_id)}


@router.get("/submissions/{submission_id}")
def get_submission(
    submission_id: str,
    user_id: str = Depends(get_current_user_id),
    eng: ORMReportStore = Depends(_engine),
) -> Any:
    """Return one owned submission by ID, or HTTP 404."""
    s = eng.get_submission(submission_id, user_id)
    if not s:
        raise HTTPException(404, "Submission not found")
    return s


@router.get("/dashboard")
def dashboard(
    tenant_id: str = "",
    user_id: str = Depends(get_current_user_id),
    eng: ORMReportStore = Depends(_engine),
) -> Any:
    """Return caller-scoped report counts, optionally filtered by ``tenant_id``."""
    return eng.dashboard_metrics(user_id, tenant_id)
