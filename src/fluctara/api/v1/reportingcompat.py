# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reporting & Compliance Standalone Compatibility (Batch D)
"""Standalone-compatible /api/v3/reporting/* routes.

Ports the 22 routes exposed by `add_phase56_endpoints.py` in the CCW
standalone application — reports, compliance checks, schedules,
submissions, dashboard, and templates.

**Authorisation (lead first):**
- Reports, schedules and submissions are each bound to the account that
  created them via side owner maps (`_report_owner` / `_schedule_owner` /
  `_submission_owner`) — the ported wire dicts are returned wholesale, so
  ownership is held out-of-band to keep the response shape byte-identical.
  Every read/mutate-by-id route resolves ownership first: `get`/`expire`/
  `toggle`/`update-status` and cross-referencing a report from a submission
  return 404 (identical to "missing"); `run`/`submit` keep their existing
  400 "cannot" shape for an unknown-or-unowned id. The list, `/status` and
  `/dashboard` aggregates count only the caller's own records. A submission
  may only reference a report the caller owns. The stateless compliance and
  template routes (`checks/run`, `checks/score`, `templates`,
  `templates/{key}`) carry no per-user state and are guarded by bearer
  authentication alone.

**Nothing here evaluates compliance.** The templates name the checks such a report
would contain; no check is run, so every check is reported ``not_evaluated`` with its
reason, a report carries ``content_status`` ``not_generated``, and ``/checks/score``
answers 501 rather than a number. No export unit is charged, because an export unit
pays for a deliverable and there is none.

**Caveats (lead first):**
- In-memory state resets on restart.
- Schedules do not run on their own; ``/schedules/{id}/run`` records a request now.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from enum import StrEnum
from threading import RLock
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel

from fluctara.api.retention import checked, owners_of
from fluctara.api.v1.deps import get_current_user_id

router = APIRouter(prefix="/api/v3/reporting", tags=["reporting-v3"])


class ReportType(StrEnum):
    """Supported reporting categories for compliance and usage records."""

    COMPLIANCE_GDPR = "compliance_gdpr"
    COMPLIANCE_HIPAA = "compliance_hipaa"
    USAGE_SUMMARY = "usage_summary"
    CLINICAL_OUTCOMES = "clinical_outcomes"
    RESEARCH_AUDIT = "research_audit"
    SECURITY_INCIDENT = "security_incident"


class ReportStatus(StrEnum):
    """Where a report record stands; ``requested`` carries no document."""

    DRAFT = "draft"
    REQUESTED = "requested"
    GENERATED = "generated"
    DELIVERED = "delivered"
    EXPIRED = "expired"


class ScheduleFrequency(StrEnum):
    """Declared cadence for a stored reporting schedule record."""

    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"


class SubmissionStatus(StrEnum):
    """Lifecycle states of a regulatory submission record."""

    DRAFT = "draft"
    SUBMITTED = "submitted"
    ACCEPTED = "accepted"
    REJECTED = "rejected"


_TEMPLATES: dict[str, dict[str, Any]] = {
    "gdpr_monthly": {
        "key": "gdpr_monthly",
        "name": "GDPR Monthly",
        "report_type": ReportType.COMPLIANCE_GDPR.value,
        "cadence": "monthly",
        "checks": [
            "data_minimisation",
            "consent_expiry",
            "deletion_requests",
            "breach_log",
        ],
    },
    "hipaa_quarterly": {
        "key": "hipaa_quarterly",
        "name": "HIPAA Quarterly",
        "report_type": ReportType.COMPLIANCE_HIPAA.value,
        "cadence": "quarterly",
        "checks": [
            "phi_access_logs",
            "encryption_at_rest",
            "baa_coverage",
            "workforce_training",
        ],
    },
    "usage_weekly": {
        "key": "usage_weekly",
        "name": "Usage Weekly",
        "report_type": ReportType.USAGE_SUMMARY.value,
        "cadence": "weekly",
        "checks": ["session_volume", "retention_rate"],
    },
}


class GenerateReportRequest(BaseModel):
    """Request payload for recording a new reporting request."""

    report_type: str
    title: str
    template_key: str | None = None
    tenant_id: str | None = None
    region: str | None = None
    period_start: str | None = None
    period_end: str | None = None
    created_by: str = ""


class CreateScheduleRequest(BaseModel):
    """Request payload for creating a reporting schedule record."""

    template_key: str
    frequency: str
    tenant_id: str | None = None
    region: str | None = None


class CreateSubmissionRequest(BaseModel):
    """Request payload for attaching a draft regulatory submission to a report."""

    report_id: str
    authority: str
    deadline: str | None = None


class UpdateSubmissionRequest(BaseModel):
    """Request payload for updating a submission status and notes."""

    status: str
    notes: str = ""


_LOCK = RLock()
_reports: dict[str, dict[str, Any]] = {}
_schedules: dict[str, dict[str, Any]] = {}
_submissions: dict[str, dict[str, Any]] = {}


def _retire_submissions(report_id: str, user_id: str) -> None:
    """Remove the submissions that depend on an expired report."""
    for sid in _submission_owner.keys_for(user_id):
        if _submissions[sid]["report_id"] == report_id:
            del _submissions[sid]
            del _submission_owner[sid]


# Keep ownership out of the standalone responses.
_report_owner = owners_of(_reports, _retire_submissions)
_schedule_owner = owners_of(_schedules)
_submission_owner = owners_of(_submissions)


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _copy_report(report: dict[str, Any]) -> dict[str, Any]:
    return {**report, "checks": [dict(c) for c in report["checks"]]}


def _copy_template(template: dict[str, Any]) -> dict[str, Any]:
    return {**template, "checks": list(template["checks"])}


def _owned_report(report_id: str, user_id: str) -> dict[str, Any] | None:
    if _report_owner.get(report_id) != user_id:
        return None
    return _reports.get(report_id)


def _owned_schedule(schedule_id: str, user_id: str) -> dict[str, Any] | None:
    if _schedule_owner.get(schedule_id) != user_id:
        return None
    return _schedules.get(schedule_id)


def _owned_submission(submission_id: str, user_id: str) -> dict[str, Any] | None:
    if _submission_owner.get(submission_id) != user_id:
        return None
    return _submissions.get(submission_id)


def _parse_report_type(value: str) -> ReportType:
    try:
        return ReportType(value)
    except ValueError as exc:
        raise HTTPException(400, "Invalid report type") from exc


def _parse_report_status(value: str) -> ReportStatus:
    try:
        return ReportStatus(value)
    except ValueError as exc:
        raise HTTPException(400, "Invalid report status") from exc


def _parse_schedule_freq(value: str) -> ScheduleFrequency:
    try:
        return ScheduleFrequency(value)
    except ValueError as exc:
        raise HTTPException(400, "Invalid frequency") from exc


def _parse_submission_status(value: str) -> SubmissionStatus:
    try:
        return SubmissionStatus(value)
    except ValueError as exc:
        raise HTTPException(400, "Invalid submission status") from exc


NOT_EVALUATED_REASON = (
    "No compliance rule is evaluated here: the template names the checks such a report "
    "would contain, and nothing inspects the deployment, the records or the controls."
)
"""Why every check is reported as not evaluated."""


def _listed_checks(template_key: str) -> list[dict[str, Any]]:
    """Return the template's checks, each reported as not evaluated."""
    template = _TEMPLATES.get(template_key)
    if template is None:
        return []
    return [
        {
            "check_id": f"chk_{uuid.uuid4().hex[:8]}",
            "name": name,
            "status": "not_evaluated",
            "reason": NOT_EVALUATED_REASON,
        }
        for name in template["checks"]
    ]


# -----------------------------------------------------------------------------
# Routes — Status + Reports
# -----------------------------------------------------------------------------


@router.get("/status")
def reporting_status(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return caller-scoped reporting service counts and available template keys."""
    with _LOCK:
        return {
            "service": "reporting-compliance",
            "phase": 56,
            "available": True,
            "total_reports": len(_report_owner.keys_for(user_id)),
            "total_schedules": len(_schedule_owner.keys_for(user_id)),
            "total_submissions": len(_submission_owner.keys_for(user_id)),
            "templates": list(_TEMPLATES.keys()),
        }


@router.post("/reports")
def request_report(
    request: GenerateReportRequest, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Record a report request for the caller; no document is compiled and nothing is charged."""
    rt = _parse_report_type(request.report_type)
    checks = _listed_checks(request.template_key) if request.template_key is not None else []
    if request.template_key is not None and not checks:
        raise HTTPException(400, "Invalid template key")
    report_id = f"rpt_{uuid.uuid4().hex[:12]}"
    report = {
        "report_id": report_id,
        "report_type": rt.value,
        "title": request.title,
        "template_key": request.template_key,
        "tenant_id": request.tenant_id,
        "region": request.region,
        "period_start": request.period_start,
        "period_end": request.period_end,
        "created_by": request.created_by,
        "created_at": _now_iso(),
        "status": ReportStatus.REQUESTED.value,
        "content_status": "not_generated",
        "content_reason": NOT_EVALUATED_REASON,
        "checks": checks,
    }
    with _LOCK:
        _reports[report_id] = checked(report)
        _report_owner[report_id] = user_id
        return _copy_report(report)


@router.get("/reports")
def list_reports(
    report_type: str | None = Query(None),
    status: str | None = Query(None),
    tenant_id: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List the caller's report records with optional type, status and tenant filters."""
    rt = _parse_report_type(report_type) if report_type is not None else None
    st = _parse_report_status(status) if status is not None else None
    with _LOCK:
        reports = [_copy_report(_reports[key]) for key in _report_owner.keys_for(user_id)]
    if rt is not None:
        reports = [r for r in reports if r["report_type"] == rt.value]
    if st is not None:
        reports = [r for r in reports if r["status"] == st.value]
    if tenant_id is not None:
        reports = [r for r in reports if r["tenant_id"] == tenant_id]
    return {"reports": reports, "count": len(reports)}


@router.get("/reports/{report_id}")
def get_report(report_id: str, user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return a single report record owned by the caller."""
    with _LOCK:
        report = _owned_report(report_id, user_id)
        if report is None:
            raise HTTPException(404, "Report not found")
        return _copy_report(report)


@router.post("/reports/{report_id}/expire")
def expire_report(report_id: str, user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Mark an owned report record as expired."""
    with _LOCK:
        report = _owned_report(report_id, user_id)
        if report is None:
            raise HTTPException(404, "Report not found")
        report["status"] = ReportStatus.EXPIRED.value
    return {"report_id": report_id, "status": "expired"}


# -----------------------------------------------------------------------------
# Routes — Compliance checks
# -----------------------------------------------------------------------------


@router.post("/checks/run")
def list_compliance_checks(
    template_key: str = Query(...),
    tenant_id: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List the checks a template names, each reported as not evaluated."""
    checks = _listed_checks(template_key)
    if not checks:
        raise HTTPException(404, "Template not found")
    return {
        "checks": checks,
        "count": len(checks),
        "tenant_id": tenant_id,
        "evaluated": False,
        "reason": NOT_EVALUATED_REASON,
    }


@router.get("/checks/score")
def compliance_score(
    template_key: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Refuse a compliance score; nothing here evaluates compliance.

    A number would be an invented regulatory claim, so the route answers 501 and names
    what it would take to produce one.
    """
    if template_key is not None and template_key not in _TEMPLATES:
        raise HTTPException(404, "Template not found")
    raise HTTPException(501, NOT_EVALUATED_REASON)


# -----------------------------------------------------------------------------
# Routes — Schedules
# -----------------------------------------------------------------------------


@router.post("/schedules")
def create_schedule(
    request: CreateScheduleRequest, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Create a reporting schedule record owned by the caller."""
    if request.template_key not in _TEMPLATES:
        raise HTTPException(400, "Invalid template key")
    frequency = _parse_schedule_freq(request.frequency)
    schedule_id = f"sch_{uuid.uuid4().hex[:12]}"
    schedule = {
        "schedule_id": schedule_id,
        "template_key": request.template_key,
        "frequency": frequency.value,
        "tenant_id": request.tenant_id,
        "region": request.region,
        "enabled": True,
        "runs_automatically": False,
        "created_at": _now_iso(),
        "last_run_at": None,
    }
    with _LOCK:
        _schedules[schedule_id] = checked(schedule)
        _schedule_owner[schedule_id] = user_id
        return dict(schedule)


@router.get("/schedules")
def list_schedules(
    enabled_only: bool = Query(False), user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """List reporting schedules owned by the caller, optionally only enabled ones."""
    with _LOCK:
        schedules = [dict(_schedules[key]) for key in _schedule_owner.keys_for(user_id)]
    if enabled_only:
        schedules = [s for s in schedules if s["enabled"]]
    return {"schedules": schedules, "count": len(schedules)}


@router.get("/schedules/{schedule_id}")
def get_schedule(schedule_id: str, user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Return a single reporting schedule owned by the caller."""
    with _LOCK:
        schedule = _owned_schedule(schedule_id, user_id)
        if schedule is None:
            raise HTTPException(404, "Schedule not found")
        return dict(schedule)


@router.post("/schedules/{schedule_id}/toggle")
def toggle_schedule(
    schedule_id: str, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Flip the enabled flag of an owned reporting schedule."""
    with _LOCK:
        schedule = _owned_schedule(schedule_id, user_id)
        if schedule is None:
            raise HTTPException(404, "Schedule not found")
        schedule["enabled"] = not schedule["enabled"]
        enabled = schedule["enabled"]
    return {"schedule_id": schedule_id, "enabled": enabled}


@router.post("/schedules/{schedule_id}/run")
def run_schedule(schedule_id: str, user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """Record a report request from one of the caller's enabled schedules.

    No document is compiled and nothing is charged; the schedule's ``last_run_at`` moves
    so the caller can see when it was last asked for.
    """
    with _LOCK:
        schedule = _owned_schedule(schedule_id, user_id)
        if schedule is None or not schedule["enabled"]:
            raise HTTPException(400, "Cannot run (not found, disabled, or invalid template)")
        template_key = schedule["template_key"]
        template = _TEMPLATES.get(template_key)
        if template is None:
            raise HTTPException(400, "Cannot run (not found, disabled, or invalid template)")
        now = _now_iso()
        report_id = f"rpt_{uuid.uuid4().hex[:12]}"
        report = {
            "report_id": report_id,
            "report_type": template["report_type"],
            "title": f"Scheduled {template['name']}",
            "template_key": template_key,
            "tenant_id": schedule["tenant_id"],
            "region": schedule["region"],
            "period_start": None,
            "period_end": None,
            "created_by": "scheduler",
            "created_at": now,
            "status": ReportStatus.REQUESTED.value,
            "content_status": "not_generated",
            "content_reason": NOT_EVALUATED_REASON,
            "checks": _listed_checks(template_key),
        }
        updated = checked({**schedule, "last_run_at": now})
        _reports[report_id] = checked(report)
        _report_owner[report_id] = user_id
        _schedules[schedule_id] = updated
        return _copy_report(report)


# -----------------------------------------------------------------------------
# Routes — Submissions
# -----------------------------------------------------------------------------


@router.post("/submissions")
def create_submission(
    request: CreateSubmissionRequest, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Create a draft regulatory submission referencing a non-expired owned report."""
    with _LOCK:
        report = _owned_report(request.report_id, user_id)
        if report is None:
            raise HTTPException(404, "Report not found")
        if report["status"] == ReportStatus.EXPIRED.value:
            raise HTTPException(400, "Cannot create submission for expired report")
        submission_id = f"sub_{uuid.uuid4().hex[:12]}"
        submission = {
            "submission_id": submission_id,
            "report_id": request.report_id,
            "authority": request.authority,
            "deadline": request.deadline,
            "status": SubmissionStatus.DRAFT.value,
            "notes": "",
            "created_at": _now_iso(),
            "submitted_at": None,
        }
        _submissions[submission_id] = checked(submission)
        _submission_owner[submission_id] = user_id
        return dict(submission)


@router.get("/submissions")
def list_submissions(
    status: str | None = Query(None),
    report_id: str | None = Query(None),
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """List the caller's submissions with optional status and report filters."""
    st = _parse_submission_status(status) if status is not None else None
    with _LOCK:
        submissions = [dict(_submissions[key]) for key in _submission_owner.keys_for(user_id)]
    if st is not None:
        submissions = [s for s in submissions if s["status"] == st.value]
    if report_id is not None:
        submissions = [s for s in submissions if s["report_id"] == report_id]
    return {"submissions": submissions, "count": len(submissions)}


@router.get("/submissions/{submission_id}")
def get_submission(
    submission_id: str, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Return a single regulatory submission owned by the caller."""
    with _LOCK:
        submission = _owned_submission(submission_id, user_id)
        if submission is None:
            raise HTTPException(404, "Submission not found")
        return dict(submission)


@router.post("/submissions/{submission_id}/submit")
def submit_submission(
    submission_id: str, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Transition an owned draft submission to submitted if its report has not expired."""
    with _LOCK:
        submission = _owned_submission(submission_id, user_id)
        if submission is None or submission["status"] != SubmissionStatus.DRAFT.value:
            raise HTTPException(400, "Cannot submit (not found or not draft)")
        report = _owned_report(submission["report_id"], user_id)
        if report is None or report["status"] == ReportStatus.EXPIRED.value:
            raise HTTPException(400, "Cannot submit (report missing or expired)")
        updated = {
            **submission,
            "status": SubmissionStatus.SUBMITTED.value,
            "submitted_at": _now_iso(),
        }
        _submissions[submission_id] = checked(updated)
    return {"submission_id": submission_id, "status": "submitted"}


@router.put("/submissions/{submission_id}/status")
def update_submission_status(
    submission_id: str,
    request: UpdateSubmissionRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Update the status and notes of an owned regulatory submission."""
    status = _parse_submission_status(request.status)
    with _LOCK:
        submission = _owned_submission(submission_id, user_id)
        if submission is None:
            raise HTTPException(404, "Submission not found")
        _submissions[submission_id] = checked(
            {**submission, "status": status.value, "notes": request.notes}
        )
    return {"submission_id": submission_id, "status": status.value}


# -----------------------------------------------------------------------------
# Routes — Dashboard + templates
# -----------------------------------------------------------------------------


@router.get("/dashboard")
def dashboard_metrics(
    tenant_id: str | None = Query(None), user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Return caller-scoped report and submission counts, optionally filtered by tenant."""
    with _LOCK:
        reports = [dict(_reports[key]) for key in _report_owner.keys_for(user_id)]
        submissions = [dict(_submissions[key]) for key in _submission_owner.keys_for(user_id)]
    if tenant_id is not None:
        reports = [r for r in reports if r["tenant_id"] == tenant_id]
        tenant_report_ids = {r["report_id"] for r in reports}
        submissions = [s for s in submissions if s["report_id"] in tenant_report_ids]
    return {
        "total_reports": len(reports),
        "reports_by_status": {
            status.value: sum(1 for r in reports if r["status"] == status.value)
            for status in ReportStatus
        },
        "total_submissions": len(submissions),
        "submissions_by_status": {
            status.value: sum(1 for s in submissions if s["status"] == status.value)
            for status in SubmissionStatus
        },
        "tenant_id": tenant_id,
    }


@router.get("/templates")
def list_templates(user_id: str = Depends(get_current_user_id)) -> dict[str, Any]:
    """List all reporting template definitions."""
    return {
        "templates": [_copy_template(template) for template in _TEMPLATES.values()],
        "count": len(_TEMPLATES),
    }


@router.get("/templates/{key}")
def get_template(
    key: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return a single reporting template definition by key."""
    template = _TEMPLATES.get(key)
    if template is None:
        raise HTTPException(404, "Template not found")
    return _copy_template(template)


def erase_user_data(user_id: str) -> int:
    """Erase all process-memory reports, schedules, and submissions owned by ``user_id``."""
    removed = 0
    with _LOCK:
        for owners, store in (
            (_report_owner, _reports),
            (_schedule_owner, _schedules),
            (_submission_owner, _submissions),
        ):
            owned = owners.keys_for(user_id)
            for key in owned:
                del owners[key]
                if store.pop(key, None) is not None:
                    removed += 1
    return removed
