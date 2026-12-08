# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Reporting ORM
"""Tests for the persistence-backed report store.

Covers report CRUD with the owner-scoped get/update/delete (a foreign owner is
indistinguishable from a missing id), the available type list, ad-hoc report
generation owned to the caller (not the client tenant label), schedule CRUD with
the owner-scoped toggle/delete and the within-owner tenant filter, submission
creation gated on the caller owning the target report, submit and status updates
with their owner checks, owner-scoped submission listing with the report filter,
and dashboard metrics scoped to the caller. Uses the in-memory persistence
backend (db=None); no Rust path.
"""

from __future__ import annotations

from fluctara.reporting.orm_reports import ORMReportStore
from tests.unit._optional import must


def _eng() -> ORMReportStore:
    return ORMReportStore(db=None)


class TestReports:
    def test_create_and_get(self) -> None:
        eng = _eng()
        report = eng.create_report("u1", "Quarterly", "body", "compliance")
        fetched = eng.get_report(report["report_id"], "u1")
        assert fetched is not None
        assert fetched["title"] == "Quarterly"
        assert fetched["status"] == "draft"

    def test_get_missing_returns_none(self) -> None:
        assert _eng().get_report("nope", "u1") is None

    def test_get_foreign_owner_returns_none(self) -> None:
        eng = _eng()
        report = eng.create_report("u1", "Quarterly")
        # A foreign owner is folded into the same None a missing id gives.
        assert eng.get_report(report["report_id"], "u2") is None

    def test_update_report(self) -> None:
        eng = _eng()
        report = eng.create_report("u1", "Draft")
        updated = eng.update_report(
            report["report_id"], "u1", status="final", user_id="u2", created_at="1999-01-01"
        )
        assert must(updated)["status"] == "final"
        assert must(updated)["user_id"] == "u1"
        assert must(updated)["created_at"] == report["created_at"]
        assert "updated_at" in must(updated)

    def test_update_missing_returns_none(self) -> None:
        assert _eng().update_report("nope", "u1", status="final") is None

    def test_update_foreign_owner_returns_none(self) -> None:
        eng = _eng()
        report = eng.create_report("u1", "Draft")
        assert eng.update_report(report["report_id"], "u2", status="final") is None
        # The report was not mutated by the foreign attempt.
        assert must(eng.get_report(report["report_id"], "u1"))["status"] == "draft"

    def test_delete_report(self) -> None:
        eng = _eng()
        report = eng.create_report("u1", "Temp")
        assert eng.delete_report(report["report_id"], "u1") is True
        assert eng.get_report(report["report_id"], "u1") is None

    def test_delete_foreign_owner_returns_false(self) -> None:
        eng = _eng()
        report = eng.create_report("u1", "Temp")
        assert eng.delete_report(report["report_id"], "u2") is False
        # Untouched — the owner still has it.
        assert eng.get_report(report["report_id"], "u1") is not None

    def test_list_reports(self) -> None:
        eng = _eng()
        eng.create_report("u1", "A")
        eng.create_report("u1", "B")
        assert len(eng.list_reports("u1")) == 2

    def test_list_reports_scoped_to_owner(self) -> None:
        eng = _eng()
        eng.create_report("u1", "A")
        eng.create_report("u2", "B")
        assert len(eng.list_reports("u1")) == 1
        assert len(eng.list_reports("u2")) == 1

    def test_list_reports_tenant_filter_within_owner(self) -> None:
        eng = _eng()
        for _ in range(5):
            eng.request_report("summary", tenant_id="t2", owner="u1")
        target = eng.request_report("summary", tenant_id="t1", owner="u1")
        # Filter by tenant_id before applying limit so other labels cannot hide matches.
        filtered = eng.list_reports("u1", limit=2, tenant_id="t1")
        assert [r["report_id"] for r in filtered] == [target["report_id"]]
        assert len(eng.list_reports("u1")) == 6

    def test_available_types(self) -> None:
        assert "summary" in _eng().available_types()

    def test_request_with_defaults_carries_no_content(self) -> None:
        """A request is recorded as a request; no document is compiled here."""
        report = _eng().request_report("operational", owner="u1")
        assert report["title"] == "operational report"
        assert report["status"] == "requested"
        assert report["content_status"] == "not_generated"
        assert "no document is compiled" in report["content_reason"].lower()

    def test_request_with_tenant_and_title(self) -> None:
        """The title and tenant label are kept on the record."""
        report = _eng().request_report("clinical", title="Q1", tenant_id="t1", owner="u1")
        assert report["title"] == "Q1"
        assert report["tenant_id"] == "t1"

    def test_request_owns_to_caller_not_tenant(self) -> None:
        # tenant_id is only a label; ownership is the caller, so a party naming
        # that tenant string does not gain read access.
        eng = _eng()
        report = eng.request_report("summary", tenant_id="acme", owner="u1")
        assert eng.get_report(report["report_id"], "u1") is not None
        assert eng.get_report(report["report_id"], "acme") is None


class TestSchedules:
    def test_create_and_get(self) -> None:
        eng = _eng()
        schedule = eng.create_schedule("summary", "weekly", "t1", "u1")
        fetched = eng.get_schedule(schedule["schedule_id"], "u1")
        assert fetched is not None
        assert fetched["active"] is True

    def test_get_foreign_owner_returns_none(self) -> None:
        eng = _eng()
        schedule = eng.create_schedule("summary", "weekly", "t1", "u1")
        assert eng.get_schedule(schedule["schedule_id"], "u2") is None

    def test_list_scoped_to_owner_with_tenant_filter(self) -> None:
        eng = _eng()
        for _ in range(105):
            eng.create_schedule("summary", "daily", "t2", "u1")
        eng.create_schedule("summary", "weekly", "t1", "u1")
        eng.create_schedule("summary", "daily", "t1", "u2")  # other owner, same tenant label
        # Exceeding 100 rows under t2 must not truncate t1 schedules.
        assert len(eng.list_schedules("u1", tenant_id="t1")) == 1
        assert len(eng.list_schedules("u1")) == 106

    def test_toggle(self) -> None:
        eng = _eng()
        schedule = eng.create_schedule("summary", "weekly", "t1", "u1")
        toggled = eng.toggle_schedule(schedule["schedule_id"], "u1")
        assert must(toggled)["active"] is False

    def test_toggle_missing_returns_none(self) -> None:
        assert _eng().toggle_schedule("nope", "u1") is None

    def test_toggle_foreign_owner_returns_none(self) -> None:
        eng = _eng()
        schedule = eng.create_schedule("summary", "weekly", "t1", "u1")
        assert eng.toggle_schedule(schedule["schedule_id"], "u2") is None
        # Not toggled by the foreign attempt.
        assert must(eng.get_schedule(schedule["schedule_id"], "u1"))["active"] is True

    def test_delete(self) -> None:
        eng = _eng()
        schedule = eng.create_schedule("summary", "weekly", "t1", "u1")
        assert eng.delete_schedule(schedule["schedule_id"], "u1") is True

    def test_delete_foreign_owner_returns_false(self) -> None:
        eng = _eng()
        schedule = eng.create_schedule("summary", "weekly", "t1", "u1")
        assert eng.delete_schedule(schedule["schedule_id"], "u2") is False
        assert eng.get_schedule(schedule["schedule_id"], "u1") is not None


class TestSubmissions:
    def test_create_gated_on_report(self) -> None:
        eng = _eng()
        report = eng.create_report("u1", "R")
        submission = eng.create_submission(report["report_id"], "FDA", "notes", owner="u1")
        assert submission is not None
        assert submission["authority"] == "FDA"

    def test_create_missing_report_returns_none(self) -> None:
        assert _eng().create_submission("nope", "FDA", owner="u1") is None

    def test_create_foreign_report_returns_none(self) -> None:
        # A caller cannot attach a submission to another account's report.
        eng = _eng()
        report = eng.create_report("u1", "R")
        assert eng.create_submission(report["report_id"], "FDA", owner="u2") is None

    def test_submit(self) -> None:
        eng = _eng()
        report = eng.create_report("u1", "R")
        submission = eng.create_submission(report["report_id"], "FDA", owner="u1")
        submitted = eng.submit(must(submission)["submission_id"], "u1")
        assert must(submitted)["status"] == "submitted"
        assert "submitted_at" in must(submitted)

    def test_submit_missing_returns_none(self) -> None:
        assert _eng().submit("nope", "u1") is None

    def test_submit_foreign_owner_returns_none(self) -> None:
        eng = _eng()
        report = eng.create_report("u1", "R")
        submission = eng.create_submission(report["report_id"], "FDA", owner="u1")
        assert eng.submit(must(submission)["submission_id"], "u2") is None

    def test_update_status(self) -> None:
        eng = _eng()
        report = eng.create_report("u1", "R")
        submission = eng.create_submission(report["report_id"], "FDA", owner="u1")
        updated = eng.update_submission_status(must(submission)["submission_id"], "accepted", "u1")
        assert must(updated)["status"] == "accepted"

    def test_update_status_missing_returns_none(self) -> None:
        assert _eng().update_submission_status("nope", "accepted", "u1") is None

    def test_update_status_foreign_owner_returns_none(self) -> None:
        eng = _eng()
        report = eng.create_report("u1", "R")
        submission = eng.create_submission(report["report_id"], "FDA", owner="u1")
        assert (
            eng.update_submission_status(must(submission)["submission_id"], "accepted", "u2")
            is None
        )

    def test_list_with_report_filter(self) -> None:
        eng = _eng()
        other = eng.create_report("u1", "Other")
        report = eng.create_report("u1", "R")
        for _ in range(205):
            eng.create_submission(other["report_id"], "EMA", owner="u1")
        eng.create_submission(report["report_id"], "FDA", owner="u1")
        # Exceeding 200 submissions on another report must not hide matches for report_id.
        assert len(eng.list_submissions("u1", report["report_id"])) == 1
        assert len(eng.list_submissions("u1")) == 206

    def test_list_scoped_to_owner(self) -> None:
        eng = _eng()
        r1 = eng.create_report("u1", "R1")
        r2 = eng.create_report("u2", "R2")
        eng.create_submission(r1["report_id"], "FDA", owner="u1")
        eng.create_submission(r2["report_id"], "EMA", owner="u2")
        assert len(eng.list_submissions("u1")) == 1
        assert len(eng.list_submissions("u2")) == 1

    def test_get_submission(self) -> None:
        """Owner-scoped readback retains the created submission and its report and authority."""
        eng = _eng()
        report = eng.create_report("u1", "R")
        submission = eng.create_submission(report["report_id"], "FDA", owner="u1")
        fetched = eng.get_submission(must(submission)["submission_id"], "u1")
        assert fetched == submission
        assert must(fetched)["report_id"] == report["report_id"]
        assert must(fetched)["authority"] == "FDA"
        assert must(fetched)["status"] == "draft"

    def test_get_submission_foreign_owner_returns_none(self) -> None:
        eng = _eng()
        report = eng.create_report("u1", "R")
        submission = eng.create_submission(report["report_id"], "FDA", owner="u1")
        assert eng.get_submission(must(submission)["submission_id"], "u2") is None


class TestDashboard:
    def test_metrics_all(self) -> None:
        eng = _eng()
        eng.create_report("u1", "A")
        metrics = eng.dashboard_metrics("u1")
        assert metrics["total_reports"] >= 1

    def test_metrics_scoped_to_owner(self) -> None:
        eng = _eng()
        eng.create_report("u1", "A")
        eng.create_report("u2", "B")
        assert eng.dashboard_metrics("u1")["total_reports"] == 1

    def test_metrics_tenant_filter(self) -> None:
        eng = _eng()
        eng.request_report("summary", tenant_id="t1", owner="u1")
        metrics = eng.dashboard_metrics("u1", tenant_id="t1")
        assert metrics["tenant_id"] == "t1"
        assert metrics["total_reports"] == 1
