# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reporting Suite
"""Reporting and compliance: report records, regulatory submissions, schedules, dashboards.

Nothing here evaluates compliance: a report lists the rules its type names, each recorded
as not evaluated (``passed`` is ``None``), and the dashboard counts what is listed rather
than a pass rate. No REST route serves this module today; ``/api/v1/reporting`` is backed
by :class:`~fluctara.reporting.orm_reports.ORMReportStore`.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

NOT_EVALUATED_REASON = "not evaluated: nothing inspects the deployment, the records or the controls"
"""Why a listed rule carries no verdict."""


class ReportType(StrEnum):
    SOC2 = "soc2"
    HIPAA = "hipaa"
    GDPR = "gdpr"
    DATA_RESIDENCY = "data_residency"
    CUSTOM = "custom"


class ScheduleFrequency(StrEnum):
    DAILY = "daily"
    WEEKLY = "weekly"
    MONTHLY = "monthly"
    QUARTERLY = "quarterly"
    ANNUAL = "annual"


class ReportStatus(StrEnum):
    PENDING = "pending"
    GENERATING = "generating"
    COMPLETE = "complete"
    FAILED = "failed"


class CheckSeverity(StrEnum):
    INFO = "info"
    WARNING = "warning"
    CRITICAL = "critical"


class SubmissionStatus(StrEnum):
    DRAFT = "draft"
    SUBMITTED = "submitted"
    UNDER_REVIEW = "under_review"
    APPROVED = "approved"
    REJECTED = "rejected"


@dataclass
class ComplianceCheck:
    """One rule of a compliance report; ``passed`` is None while nothing evaluates it."""

    check_id: str
    report_id: str
    rule: str
    passed: bool | None
    severity: str
    detail: str = ""
    checked_at: str = ""


@dataclass
class Report:
    report_id: str
    report_type: str
    title: str
    status: str
    tenant_id: str = ""
    checks: list[dict[str, Any]] = field(default_factory=list)
    summary: dict[str, Any] = field(default_factory=dict)
    created_at: str = ""
    completed_at: str | None = None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class ReportSchedule:
    schedule_id: str
    report_type: str
    frequency: str
    tenant_id: str
    enabled: bool = True
    last_run: str | None = None
    next_run: str | None = None
    created_at: str = ""


@dataclass
class RegulatorySubmission:
    submission_id: str
    report_id: str
    authority: str
    status: str
    submitted_at: str | None = None
    response_at: str | None = None
    notes: str = ""
    created_at: str = ""


@dataclass
class DashboardMetrics:
    """Counts over the reports held; no check is evaluated, so none passes or fails."""

    total_reports: int
    listed_checks: int
    evaluated_checks: int
    pending_submissions: int
    active_schedules: int
    reason: str = NOT_EVALUATED_REASON
    generated_at: str = ""


NOT_EVALUATED_REASON = "not evaluated: nothing inspects the deployment, the records or the controls"
"""Why a listed rule carries no verdict."""

_COMPLIANCE_RULES: dict[str, list[dict[str, str]]] = {
    "soc2": [
        {"rule": "access_control", "description": "Verify role-based access controls"},
        {"rule": "encryption_at_rest", "description": "AES-256 encryption for stored data"},
        {"rule": "encryption_in_transit", "description": "TLS 1.2+ for all connections"},
        {"rule": "audit_logging", "description": "Audit log retention >= 90 days"},
        {"rule": "incident_response", "description": "Incident response plan documented"},
    ],
    "hipaa": [
        {"rule": "phi_encryption", "description": "PHI encrypted at rest and in transit"},
        {"rule": "access_audit", "description": "Access to PHI audited"},
        {"rule": "baa_signed", "description": "Business Associate Agreement on file"},
        {"rule": "minimum_necessary", "description": "Minimum necessary data exposure"},
    ],
    "gdpr": [
        {"rule": "consent_records", "description": "Lawful basis for processing recorded"},
        {
            "rule": "data_portability",
            "description": "Data export available in machine-readable format",
        },
        {"rule": "right_to_erasure", "description": "Deletion request handling verified"},
        {"rule": "dpo_designated", "description": "Data Protection Officer designated"},
        {"rule": "breach_notification", "description": "72-hour breach notification process"},
    ],
    "data_residency": [
        {"rule": "region_compliance", "description": "Data stored in declared region"},
        {"rule": "cross_border_controls", "description": "Cross-border transfers documented"},
        {"rule": "local_encryption_keys", "description": "Encryption keys in same jurisdiction"},
    ],
}


class ReportingSuite:
    """In-memory reporting suite: compliance-checked reports, schedules, submissions, dashboards."""

    def __init__(self) -> None:
        self._reports: dict[str, Report] = {}
        self._schedules: dict[str, ReportSchedule] = {}
        self._submissions: dict[str, RegulatorySubmission] = {}

    def generate_report(
        self,
        report_type: str,
        title: str = "",
        tenant_id: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> Report:
        rid = uuid.uuid4().hex[:16]
        title = title or f"{report_type.upper()} Compliance Report"
        checks = self._list_checks(rid, report_type)

        report = Report(
            report_id=rid,
            report_type=report_type,
            title=title,
            status=ReportStatus.COMPLETE.value,
            tenant_id=tenant_id,
            checks=checks,
            summary={
                "total_checks": len(checks),
                "evaluated": 0,
                "not_evaluated": len(checks),
                "reason": NOT_EVALUATED_REASON,
            },
            created_at=datetime.now(UTC).isoformat(),
            completed_at=datetime.now(UTC).isoformat(),
            metadata=metadata or {},
        )
        self._reports[rid] = report
        return report

    def _list_checks(self, report_id: str, report_type: str) -> list[dict[str, Any]]:
        """List the rules of ``report_type``, each recorded as not evaluated.

        Nothing inspects the deployment, the records or the controls, so no rule is
        marked passed or failed: ``passed`` is ``None`` and the detail states the rule
        and that it was not evaluated.
        """
        return [
            asdict(
                ComplianceCheck(
                    check_id=uuid.uuid4().hex[:12],
                    report_id=report_id,
                    rule=rule_def["rule"],
                    passed=None,
                    severity=CheckSeverity.INFO.value,
                    detail=f"{rule_def['description']} — {NOT_EVALUATED_REASON}",
                    checked_at=datetime.now(UTC).isoformat(),
                )
            )
            for rule_def in _COMPLIANCE_RULES.get(report_type, [])
        ]

    def get_report(self, report_id: str) -> dict[str, Any] | None:
        r = self._reports.get(report_id)
        return asdict(r) if r else None

    def list_reports(self, tenant_id: str | None = None, limit: int = 20) -> list[dict[str, Any]]:
        items = list(self._reports.values())
        if tenant_id:
            items = [r for r in items if r.tenant_id == tenant_id]
        items.sort(key=lambda r: r.created_at, reverse=True)
        return [asdict(r) for r in items[:limit]]

    def available_types(self) -> list[dict[str, Any]]:
        return [
            {"type": rt.value, "rule_count": len(_COMPLIANCE_RULES.get(rt.value, []))}
            for rt in ReportType
        ]

    def create_schedule(
        self,
        report_type: str,
        frequency: str,
        tenant_id: str,
    ) -> ReportSchedule:
        sid = uuid.uuid4().hex[:12]
        sched = ReportSchedule(
            schedule_id=sid,
            report_type=report_type,
            frequency=frequency,
            tenant_id=tenant_id,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._schedules[sid] = sched
        return sched

    def list_schedules(self, tenant_id: str | None = None) -> list[dict[str, Any]]:
        items = list(self._schedules.values())
        if tenant_id:
            items = [s for s in items if s.tenant_id == tenant_id]
        return [asdict(s) for s in items]

    def get_schedule(self, schedule_id: str) -> dict[str, Any] | None:
        s = self._schedules.get(schedule_id)
        return asdict(s) if s else None

    def toggle_schedule(self, schedule_id: str) -> dict[str, Any] | None:
        s = self._schedules.get(schedule_id)
        if not s:
            return None
        s.enabled = not s.enabled
        return asdict(s)

    def delete_schedule(self, schedule_id: str) -> bool:
        return self._schedules.pop(schedule_id, None) is not None

    def create_submission(
        self,
        report_id: str,
        authority: str,
        notes: str = "",
    ) -> RegulatorySubmission | None:
        if report_id not in self._reports:
            return None
        sid = uuid.uuid4().hex[:12]
        sub = RegulatorySubmission(
            submission_id=sid,
            report_id=report_id,
            authority=authority,
            status=SubmissionStatus.DRAFT.value,
            notes=notes,
            created_at=datetime.now(UTC).isoformat(),
        )
        self._submissions[sid] = sub
        return sub

    def submit(self, submission_id: str) -> dict[str, Any] | None:
        sub = self._submissions.get(submission_id)
        if not sub:
            return None
        sub.status = SubmissionStatus.SUBMITTED.value
        sub.submitted_at = datetime.now(UTC).isoformat()
        return asdict(sub)

    def update_submission_status(self, submission_id: str, status: str) -> dict[str, Any] | None:
        sub = self._submissions.get(submission_id)
        if not sub:
            return None
        sub.status = status
        if status in (SubmissionStatus.APPROVED.value, SubmissionStatus.REJECTED.value):
            sub.response_at = datetime.now(UTC).isoformat()
        return asdict(sub)

    def list_submissions(self, report_id: str | None = None) -> list[dict[str, Any]]:
        items = list(self._submissions.values())
        if report_id:
            items = [s for s in items if s.report_id == report_id]
        return [asdict(s) for s in items]

    def get_submission(self, submission_id: str) -> dict[str, Any] | None:
        s = self._submissions.get(submission_id)
        return asdict(s) if s else None

    def dashboard_metrics(self, tenant_id: str = "") -> dict[str, Any]:
        """Count the reports, the rules they list and how many were evaluated (none)."""
        reports = [r for r in self._reports.values() if not tenant_id or r.tenant_id == tenant_id]
        listed = sum(len(r.checks) for r in reports)
        evaluated = sum(1 for r in reports for c in r.checks if c.get("passed") is not None)
        pending_subs = sum(
            1
            for s in self._submissions.values()
            if s.status
            in (
                SubmissionStatus.DRAFT.value,
                SubmissionStatus.SUBMITTED.value,
                SubmissionStatus.UNDER_REVIEW.value,
            )
        )
        active_scheds = sum(1 for s in self._schedules.values() if s.enabled)

        m = DashboardMetrics(
            total_reports=len(reports),
            listed_checks=listed,
            evaluated_checks=evaluated,
            pending_submissions=pending_subs,
            active_schedules=active_scheds,
            generated_at=datetime.now(UTC).isoformat(),
        )
        return asdict(m)
