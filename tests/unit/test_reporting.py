# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fluctara.reporting.engine import ReportingEngine


def test_generate_soc2_report():
    eng = ReportingEngine()
    report = eng.generate_report("soc2")
    assert report.report_id
    assert report.status == "complete"
    assert len(report.checks) == 5
    assert report.summary["passed"] == 5


def test_generate_hipaa_report():
    eng = ReportingEngine()
    report = eng.generate_report("hipaa", title="HIPAA Annual")
    assert report.title == "HIPAA Annual"
    assert len(report.checks) == 4


def test_generate_gdpr_report():
    eng = ReportingEngine()
    report = eng.generate_report("gdpr", tenant_id="t1")
    assert len(report.checks) == 5
    assert report.tenant_id == "t1"


def test_get_report():
    eng = ReportingEngine()
    report = eng.generate_report("soc2")
    result = eng.get_report(report.report_id)
    assert result is not None
    assert result["report_type"] == "soc2"
    assert eng.get_report("nonexistent") is None


def test_list_reports_with_filter():
    eng = ReportingEngine()
    eng.generate_report("soc2", tenant_id="t1")
    eng.generate_report("hipaa", tenant_id="t2")
    eng.generate_report("soc2", tenant_id="t1")
    all_reports = eng.list_reports()
    assert len(all_reports) == 3
    t1_reports = eng.list_reports(tenant_id="t1")
    assert len(t1_reports) == 2


def test_available_types():
    eng = ReportingEngine()
    types = eng.available_types()
    type_names = [t["type"] for t in types]
    assert "soc2" in type_names
    assert "hipaa" in type_names
    assert "gdpr" in type_names


def test_create_schedule():
    eng = ReportingEngine()
    sched = eng.create_schedule("soc2", "monthly", "t1")
    assert sched.schedule_id
    assert sched.enabled is True
    result = eng.get_schedule(sched.schedule_id)
    assert result is not None


def test_toggle_schedule():
    eng = ReportingEngine()
    sched = eng.create_schedule("hipaa", "quarterly", "t1")
    toggled = eng.toggle_schedule(sched.schedule_id)
    assert toggled is not None
    assert toggled["enabled"] is False


def test_delete_schedule():
    eng = ReportingEngine()
    sched = eng.create_schedule("soc2", "annual", "t1")
    assert eng.delete_schedule(sched.schedule_id) is True
    assert eng.get_schedule(sched.schedule_id) is None
    assert eng.delete_schedule("nonexistent") is False


def test_create_submission():
    eng = ReportingEngine()
    report = eng.generate_report("soc2")
    sub = eng.create_submission(report.report_id, "SEC")
    assert sub is not None
    assert sub.status == "draft"
    assert eng.create_submission("nonexistent", "SEC") is None


def test_submit_and_update_status():
    eng = ReportingEngine()
    report = eng.generate_report("hipaa")
    sub = eng.create_submission(report.report_id, "HHS")
    submitted = eng.submit(sub.submission_id)
    assert submitted is not None
    assert submitted["status"] == "submitted"
    updated = eng.update_submission_status(sub.submission_id, "approved")
    assert updated["status"] == "approved"


def test_list_submissions():
    eng = ReportingEngine()
    r1 = eng.generate_report("soc2")
    r2 = eng.generate_report("hipaa")
    eng.create_submission(r1.report_id, "SEC")
    eng.create_submission(r2.report_id, "HHS")
    all_subs = eng.list_submissions()
    assert len(all_subs) == 2
    r1_subs = eng.list_submissions(report_id=r1.report_id)
    assert len(r1_subs) == 1


def test_dashboard_metrics():
    eng = ReportingEngine()
    eng.generate_report("soc2", tenant_id="t1")
    eng.generate_report("hipaa", tenant_id="t1")
    eng.create_schedule("gdpr", "weekly", "t1")
    metrics = eng.dashboard_metrics(tenant_id="t1")
    assert metrics["total_reports"] == 2
    assert metrics["pass_rate"] > 0
    assert metrics["active_schedules"] == 1
