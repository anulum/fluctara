# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reporting
"""REST endpoints for reporting and compliance � ORM-backed."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from fluctara.db.deps import Session, get_db
from fluctara.reporting.orm_engine import ORMReportingEngine

router = APIRouter(prefix="/api/v1/reporting", tags=["reporting"])


def _engine(db: Session = Depends(get_db)) -> ORMReportingEngine:
    return ORMReportingEngine(db=db)


class ReportRequest(BaseModel):
    report_type: str
    title: str = ""
    tenant_id: str = ""
    metadata: dict[str, Any] | None = None


class ScheduleRequest(BaseModel):
    report_type: str
    frequency: str
    tenant_id: str


class SubmissionRequest(BaseModel):
    report_id: str
    authority: str
    notes: str = ""


@router.get("/types")
def list_types(eng: ORMReportingEngine = Depends(_engine)) -> Any:
    return {"types": eng.available_types()}


@router.post("/reports")
def generate_report(req: ReportRequest, eng: ORMReportingEngine = Depends(_engine)) -> Any:
    return eng.generate_report(req.report_type, req.title, req.tenant_id, req.metadata)


@router.get("/reports")
def list_reports(
    tenant_id: str | None = None,
    limit: int = 20,
    eng: ORMReportingEngine = Depends(_engine),
) -> Any:
    return {"reports": eng.list_reports(tenant_id, limit)}


@router.get("/reports/{report_id}")
def get_report(report_id: str, eng: ORMReportingEngine = Depends(_engine)) -> Any:
    r = eng.get_report(report_id)
    if not r:
        raise HTTPException(404, "Report not found")
    return r


@router.post("/schedules")
def create_schedule(req: ScheduleRequest, eng: ORMReportingEngine = Depends(_engine)) -> Any:
    return eng.create_schedule(req.report_type, req.frequency, req.tenant_id)


@router.get("/schedules")
def list_schedules(
    tenant_id: str | None = None,
    eng: ORMReportingEngine = Depends(_engine),
) -> Any:
    return {"schedules": eng.list_schedules(tenant_id)}


@router.get("/schedules/{schedule_id}")
def get_schedule(schedule_id: str, eng: ORMReportingEngine = Depends(_engine)) -> Any:
    s = eng.get_schedule(schedule_id)
    if not s:
        raise HTTPException(404, "Schedule not found")
    return s


@router.patch("/schedules/{schedule_id}/toggle")
def toggle_schedule(schedule_id: str, eng: ORMReportingEngine = Depends(_engine)) -> Any:
    s = eng.toggle_schedule(schedule_id)
    if not s:
        raise HTTPException(404, "Schedule not found")
    return s


@router.delete("/schedules/{schedule_id}")
def delete_schedule(schedule_id: str, eng: ORMReportingEngine = Depends(_engine)) -> Any:
    if not eng.delete_schedule(schedule_id):
        raise HTTPException(404, "Schedule not found")
    return {"deleted": True}


@router.post("/submissions")
def create_submission(req: SubmissionRequest, eng: ORMReportingEngine = Depends(_engine)) -> Any:
    s = eng.create_submission(req.report_id, req.authority, req.notes)
    if not s:
        raise HTTPException(404, "Report not found")
    return s


@router.post("/submissions/{submission_id}/submit")
def submit(submission_id: str, eng: ORMReportingEngine = Depends(_engine)) -> Any:
    s = eng.submit(submission_id)
    if not s:
        raise HTTPException(404, "Submission not found")
    return s


@router.patch("/submissions/{submission_id}/status")
def update_submission_status(
    submission_id: str,
    status: str,
    eng: ORMReportingEngine = Depends(_engine),
) -> Any:
    s = eng.update_submission_status(submission_id, status)
    if not s:
        raise HTTPException(404, "Submission not found")
    return s


@router.get("/submissions")
def list_submissions(
    report_id: str | None = None,
    eng: ORMReportingEngine = Depends(_engine),
) -> Any:
    return {"submissions": eng.list_submissions(report_id)}


@router.get("/submissions/{submission_id}")
def get_submission(submission_id: str, eng: ORMReportingEngine = Depends(_engine)) -> Any:
    s = eng.get_submission(submission_id)
    if not s:
        raise HTTPException(404, "Submission not found")
    return s


@router.get("/dashboard")
def dashboard(tenant_id: str = "", eng: ORMReportingEngine = Depends(_engine)) -> Any:
    return eng.dashboard_metrics(tenant_id)
