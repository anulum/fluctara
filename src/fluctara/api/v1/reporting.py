# Fluctara Engine
# Copyright (c) 2023-2026 Miroslav Sotek. All rights reserved.
# License: GNU AGPL v3 | Commercial licensing available
"""REST endpoints for reporting and compliance."""

from __future__ import annotations

from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from fluctara.reporting.engine import ReportingEngine

router = APIRouter(prefix="/api/v1/reporting", tags=["reporting"])

_engine: ReportingEngine | None = None


def _lazy() -> ReportingEngine:
    global _engine
    if _engine is None:
        _engine = ReportingEngine()
    return _engine


class ReportRequest(BaseModel):
    report_type: str
    title: str = ""
    tenant_id: str = ""
    metadata: dict | None = None


class ScheduleRequest(BaseModel):
    report_type: str
    frequency: str
    tenant_id: str


class SubmissionRequest(BaseModel):
    report_id: str
    authority: str
    notes: str = ""


@router.get("/types")
def list_types():
    return {"types": _lazy().available_types()}


@router.post("/reports")
def generate_report(req: ReportRequest):
    r = _lazy().generate_report(req.report_type, req.title, req.tenant_id, req.metadata)
    return asdict(r)


@router.get("/reports")
def list_reports(tenant_id: str | None = None, limit: int = 20):
    return {"reports": _lazy().list_reports(tenant_id, limit)}


@router.get("/reports/{report_id}")
def get_report(report_id: str):
    r = _lazy().get_report(report_id)
    if not r:
        raise HTTPException(404, "Report not found")
    return r


@router.post("/schedules")
def create_schedule(req: ScheduleRequest):
    s = _lazy().create_schedule(req.report_type, req.frequency, req.tenant_id)
    return asdict(s)


@router.get("/schedules")
def list_schedules(tenant_id: str | None = None):
    return {"schedules": _lazy().list_schedules(tenant_id)}


@router.get("/schedules/{schedule_id}")
def get_schedule(schedule_id: str):
    s = _lazy().get_schedule(schedule_id)
    if not s:
        raise HTTPException(404, "Schedule not found")
    return s


@router.patch("/schedules/{schedule_id}/toggle")
def toggle_schedule(schedule_id: str):
    s = _lazy().toggle_schedule(schedule_id)
    if not s:
        raise HTTPException(404, "Schedule not found")
    return s


@router.delete("/schedules/{schedule_id}")
def delete_schedule(schedule_id: str):
    if not _lazy().delete_schedule(schedule_id):
        raise HTTPException(404, "Schedule not found")
    return {"deleted": True}


@router.post("/submissions")
def create_submission(req: SubmissionRequest):
    s = _lazy().create_submission(req.report_id, req.authority, req.notes)
    if not s:
        raise HTTPException(404, "Report not found")
    return asdict(s)


@router.post("/submissions/{submission_id}/submit")
def submit(submission_id: str):
    s = _lazy().submit(submission_id)
    if not s:
        raise HTTPException(404, "Submission not found")
    return s


@router.patch("/submissions/{submission_id}/status")
def update_submission_status(submission_id: str, status: str):
    s = _lazy().update_submission_status(submission_id, status)
    if not s:
        raise HTTPException(404, "Submission not found")
    return s


@router.get("/submissions")
def list_submissions(report_id: str | None = None):
    return {"submissions": _lazy().list_submissions(report_id)}


@router.get("/submissions/{submission_id}")
def get_submission(submission_id: str):
    s = _lazy().get_submission(submission_id)
    if not s:
        raise HTTPException(404, "Submission not found")
    return s


@router.get("/dashboard")
def dashboard(tenant_id: str = ""):
    return _lazy().dashboard_metrics(tenant_id)
