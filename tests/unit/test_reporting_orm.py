# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Reporting ORM
"""Tests for the persistence-backed reporting engine.

Covers report CRUD with the update not-found return, the available type list,
ad-hoc report generation with the default title and tenant ownership, schedule
CRUD with the toggle not-found return and tenant filtering, submission creation
gated on the report, submit and status updates with their not-found returns,
submission listing with the report filter, and dashboard metrics with the
tenant filter. Uses the in-memory persistence backend (db=None); no Rust path.
"""

from __future__ import annotations

from fluctara.reporting.orm_engine import ORMReportingEngine


def _eng() -> ORMReportingEngine:
    return ORMReportingEngine(db=None)


class TestReports:
    def test_create_and_get(self):
        eng = _eng()
        report = eng.create_report("u1", "Quarterly", "body", "compliance")
        fetched = eng.get_report(report["report_id"])
        assert fetched is not None
        assert fetched["title"] == "Quarterly"
        assert fetched["status"] == "draft"

    def test_get_missing_returns_none(self):
        assert _eng().get_report("nope") is None

    def test_update_report(self):
        eng = _eng()
        report = eng.create_report("u1", "Draft")
        updated = eng.update_report(report["report_id"], status="final")
        assert updated["status"] == "final"
        assert "updated_at" in updated

    def test_update_missing_returns_none(self):
        assert _eng().update_report("nope", status="final") is None

    def test_delete_report(self):
        eng = _eng()
        report = eng.create_report("u1", "Temp")
        assert eng.delete_report(report["report_id"]) is True
        assert eng.get_report(report["report_id"]) is None

    def test_list_reports(self):
        eng = _eng()
        eng.create_report("u1", "A")
        eng.create_report("u1", "B")
        assert len(eng.list_reports("u1")) == 2

    def test_available_types(self):
        assert "summary" in _eng().available_types()

    def test_generate_with_defaults(self):
        report = _eng().generate_report("operational")
        assert report["title"] == "operational report"
        assert report["status"] == "generated"

    def test_generate_with_tenant_and_title(self):
        report = _eng().generate_report("clinical", title="Q1", tenant_id="t1")
        assert report["title"] == "Q1"
        assert report["tenant_id"] == "t1"


class TestSchedules:
    def test_create_and_get(self):
        eng = _eng()
        schedule = eng.create_schedule("summary", "weekly", "t1")
        fetched = eng.get_schedule(schedule["schedule_id"])
        assert fetched is not None
        assert fetched["active"] is True

    def test_list_with_tenant_filter(self):
        eng = _eng()
        eng.create_schedule("summary", "weekly", "t1")
        eng.create_schedule("summary", "daily", "t2")
        assert len(eng.list_schedules("t1")) == 1
        assert len(eng.list_schedules()) == 2

    def test_toggle(self):
        eng = _eng()
        schedule = eng.create_schedule("summary", "weekly", "t1")
        toggled = eng.toggle_schedule(schedule["schedule_id"])
        assert toggled["active"] is False

    def test_toggle_missing_returns_none(self):
        assert _eng().toggle_schedule("nope") is None

    def test_delete(self):
        eng = _eng()
        schedule = eng.create_schedule("summary", "weekly", "t1")
        assert eng.delete_schedule(schedule["schedule_id"]) is True


class TestSubmissions:
    def test_create_gated_on_report(self):
        eng = _eng()
        report = eng.create_report("u1", "R")
        submission = eng.create_submission(report["report_id"], "FDA", "notes")
        assert submission is not None
        assert submission["authority"] == "FDA"

    def test_create_missing_report_returns_none(self):
        assert _eng().create_submission("nope", "FDA") is None

    def test_submit(self):
        eng = _eng()
        report = eng.create_report("u1", "R")
        submission = eng.create_submission(report["report_id"], "FDA")
        submitted = eng.submit(submission["submission_id"])
        assert submitted["status"] == "submitted"
        assert "submitted_at" in submitted

    def test_submit_missing_returns_none(self):
        assert _eng().submit("nope") is None

    def test_update_status(self):
        eng = _eng()
        report = eng.create_report("u1", "R")
        submission = eng.create_submission(report["report_id"], "FDA")
        updated = eng.update_submission_status(submission["submission_id"], "accepted")
        assert updated["status"] == "accepted"

    def test_update_status_missing_returns_none(self):
        assert _eng().update_submission_status("nope", "accepted") is None

    def test_list_with_report_filter(self):
        eng = _eng()
        report = eng.create_report("u1", "R")
        eng.create_submission(report["report_id"], "FDA")
        assert len(eng.list_submissions(report["report_id"])) == 1
        assert len(eng.list_submissions()) >= 1

    def test_get_submission(self):
        eng = _eng()
        report = eng.create_report("u1", "R")
        submission = eng.create_submission(report["report_id"], "FDA")
        assert eng.get_submission(submission["submission_id"]) is not None


class TestDashboard:
    def test_metrics_all(self):
        eng = _eng()
        eng.create_report("u1", "A")
        metrics = eng.dashboard_metrics()
        assert metrics["total_reports"] >= 1

    def test_metrics_tenant_filter(self):
        eng = _eng()
        eng.generate_report("summary", tenant_id="t1")
        metrics = eng.dashboard_metrics(tenant_id="t1")
        assert metrics["tenant_id"] == "t1"
