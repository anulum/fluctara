# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Reporting
"""Unit tests for the standalone in-memory reporting and compliance suite."""

from __future__ import annotations

import pytest

from fluctara.reporting.suite import ReportingSuite, ReportingValidationError
from tests.unit._optional import must


def test_generate_soc2_report() -> None:
    """A report lists its type's rules and marks every one as not evaluated."""

    eng = ReportingSuite()
    meta = {"scope": "prod"}
    report = eng.generate_report("soc2", metadata=meta)
    meta["scope"] = "mutated"
    assert report.report_id
    assert report.status == "complete"
    assert report.metadata == {"scope": "prod"}
    assert len(report.checks) == 5
    assert {c["passed"] for c in report.checks} == {None}
    assert report.summary["not_evaluated"] == 5
    assert report.summary["evaluated"] == 0
    assert "nothing inspects" in report.summary["reason"]
    with pytest.raises(ReportingValidationError, match="Invalid report type"):
        eng.generate_report("bogus")


def test_generate_hipaa_report() -> None:
    """Generate a HIPAA report with an explicit title and four listed rules."""

    eng = ReportingSuite()
    report = eng.generate_report("hipaa", title="HIPAA Annual")
    assert report.title == "HIPAA Annual"
    assert len(report.checks) == 4


def test_generate_gdpr_report() -> None:
    """Generate a tenant-scoped GDPR report with five listed rules."""

    eng = ReportingSuite()
    report = eng.generate_report("gdpr", tenant_id="t1")
    assert len(report.checks) == 5
    assert report.tenant_id == "t1"


def test_get_report() -> None:
    """Retrieve an existing report by identifier and return None when absent."""

    eng = ReportingSuite()
    report = eng.generate_report("soc2")
    result = eng.get_report(report.report_id)
    assert result is not None
    assert result["report_type"] == "soc2"
    assert eng.get_report("nonexistent") is None


def test_list_reports_with_filter() -> None:
    """List reports unfiltered, scoped by tenant_id, and with non-positive limits."""

    eng = ReportingSuite()
    eng.generate_report("soc2", tenant_id="t1")
    eng.generate_report("hipaa", tenant_id="t2")
    eng.generate_report("soc2", tenant_id="t1")
    all_reports = eng.list_reports()
    assert len(all_reports) == 3
    t1_reports = eng.list_reports(tenant_id="t1")
    assert len(t1_reports) == 2
    assert eng.list_reports(limit=0) == []
    assert eng.list_reports(limit=-1) == []


def test_available_types() -> None:
    """Enumerate supported compliance report types and their rule counts."""

    eng = ReportingSuite()
    types = eng.available_types()
    type_names = [t["type"] for t in types]
    assert "soc2" in type_names
    assert "hipaa" in type_names
    assert "gdpr" in type_names


def test_create_schedule() -> None:
    """Create a validated recurring report schedule and reject invalid enum inputs."""

    eng = ReportingSuite()
    sched = eng.create_schedule("soc2", "monthly", "t1")
    assert sched.schedule_id
    assert sched.enabled is True
    result = eng.get_schedule(sched.schedule_id)
    assert result is not None
    with pytest.raises(ReportingValidationError, match="Invalid report type"):
        eng.create_schedule("bogus", "monthly", "t1")
    with pytest.raises(ReportingValidationError, match="Invalid schedule frequency"):
        eng.create_schedule("soc2", "hourly", "t1")


def test_toggle_schedule() -> None:
    """Invert the enabled flag on an existing schedule."""

    eng = ReportingSuite()
    sched = eng.create_schedule("hipaa", "quarterly", "t1")
    toggled = eng.toggle_schedule(sched.schedule_id)
    assert toggled is not None
    assert toggled["enabled"] is False


def test_delete_schedule() -> None:
    """Delete an existing schedule and return False for unknown identifiers."""

    eng = ReportingSuite()
    sched = eng.create_schedule("soc2", "annual", "t1")
    assert eng.delete_schedule(sched.schedule_id) is True
    assert eng.get_schedule(sched.schedule_id) is None
    assert eng.delete_schedule("nonexistent") is False


def test_create_submission() -> None:
    """Create a draft submission for an existing report and return None when missing."""

    eng = ReportingSuite()
    report = eng.generate_report("soc2")
    sub = eng.create_submission(report.report_id, "SEC")
    assert sub is not None
    assert sub.status == "draft"
    assert eng.create_submission("nonexistent", "SEC") is None


def test_submit_and_update_status() -> None:
    """Submit a draft idempotently, approve it, and refuse invalid status transitions."""

    eng = ReportingSuite()
    report = eng.generate_report("hipaa")
    sub = eng.create_submission(report.report_id, "HHS")
    submitted = eng.submit(must(sub).submission_id)
    assert submitted is not None
    assert submitted["status"] == "submitted"
    submitted_again = eng.submit(must(sub).submission_id)
    assert must(submitted_again)["submitted_at"] == submitted["submitted_at"]
    updated = eng.update_submission_status(must(sub).submission_id, "approved")
    assert must(updated)["status"] == "approved"
    with pytest.raises(ReportingValidationError, match="Invalid submission status"):
        eng.update_submission_status(must(sub).submission_id, "bogus")


def test_list_submissions() -> None:
    """List submissions unfiltered and filtered by report identifier."""

    eng = ReportingSuite()
    r1 = eng.generate_report("soc2")
    r2 = eng.generate_report("hipaa")
    eng.create_submission(r1.report_id, "SEC")
    eng.create_submission(r2.report_id, "HHS")
    all_subs = eng.list_submissions()
    assert len(all_subs) == 2
    r1_subs = eng.list_submissions(report_id=r1.report_id)
    assert len(r1_subs) == 1


def test_dashboard_metrics() -> None:
    """The dashboard counts listed rules, not passes, and scopes counts to tenant_id."""

    eng = ReportingSuite()
    r1 = eng.generate_report("soc2", tenant_id="t1")
    eng.generate_report("hipaa", tenant_id="t1")
    r2 = eng.generate_report("gdpr", tenant_id="t2")
    eng.create_schedule("gdpr", "weekly", "t1")
    eng.create_schedule("soc2", "monthly", "t2")
    eng.create_submission(r1.report_id, "SEC")
    eng.create_submission(r2.report_id, "ICO")
    eng.create_submission(r2.report_id, "CNIL")
    metrics = eng.dashboard_metrics(tenant_id="t1")
    assert metrics["total_reports"] == 2
    assert metrics["listed_checks"] == 9
    assert metrics["evaluated_checks"] == 0
    assert metrics["pending_submissions"] == 1
    assert metrics["active_schedules"] == 1
    metrics_t2 = eng.dashboard_metrics(tenant_id="t2")
    assert metrics_t2["total_reports"] == 1
    assert metrics_t2["pending_submissions"] == 2
    assert metrics_t2["active_schedules"] == 1


# ---------------------------------------------------------------------------
# get_submission / list_schedules / edge-case report generation
# Relocated from the dissolved test_coverage_final.py bucket: the base
# ReportingSuite (non-persistent reference; production routes use
# ORMReportStore) has no other cover for these methods, so this file is the
# sole cover of reporting/suite.py get_submission (302-303) and the
# tenant-filtered list_schedules (239-242).
# ---------------------------------------------------------------------------


def test_get_submission_exists() -> None:
    """Return detached details for an existing regulatory submission."""

    eng = ReportingSuite()
    report = eng.generate_report("soc2")
    sub = eng.create_submission(report.report_id, "SEC", notes="Annual audit")
    result = eng.get_submission(must(sub).submission_id)
    assert result is not None
    assert result["authority"] == "SEC"
    assert result["notes"] == "Annual audit"
    assert result["status"] == "draft"


def test_get_submission_nonexistent() -> None:
    """Return None when fetching a missing regulatory submission."""

    eng = ReportingSuite()
    assert eng.get_submission("no-such-id") is None


def test_dashboard_metrics_empty() -> None:
    """Dashboard with no data at all."""

    eng = ReportingSuite()
    m = eng.dashboard_metrics()
    assert m["total_reports"] == 0
    assert m["listed_checks"] == 0
    assert m["pending_submissions"] == 0


def test_dashboard_metrics_counts_pending_submissions() -> None:
    """Pending submissions include draft, submitted, under_review."""

    eng = ReportingSuite()
    r = eng.generate_report("soc2")
    s1 = eng.create_submission(r.report_id, "SEC")
    eng.submit(must(s1).submission_id)
    s2 = eng.create_submission(r.report_id, "FDA")
    eng.update_submission_status(must(s2).submission_id, "under_review")
    _ = eng.create_submission(r.report_id, "EMA")  # stays draft
    m = eng.dashboard_metrics()
    assert m["pending_submissions"] == 3


def test_list_schedules_filtered() -> None:
    """Filter schedules by tenant identifier."""

    eng = ReportingSuite()
    eng.create_schedule("soc2", "monthly", "t1")
    eng.create_schedule("hipaa", "weekly", "t2")
    result = eng.list_schedules(tenant_id="t1")
    assert len(result) == 1
    assert result[0]["tenant_id"] == "t1"


def test_generate_data_residency_report() -> None:
    """Generate a data-residency report listing its three regional rules."""

    eng = ReportingSuite()
    r = eng.generate_report("data_residency", tenant_id="eu-west")
    assert r.report_type == "data_residency"
    assert len(r.checks) == 3


def test_generate_custom_report_no_rules() -> None:
    """Generate a custom report with zero predefined rules."""

    eng = ReportingSuite()
    r = eng.generate_report("custom", title="Custom Audit")
    assert r.title == "Custom Audit"
    assert len(r.checks) == 0
    assert r.summary["not_evaluated"] == 0


def test_toggle_schedule_nonexistent_returns_none() -> None:
    """Return None when toggling an unknown schedule identifier."""

    eng = ReportingSuite()
    assert eng.toggle_schedule("no-such-id") is None


def test_submit_nonexistent_returns_none() -> None:
    """Return None when submitting an unknown submission identifier."""

    eng = ReportingSuite()
    assert eng.submit("no-such-id") is None


def test_update_submission_status_nonexistent_returns_none() -> None:
    """Return None when updating status on an unknown submission identifier."""

    eng = ReportingSuite()
    assert eng.update_submission_status("no-such-id", "approved") is None


def test_list_schedules_unfiltered_returns_all() -> None:
    """Return every schedule when no tenant filter is supplied."""

    eng = ReportingSuite()
    eng.create_schedule("soc2", "monthly", "t1")
    eng.create_schedule("hipaa", "weekly", "t2")
    result = eng.list_schedules()
    assert len(result) == 2


def test_custody_isolation_strict_inputs_and_submission_lifecycle() -> None:
    """Verify deep custody isolation, strict bounds, and submission timestamp lifecycle."""

    eng = ReportingSuite()
    nested_meta = {"tags": ["q1"]}
    report = eng.generate_report("soc2", metadata=nested_meta)
    nested_meta["tags"].append("caller-mutated")
    report.checks.clear()
    report.metadata["tags"].append("return-mutated")

    stored = must(eng.get_report(report.report_id))
    assert stored["metadata"] == {"tags": ["q1"]}
    assert len(stored["checks"]) == 5

    sched = eng.create_schedule("soc2", "monthly", "  t1  ")
    sched.enabled = False
    assert sched.tenant_id == "t1"
    assert must(eng.get_schedule(sched.schedule_id))["enabled"] is True

    sub = must(eng.create_submission(report.report_id, "  SEC  "))
    sub.status = "approved"
    assert sub.authority == "SEC"
    assert must(eng.get_submission(sub.submission_id))["status"] == "draft"

    with pytest.raises(ReportingValidationError, match="Report limit"):
        eng.list_reports(limit=True)
    for blank in ("", "   "):
        with pytest.raises(ReportingValidationError, match="Tenant identifier"):
            eng.create_schedule("soc2", "monthly", blank)
        with pytest.raises(ReportingValidationError, match="Regulatory authority"):
            eng.create_submission(report.report_id, blank)

    sub2 = must(eng.create_submission(report.report_id, "FDA"))
    reviewing = must(eng.update_submission_status(sub2.submission_id, "under_review"))
    assert reviewing["submitted_at"] is not None
    assert reviewing["response_at"] is None

    rejected = must(eng.update_submission_status(sub2.submission_id, "rejected"))
    assert rejected["submitted_at"] == reviewing["submitted_at"]
    assert rejected["response_at"] is not None

    with pytest.raises(ReportingValidationError, match="Decided submission"):
        eng.submit(sub2.submission_id)

    reopened = must(eng.update_submission_status(sub2.submission_id, "under_review"))
    assert reopened["submitted_at"] == reviewing["submitted_at"]
    assert reopened["response_at"] is None

    drafted = must(eng.update_submission_status(sub2.submission_id, "draft"))
    assert drafted["submitted_at"] is None
    assert drafted["response_at"] is None
