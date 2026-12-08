# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reporting Compat Routes Tests
"""Integration tests for the 20 /api/v3/reporting/* compat routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.reportingcompat as rep_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    rep_module._reports.clear()
    rep_module._schedules.clear()
    rep_module._submissions.clear()
    rep_module._report_owner.clear()
    rep_module._schedule_owner.clear()
    rep_module._submission_owner.clear()


class TestStatusAndReports:
    def test_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/reporting/status")
        body = r.json()
        assert body["service"] == "reporting-compliance"
        assert "gdpr_monthly" in body["templates"]

    def test_generate_report(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/reporting/reports",
            json={
                "report_type": "compliance_gdpr",
                "title": "March GDPR",
                "template_key": "gdpr_monthly",
                "created_by": "admin",
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["report_type"] == "compliance_gdpr"
        assert len(body["checks"]) > 0

    def test_generate_report_no_template(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/reporting/reports",
            json={"report_type": "usage_summary", "title": "March Usage"},
        )
        assert r.json()["checks"] == []

    def test_generate_invalid_type(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/reporting/reports",
            json={"report_type": "BOGUS", "title": "X"},
        )
        assert r.status_code == 400
        assert r.json()["detail"] == "Invalid report type"
        assert "BOGUS" not in r.json()["detail"]

        bad_template = client.post(
            "/api/v3/reporting/reports",
            json={
                "report_type": "compliance_gdpr",
                "title": "X",
                "template_key": "unknown_template",
            },
        )
        assert bad_template.status_code == 400
        assert bad_template.json()["detail"] == "Invalid template key"
        assert "unknown_template" not in bad_template.json()["detail"]

        empty_template = client.post(
            "/api/v3/reporting/reports",
            json={"report_type": "compliance_gdpr", "title": "X", "template_key": ""},
        )
        assert empty_template.status_code == 400
        assert empty_template.json()["detail"] == "Invalid template key"

    def test_list_reports(self, client: TestClient) -> None:
        client.post(
            "/api/v3/reporting/reports",
            json={"report_type": "compliance_gdpr", "title": "A", "tenant_id": "t1"},
        )
        client.post(
            "/api/v3/reporting/reports",
            json={"report_type": "usage_summary", "title": "B", "tenant_id": "t2"},
        )
        r = client.get("/api/v3/reporting/reports")
        assert r.json()["count"] == 2

    def test_list_reports_filter_by_type(self, client: TestClient) -> None:
        client.post(
            "/api/v3/reporting/reports",
            json={"report_type": "compliance_gdpr", "title": "A"},
        )
        client.post(
            "/api/v3/reporting/reports",
            json={"report_type": "usage_summary", "title": "B"},
        )
        r = client.get("/api/v3/reporting/reports?report_type=compliance_gdpr")
        assert r.json()["count"] == 1

    def test_a_report_record_is_a_request_without_content(self, client: TestClient) -> None:
        """No document is compiled, so the record says requested and why it is empty."""
        created = client.post(
            "/api/v3/reporting/reports",
            json={"report_type": "compliance_gdpr", "title": "A"},
        ).json()
        assert created["status"] == "requested"
        assert created["content_status"] == "not_generated"
        assert "No compliance rule is evaluated" in created["content_reason"]
        assert client.get("/api/v3/reporting/reports?status=requested").json()["count"] == 1
        assert client.get("/api/v3/reporting/reports?status=generated").json()["count"] == 0

    def test_list_reports_filter_by_tenant(self, client: TestClient) -> None:
        client.post(
            "/api/v3/reporting/reports",
            json={"report_type": "compliance_gdpr", "title": "A", "tenant_id": "t1"},
        )
        client.post(
            "/api/v3/reporting/reports",
            json={"report_type": "compliance_gdpr", "title": "B", "tenant_id": "t2"},
        )
        r = client.get("/api/v3/reporting/reports?tenant_id=t1")
        assert r.json()["count"] == 1

    def test_list_reports_invalid_filters(self, client: TestClient) -> None:
        r = client.get("/api/v3/reporting/reports?report_type=BOGUS")
        assert r.status_code == 400
        assert r.json()["detail"] == "Invalid report type"
        r2 = client.get("/api/v3/reporting/reports?status=BOGUS")
        assert r2.status_code == 400
        assert r2.json()["detail"] == "Invalid report status"
        r3 = client.get("/api/v3/reporting/reports?status=")
        assert r3.status_code == 400
        assert r3.json()["detail"] == "Invalid report status"
        r4 = client.get("/api/v3/reporting/reports?report_type=")
        assert r4.status_code == 400
        assert r4.json()["detail"] == "Invalid report type"

    def test_get_report(self, client: TestClient) -> None:
        gen = client.post(
            "/api/v3/reporting/reports",
            json={"report_type": "compliance_gdpr", "title": "A"},
        )
        rpt_id = gen.json()["report_id"]
        r = client.get(f"/api/v3/reporting/reports/{rpt_id}")
        assert r.json()["report_id"] == rpt_id

    def test_get_report_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/reporting/reports/nonexistent")
        assert r.status_code == 404

    def test_expire_report(self, client: TestClient) -> None:
        gen = client.post(
            "/api/v3/reporting/reports",
            json={"report_type": "compliance_gdpr", "title": "A"},
        )
        rpt_id = gen.json()["report_id"]
        r = client.post(f"/api/v3/reporting/reports/{rpt_id}/expire")
        assert r.json()["status"] == "expired"

    def test_expire_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/reporting/reports/nonexistent/expire")
        assert r.status_code == 404


class TestComplianceChecks:
    def test_run_checks_lists_them_as_not_evaluated(self, client: TestClient) -> None:
        """The template names the checks; nothing evaluates them, so none passes."""
        r = client.post("/api/v3/reporting/checks/run?template_key=gdpr_monthly")
        body = r.json()
        assert body["count"] > 0
        assert all(c["status"] == "not_evaluated" for c in body["checks"])
        assert all("reason" in c for c in body["checks"])
        assert body["evaluated"] is False

    def test_run_checks_unknown_template(self, client: TestClient) -> None:
        r = client.post("/api/v3/reporting/checks/run?template_key=BOGUS")
        assert r.status_code == 404

    def test_compliance_score_is_refused(self, client: TestClient) -> None:
        """A score would be an invented regulatory claim, so the route refuses."""
        r = client.get("/api/v3/reporting/checks/score?template_key=gdpr_monthly")
        assert r.status_code == 501
        assert "No compliance rule is evaluated" in r.json()["detail"]

    def test_compliance_score_unknown_template(self, client: TestClient) -> None:
        r = client.get("/api/v3/reporting/checks/score?template_key=BOGUS")
        assert r.status_code == 404

    def test_overall_compliance_score_is_refused(self, client: TestClient) -> None:
        """There is no overall score either."""
        assert client.get("/api/v3/reporting/checks/score").status_code == 501


class TestSchedules:
    def test_create_schedule(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/reporting/schedules",
            json={"template_key": "gdpr_monthly", "frequency": "monthly"},
        )
        assert r.status_code == 200
        assert r.json()["enabled"] is True

    def test_create_schedule_invalid_template(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/reporting/schedules",
            json={"template_key": "BOGUS", "frequency": "monthly"},
        )
        assert r.status_code == 400

    def test_create_schedule_invalid_frequency(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/reporting/schedules",
            json={"template_key": "gdpr_monthly", "frequency": "BOGUS"},
        )
        assert r.status_code == 400
        assert r.json()["detail"] == "Invalid frequency"
        assert "BOGUS" not in r.json()["detail"]

    def test_list_schedules(self, client: TestClient) -> None:
        client.post(
            "/api/v3/reporting/schedules",
            json={"template_key": "gdpr_monthly", "frequency": "monthly"},
        )
        r = client.get("/api/v3/reporting/schedules")
        assert r.json()["count"] == 1

    def test_list_schedules_enabled_only(self, client: TestClient) -> None:
        client.post(
            "/api/v3/reporting/schedules",
            json={"template_key": "gdpr_monthly", "frequency": "monthly"},
        )
        r = client.get("/api/v3/reporting/schedules?enabled_only=true")
        assert r.json()["count"] == 1

    def test_get_schedule(self, client: TestClient) -> None:
        gen = client.post(
            "/api/v3/reporting/schedules",
            json={"template_key": "gdpr_monthly", "frequency": "monthly"},
        )
        sid = gen.json()["schedule_id"]
        r = client.get(f"/api/v3/reporting/schedules/{sid}")
        assert r.json()["schedule_id"] == sid

    def test_get_schedule_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/reporting/schedules/nonexistent")
        assert r.status_code == 404

    def test_toggle_schedule(self, client: TestClient) -> None:
        gen = client.post(
            "/api/v3/reporting/schedules",
            json={"template_key": "gdpr_monthly", "frequency": "monthly"},
        )
        sid = gen.json()["schedule_id"]
        r = client.post(f"/api/v3/reporting/schedules/{sid}/toggle")
        assert r.json()["enabled"] is False
        r2 = client.post(f"/api/v3/reporting/schedules/{sid}/toggle")
        assert r2.json()["enabled"] is True

    def test_toggle_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/reporting/schedules/nonexistent/toggle")
        assert r.status_code == 404

    def test_run_schedule(self, client: TestClient) -> None:
        gen = client.post(
            "/api/v3/reporting/schedules",
            json={"template_key": "gdpr_monthly", "frequency": "monthly"},
        )
        sid = gen.json()["schedule_id"]
        r = client.post(f"/api/v3/reporting/schedules/{sid}/run")
        assert r.status_code == 200
        assert r.json()["report_type"] == "compliance_gdpr"

    def test_run_schedule_disabled(self, client: TestClient) -> None:
        gen = client.post(
            "/api/v3/reporting/schedules",
            json={"template_key": "gdpr_monthly", "frequency": "monthly"},
        )
        sid = gen.json()["schedule_id"]
        client.post(f"/api/v3/reporting/schedules/{sid}/toggle")  # disable
        r = client.post(f"/api/v3/reporting/schedules/{sid}/run")
        assert r.status_code == 400

    def test_run_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/reporting/schedules/nonexistent/run")
        assert r.status_code == 400

    def test_run_schedule_template_vanished(self, client: TestClient) -> None:
        """Covers the 'template vanished' branch by patching _TEMPLATES."""
        gen = client.post(
            "/api/v3/reporting/schedules",
            json={"template_key": "gdpr_monthly", "frequency": "monthly"},
        )
        sid = gen.json()["schedule_id"]
        # Corrupt the schedule's template_key to something that won't match
        rep_module._schedules[sid]["template_key"] = "never_existed"
        r = client.post(f"/api/v3/reporting/schedules/{sid}/run")
        assert r.status_code == 400


class TestSubmissions:
    def _create_report(self, client: TestClient) -> str:
        r = client.post(
            "/api/v3/reporting/reports",
            json={"report_type": "compliance_gdpr", "title": "T"},
        )
        rpt_id: str = r.json()["report_id"]
        return rpt_id

    def test_create_submission(self, client: TestClient) -> None:
        rid = self._create_report(client)
        r = client.post(
            "/api/v3/reporting/submissions",
            json={"report_id": rid, "authority": "ICO", "deadline": "2026-05-01"},
        )
        assert r.status_code == 200
        assert r.json()["status"] == "draft"

    def test_create_submission_unknown_report(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/reporting/submissions",
            json={"report_id": "nonexistent", "authority": "ICO"},
        )
        assert r.status_code == 404

        rid = self._create_report(client)
        assert client.post(f"/api/v3/reporting/reports/{rid}/expire").status_code == 200
        expired = client.post(
            "/api/v3/reporting/submissions",
            json={"report_id": rid, "authority": "ICO"},
        )
        assert expired.status_code == 400
        assert expired.json()["detail"] == "Cannot create submission for expired report"

    def test_list_submissions(self, client: TestClient) -> None:
        rid = self._create_report(client)
        client.post(
            "/api/v3/reporting/submissions",
            json={"report_id": rid, "authority": "ICO"},
        )
        r = client.get("/api/v3/reporting/submissions")
        assert r.json()["count"] == 1

    def test_list_submissions_filter_by_status(self, client: TestClient) -> None:
        rid = self._create_report(client)
        client.post(
            "/api/v3/reporting/submissions",
            json={"report_id": rid, "authority": "ICO"},
        )
        r = client.get("/api/v3/reporting/submissions?status=draft")
        assert r.json()["count"] == 1

    def test_list_submissions_filter_by_report(self, client: TestClient) -> None:
        rid = self._create_report(client)
        client.post(
            "/api/v3/reporting/submissions",
            json={"report_id": rid, "authority": "ICO"},
        )
        r = client.get(f"/api/v3/reporting/submissions?report_id={rid}")
        assert r.json()["count"] == 1

    def test_list_submissions_invalid_status(self, client: TestClient) -> None:
        r = client.get("/api/v3/reporting/submissions?status=BOGUS")
        assert r.status_code == 400
        assert r.json()["detail"] == "Invalid submission status"
        assert "BOGUS" not in r.json()["detail"]
        empty = client.get("/api/v3/reporting/submissions?status=")
        assert empty.status_code == 400
        assert empty.json()["detail"] == "Invalid submission status"

    def test_get_submission(self, client: TestClient) -> None:
        rid = self._create_report(client)
        gen = client.post(
            "/api/v3/reporting/submissions",
            json={"report_id": rid, "authority": "ICO"},
        )
        sid = gen.json()["submission_id"]
        r = client.get(f"/api/v3/reporting/submissions/{sid}")
        assert r.json()["submission_id"] == sid

    def test_get_submission_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/reporting/submissions/nonexistent")
        assert r.status_code == 404

    def test_submit_submission(self, client: TestClient) -> None:
        rid = self._create_report(client)
        gen = client.post(
            "/api/v3/reporting/submissions",
            json={"report_id": rid, "authority": "ICO"},
        )
        sid = gen.json()["submission_id"]
        r = client.post(f"/api/v3/reporting/submissions/{sid}/submit")
        assert r.json()["status"] == "submitted"

    def test_submit_twice_fails(self, client: TestClient) -> None:
        rid = self._create_report(client)
        gen = client.post(
            "/api/v3/reporting/submissions",
            json={"report_id": rid, "authority": "ICO"},
        )
        sid = gen.json()["submission_id"]
        client.post(f"/api/v3/reporting/submissions/{sid}/submit")
        r = client.post(f"/api/v3/reporting/submissions/{sid}/submit")
        assert r.status_code == 400

        rid_exp = self._create_report(client)
        sub_exp = client.post(
            "/api/v3/reporting/submissions",
            json={"report_id": rid_exp, "authority": "ICO"},
        ).json()["submission_id"]
        assert client.post(f"/api/v3/reporting/reports/{rid_exp}/expire").status_code == 200
        res = client.post(f"/api/v3/reporting/submissions/{sub_exp}/submit")
        assert res.status_code == 400
        assert res.json()["detail"] == "Cannot submit (report missing or expired)"
        still_draft = client.get(f"/api/v3/reporting/submissions/{sub_exp}").json()
        assert still_draft["status"] == "draft"

    def test_submit_unknown(self, client: TestClient) -> None:
        r = client.post("/api/v3/reporting/submissions/nonexistent/submit")
        assert r.status_code == 400

    def test_update_submission_status(self, client: TestClient) -> None:
        rid = self._create_report(client)
        gen = client.post(
            "/api/v3/reporting/submissions",
            json={"report_id": rid, "authority": "ICO"},
        )
        sid = gen.json()["submission_id"]
        r = client.put(
            f"/api/v3/reporting/submissions/{sid}/status",
            json={"status": "accepted", "notes": "approved"},
        )
        assert r.json()["status"] == "accepted"

    def test_update_submission_status_unknown(self, client: TestClient) -> None:
        r = client.put(
            "/api/v3/reporting/submissions/nonexistent/status",
            json={"status": "accepted"},
        )
        assert r.status_code == 404

    def test_update_submission_status_invalid(self, client: TestClient) -> None:
        rid = self._create_report(client)
        gen = client.post(
            "/api/v3/reporting/submissions",
            json={"report_id": rid, "authority": "ICO"},
        )
        sid = gen.json()["submission_id"]
        r = client.put(
            f"/api/v3/reporting/submissions/{sid}/status",
            json={"status": "BOGUS"},
        )
        assert r.status_code == 400


class TestDashboardAndTemplates:
    def test_dashboard_empty(self, client: TestClient) -> None:
        r = client.get("/api/v3/reporting/dashboard")
        body = r.json()
        assert body["total_reports"] == 0
        assert body["total_submissions"] == 0

    def test_dashboard_with_tenant_filter(self, client: TestClient) -> None:
        r1 = client.post(
            "/api/v3/reporting/reports",
            json={"report_type": "compliance_gdpr", "title": "A", "tenant_id": "t1"},
        ).json()["report_id"]
        r2 = client.post(
            "/api/v3/reporting/reports",
            json={"report_type": "compliance_gdpr", "title": "B", "tenant_id": "t2"},
        ).json()["report_id"]
        sub1 = client.post(
            "/api/v3/reporting/submissions",
            json={"report_id": r1, "authority": "ICO"},
        ).json()["submission_id"]
        client.post(f"/api/v3/reporting/submissions/{sub1}/submit")
        client.post(
            "/api/v3/reporting/submissions",
            json={"report_id": r2, "authority": "CNIL"},
        )

        dash_t1 = client.get("/api/v3/reporting/dashboard?tenant_id=t1").json()
        assert dash_t1["total_reports"] == 1
        assert dash_t1["total_submissions"] == 1
        assert dash_t1["submissions_by_status"]["submitted"] == 1
        assert dash_t1["submissions_by_status"]["draft"] == 0

        dash_t2 = client.get("/api/v3/reporting/dashboard?tenant_id=t2").json()
        assert dash_t2["total_reports"] == 1
        assert dash_t2["total_submissions"] == 1
        assert dash_t2["submissions_by_status"]["draft"] == 1
        assert dash_t2["submissions_by_status"]["submitted"] == 0

        dash_all = client.get("/api/v3/reporting/dashboard").json()
        assert dash_all["total_reports"] == 2
        assert dash_all["total_submissions"] == 2

        alice_headers = {"Authorization": f"Bearer {create_token('erase_alice', _AUTH_SECRET)}"}
        bob_headers = {"Authorization": f"Bearer {create_token('erase_bob', _AUTH_SECRET)}"}
        alice_rid = client.post(
            "/api/v3/reporting/reports",
            json={"report_type": "compliance_gdpr", "title": "Alice report"},
            headers=alice_headers,
        ).json()["report_id"]
        assert (
            client.post(
                "/api/v3/reporting/schedules",
                json={"template_key": "gdpr_monthly", "frequency": "monthly"},
                headers=alice_headers,
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/v3/reporting/submissions",
                json={"report_id": alice_rid, "authority": "ICO"},
                headers=alice_headers,
            ).status_code
            == 200
        )
        bob_rid = client.post(
            "/api/v3/reporting/reports",
            json={"report_type": "compliance_gdpr", "title": "Bob report"},
            headers=bob_headers,
        ).json()["report_id"]
        assert (
            client.post(
                "/api/v3/reporting/schedules",
                json={"template_key": "gdpr_monthly", "frequency": "monthly"},
                headers=bob_headers,
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/api/v3/reporting/submissions",
                json={"report_id": bob_rid, "authority": "ICO"},
                headers=bob_headers,
            ).status_code
            == 200
        )
        rep_module._report_owner["rpt_dangling"] = "erase_alice"

        assert rep_module.erase_user_data("erase_alice") == 3
        assert "rpt_dangling" not in rep_module._report_owner
        alice_status = client.get("/api/v3/reporting/status", headers=alice_headers).json()
        assert (
            alice_status["total_reports"],
            alice_status["total_schedules"],
            alice_status["total_submissions"],
        ) == (0, 0, 0)
        bob_status = client.get("/api/v3/reporting/status", headers=bob_headers).json()
        assert (
            bob_status["total_reports"],
            bob_status["total_schedules"],
            bob_status["total_submissions"],
        ) == (1, 1, 1)
        assert rep_module.erase_user_data("erase_alice") == 0

    def test_list_templates(self, client: TestClient) -> None:
        r = client.get("/api/v3/reporting/templates")
        assert r.json()["count"] >= 3

    def test_get_template(self, client: TestClient) -> None:
        r = client.get("/api/v3/reporting/templates/gdpr_monthly")
        assert r.json()["key"] == "gdpr_monthly"

    def test_get_template_unknown(self, client: TestClient) -> None:
        r = client.get("/api/v3/reporting/templates/nonexistent")
        assert r.status_code == 404
