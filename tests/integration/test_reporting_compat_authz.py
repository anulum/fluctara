# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reporting Compat Cross-Tenant Authorisation Tests
"""Two-token authorisation tests for /api/v3/reporting/*.

Reports, schedules and submissions are each bound to their creating account
via side owner maps. These tests confirm that a second account
(`intruder_bob`) cannot read, list, expire, toggle, run, submit, update or
count another account's (`owner_alice`) reporting artefacts, and cannot
attach a submission to a report it does not own.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.reportingcompat as rep_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def reset_state() -> None:
    rep_module._reports.clear()
    rep_module._schedules.clear()
    rep_module._submissions.clear()
    rep_module._report_owner.clear()
    rep_module._schedule_owner.clear()
    rep_module._submission_owner.clear()


def _auth(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


ALICE = _auth("owner_alice")
BOB = _auth("intruder_bob")


def _report(client: TestClient, headers: dict[str, str], tenant: str = "t1") -> str:
    r = client.post(
        "/api/v3/reporting/reports",
        json={"report_type": "compliance_gdpr", "title": "R", "tenant_id": tenant},
        headers=headers,
    )
    rid: str = r.json()["report_id"]
    return rid


def _schedule(client: TestClient, headers: dict[str, str]) -> str:
    r = client.post(
        "/api/v3/reporting/schedules",
        json={"template_key": "gdpr_monthly", "frequency": "monthly"},
        headers=headers,
    )
    sid: str = r.json()["schedule_id"]
    return sid


def _submission(client: TestClient, headers: dict[str, str], report_id: str) -> str:
    r = client.post(
        "/api/v3/reporting/submissions",
        json={"report_id": report_id, "authority": "ICO"},
        headers=headers,
    )
    sid: str = r.json()["submission_id"]
    return sid


class TestReportOwnership:
    def test_bob_cannot_read_alice_report(self, client: TestClient) -> None:
        rid = _report(client, ALICE)
        assert client.get(f"/api/v3/reporting/reports/{rid}", headers=BOB).status_code == 404
        assert client.get(f"/api/v3/reporting/reports/{rid}", headers=ALICE).status_code == 200

    def test_bob_cannot_expire_alice_report(self, client: TestClient) -> None:
        rid = _report(client, ALICE)
        expire = client.post(f"/api/v3/reporting/reports/{rid}/expire", headers=BOB)
        assert expire.status_code == 404
        # Report survives, still the owner's request record.
        owner_view = client.get(f"/api/v3/reporting/reports/{rid}", headers=ALICE).json()
        assert owner_view["status"] == "requested"

    def test_list_reports_scoped_to_owner(self, client: TestClient) -> None:
        _report(client, ALICE)
        _report(client, ALICE)
        _report(client, BOB)
        assert client.get("/api/v3/reporting/reports", headers=ALICE).json()["count"] == 2
        assert client.get("/api/v3/reporting/reports", headers=BOB).json()["count"] == 1


class TestScheduleOwnership:
    def test_bob_cannot_read_alice_schedule(self, client: TestClient) -> None:
        sid = _schedule(client, ALICE)
        assert client.get(f"/api/v3/reporting/schedules/{sid}", headers=BOB).status_code == 404

    def test_bob_cannot_toggle_alice_schedule(self, client: TestClient) -> None:
        sid = _schedule(client, ALICE)
        toggle = client.post(f"/api/v3/reporting/schedules/{sid}/toggle", headers=BOB)
        assert toggle.status_code == 404
        # Still enabled for the owner.
        owner_view = client.get(f"/api/v3/reporting/schedules/{sid}", headers=ALICE).json()
        assert owner_view["enabled"] is True

    def test_bob_cannot_run_alice_schedule(self, client: TestClient) -> None:
        sid = _schedule(client, ALICE)
        # Unknown-or-unowned keeps the 400 "cannot run" shape.
        assert client.post(f"/api/v3/reporting/schedules/{sid}/run", headers=BOB).status_code == 400

    def test_list_schedules_scoped_to_owner(self, client: TestClient) -> None:
        _schedule(client, ALICE)
        _schedule(client, BOB)
        assert client.get("/api/v3/reporting/schedules", headers=ALICE).json()["count"] == 1
        assert client.get("/api/v3/reporting/schedules", headers=BOB).json()["count"] == 1


class TestSubmissionOwnership:
    def test_bob_cannot_read_alice_submission(self, client: TestClient) -> None:
        rid = _report(client, ALICE)
        sub = _submission(client, ALICE, rid)
        assert client.get(f"/api/v3/reporting/submissions/{sub}", headers=BOB).status_code == 404

    def test_bob_cannot_submit_alice_submission(self, client: TestClient) -> None:
        rid = _report(client, ALICE)
        sub = _submission(client, ALICE, rid)
        # Unknown-or-unowned keeps the 400 "cannot submit" shape.
        submit = client.post(f"/api/v3/reporting/submissions/{sub}/submit", headers=BOB)
        assert submit.status_code == 400
        owner_view = client.get(f"/api/v3/reporting/submissions/{sub}", headers=ALICE).json()
        assert owner_view["status"] == "draft"

    def test_bob_cannot_update_alice_submission(self, client: TestClient) -> None:
        rid = _report(client, ALICE)
        sub = _submission(client, ALICE, rid)
        r = client.put(
            f"/api/v3/reporting/submissions/{sub}/status",
            json={"status": "rejected", "notes": "sabotage"},
            headers=BOB,
        )
        assert r.status_code == 404
        owner_view = client.get(f"/api/v3/reporting/submissions/{sub}", headers=ALICE).json()
        assert owner_view["status"] == "draft"
        assert owner_view["notes"] == ""

    def test_bob_cannot_attach_submission_to_alice_report(self, client: TestClient) -> None:
        rid = _report(client, ALICE)
        r = client.post(
            "/api/v3/reporting/submissions",
            json={"report_id": rid, "authority": "ICO"},
            headers=BOB,
        )
        assert r.status_code == 404

    def test_list_submissions_scoped_to_owner(self, client: TestClient) -> None:
        alice_rid = _report(client, ALICE)
        _submission(client, ALICE, alice_rid)
        bob_rid = _report(client, BOB)
        _submission(client, BOB, bob_rid)
        assert client.get("/api/v3/reporting/submissions", headers=ALICE).json()["count"] == 1
        assert client.get("/api/v3/reporting/submissions", headers=BOB).json()["count"] == 1


class TestAggregateScoping:
    def test_dashboard_scoped_to_owner(self, client: TestClient) -> None:
        _report(client, ALICE)
        _report(client, ALICE)
        _report(client, BOB)
        alice_dash = client.get("/api/v3/reporting/dashboard", headers=ALICE).json()
        bob_dash = client.get("/api/v3/reporting/dashboard", headers=BOB).json()
        assert alice_dash["total_reports"] == 2
        assert bob_dash["total_reports"] == 1

    def test_status_scoped_to_owner(self, client: TestClient) -> None:
        rid = _report(client, ALICE)
        _schedule(client, ALICE)
        _submission(client, ALICE, rid)
        _report(client, BOB)
        alice_status = client.get("/api/v3/reporting/status", headers=ALICE).json()
        bob_status = client.get("/api/v3/reporting/status", headers=BOB).json()
        assert alice_status["total_reports"] == 1
        assert alice_status["total_schedules"] == 1
        assert alice_status["total_submissions"] == 1
        assert bob_status["total_reports"] == 1
        assert bob_status["total_schedules"] == 0
        assert bob_status["total_submissions"] == 0


class TestReferenceRoutesRequireIdentity:
    """The compliance-check runner/scorer and the template catalogue/lookup
    answered any caller. Each now requires identity; a token-less call is refused
    401 (the authenticated 200 paths are covered by the routes suite)."""

    CASES = [
        ("post", "/api/v3/reporting/checks/run?template_key=x"),
        ("get", "/api/v3/reporting/checks/score"),
        ("get", "/api/v3/reporting/templates"),
        ("get", "/api/v3/reporting/templates/some-key"),
    ]

    @pytest.mark.parametrize(("method", "path"), CASES)
    def test_anonymous_is_401(self, client: TestClient, method: str, path: str) -> None:
        kwargs: dict[str, Any] = {"json": {}} if method == "post" else {}
        assert client.request(method.upper(), path, **kwargs).status_code == 401
