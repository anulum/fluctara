# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reporting Route Authorisation Tests
"""Cross-user authorisation for the /api/v1/reporting/* (ORM-backed) surface.

Before this suite the routes bound no caller identity and keyed every record off
a client-supplied ``tenant_id`` / bare id: any authenticated user could read
another account's report by id, enumerate a tenant's reports, read a submission's
private notes, and toggle or **delete** another account's compliance schedule.
These tests drive an owner (alice) and an outsider (bob) — each with their own
bearer token — and confirm the outsider is refused on every record exactly as if
the id were unknown (404, no existence oracle), that the ``tenant_id`` label can
never cross accounts, that a submission may only be created against a report the
caller owns, and that the list and dashboard aggregates are scoped to the caller.
The owner retains full use of their own records.

Runs against an isolated in-memory database (a dependency override) with a table
reset between tests, so its data neither sees nor pollutes the session-scoped DB.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _as(user_id: str) -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


def _report(client: TestClient, *, title: str = "Q3 audit", tenant: str = "acme") -> dict[str, Any]:
    r = client.post(
        "/api/v1/reporting/reports",
        json={"report_type": "compliance", "title": title, "tenant_id": tenant},
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def _schedule(client: TestClient, *, tenant: str = "acme") -> dict[str, Any]:
    r = client.post(
        "/api/v1/reporting/schedules",
        json={"report_type": "compliance", "frequency": "monthly", "tenant_id": tenant},
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


def _submission(
    client: TestClient, report_id: str, *, notes: str = "alice private"
) -> dict[str, Any]:
    r = client.post(
        "/api/v1/reporting/submissions",
        json={"report_id": report_id, "authority": "FDA", "notes": notes},
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


class TestReportConfinement:
    def test_outsider_cannot_read_report_and_foreign_is_missing(self) -> None:
        alice, bob = _as("alice"), _as("bob")
        rid = _report(alice)["report_id"]

        foreign = bob.get(f"/api/v1/reporting/reports/{rid}")
        missing = bob.get("/api/v1/reporting/reports/does-not-exist")
        assert foreign.status_code == 404
        # A foreign id is indistinguishable from a genuinely missing one.
        assert missing.status_code == 404
        assert foreign.json()["detail"] == missing.json()["detail"]

    def test_owner_can_read_own_report(self) -> None:
        alice = _as("alice")
        rid = _report(alice)["report_id"]
        got = alice.get(f"/api/v1/reporting/reports/{rid}")
        assert got.status_code == 200
        assert got.json()["title"] == "Q3 audit"

    def test_list_is_scoped_and_tenant_label_cannot_cross_accounts(self) -> None:
        alice, bob = _as("alice"), _as("bob")
        rid = _report(alice, tenant="acme")["report_id"]
        # Seed newer reports under another tenant label; filtering for acme with a
        # small limit must still surface alice's older acme report on SQLite.
        for idx in range(5):
            _report(alice, title=f"Other {idx}", tenant="globex")

        alice_ids = [
            r["report_id"] for r in alice.get("/api/v1/reporting/reports").json()["reports"]
        ]
        assert rid in alice_ids
        filtered = alice.get(
            "/api/v1/reporting/reports", params={"tenant_id": "acme", "limit": 2}
        ).json()["reports"]
        assert [r["report_id"] for r in filtered] == [rid]
        assert alice.get("/api/v1/reporting/reports", params={"limit": 0}).status_code == 422
        assert alice.get("/api/v1/reporting/reports", params={"limit": -1}).status_code == 422

        bob_ids = [r["report_id"] for r in bob.get("/api/v1/reporting/reports").json()["reports"]]
        assert rid not in bob_ids
        # Naming alice's tenant label does not surface her reports to bob.
        crossed = bob.get("/api/v1/reporting/reports?tenant_id=acme").json()["reports"]
        assert crossed == []


class TestScheduleConfinement:
    def test_outsider_cannot_read_toggle_or_delete_schedule(self) -> None:
        alice, bob = _as("alice"), _as("bob")
        sid = _schedule(alice)["schedule_id"]

        assert bob.get(f"/api/v1/reporting/schedules/{sid}").status_code == 404
        assert bob.patch(f"/api/v1/reporting/schedules/{sid}/toggle").status_code == 404
        assert bob.delete(f"/api/v1/reporting/schedules/{sid}").status_code == 404

        # alice's schedule survives untouched (still present, still active).
        still = alice.get(f"/api/v1/reporting/schedules/{sid}")
        assert still.status_code == 200
        assert still.json()["active"] is True

    def test_owner_can_toggle_and_delete_own_schedule(self) -> None:
        alice = _as("alice")
        sid = _schedule(alice)["schedule_id"]
        toggled = alice.patch(f"/api/v1/reporting/schedules/{sid}/toggle")
        assert toggled.status_code == 200
        assert toggled.json()["active"] is False
        assert alice.delete(f"/api/v1/reporting/schedules/{sid}").status_code == 200
        assert alice.get(f"/api/v1/reporting/schedules/{sid}").status_code == 404

    def test_schedule_list_is_scoped_and_tenant_filter_applies(self) -> None:
        alice, bob = _as("alice"), _as("bob")
        acme = _schedule(alice, tenant="acme")["schedule_id"]
        globex = _schedule(alice, tenant="globex")["schedule_id"]
        mine = [
            s["schedule_id"] for s in alice.get("/api/v1/reporting/schedules").json()["schedules"]
        ]
        assert set(mine) == {acme, globex}
        assert bob.get("/api/v1/reporting/schedules").json()["schedules"] == []
        filtered = alice.get("/api/v1/reporting/schedules", params={"tenant_id": "acme"}).json()[
            "schedules"
        ]
        assert [s["schedule_id"] for s in filtered] == [acme]


class TestTypesCatalogue:
    def test_types_catalogue_is_exact(self) -> None:
        alice = _as("alice")
        r = alice.get("/api/v1/reporting/types")
        assert r.status_code == 200
        assert r.json() == {"types": ["summary", "compliance", "clinical", "operational"]}


class TestSubmissionConfinement:
    def test_outsider_cannot_read_submit_or_update_submission(self) -> None:
        alice, bob = _as("alice"), _as("bob")
        rid = _report(alice)["report_id"]
        sub_id = _submission(alice, rid)["submission_id"]

        assert bob.get(f"/api/v1/reporting/submissions/{sub_id}").status_code == 404
        assert bob.post(f"/api/v1/reporting/submissions/{sub_id}/submit").status_code == 404
        assert (
            bob.patch(f"/api/v1/reporting/submissions/{sub_id}/status?status=rejected").status_code
            == 404
        )

    def test_outsider_cannot_attach_submission_to_foreign_report(self) -> None:
        alice, bob = _as("alice"), _as("bob")
        rid = _report(alice)["report_id"]
        # bob owns no report with this id → same 404 a missing report gives.
        r = bob.post(
            "/api/v1/reporting/submissions",
            json={"report_id": rid, "authority": "FDA"},
        )
        assert r.status_code == 404

    def test_submission_list_is_scoped_to_caller(self) -> None:
        alice, bob = _as("alice"), _as("bob")
        rid = _report(alice)["report_id"]
        sub_id = _submission(alice, rid)["submission_id"]

        alice_subs = [
            s["submission_id"]
            for s in alice.get("/api/v1/reporting/submissions").json()["submissions"]
        ]
        assert sub_id in alice_subs
        bob_subs = bob.get("/api/v1/reporting/submissions").json()["submissions"]
        assert bob_subs == []

    def test_owner_can_submit_and_update_own_submission(self) -> None:
        alice = _as("alice")
        rid = _report(alice)["report_id"]
        sub_id = _submission(alice, rid)["submission_id"]
        assert alice.post(f"/api/v1/reporting/submissions/{sub_id}/submit").status_code == 200
        updated = alice.patch(f"/api/v1/reporting/submissions/{sub_id}/status?status=accepted")
        assert updated.status_code == 200
        assert updated.json()["status"] == "accepted"
        assert alice.get(f"/api/v1/reporting/submissions/{sub_id}").status_code == 200


class TestDashboardScoping:
    def test_dashboard_counts_only_callers_reports(self) -> None:
        alice, bob = _as("alice"), _as("bob")
        _report(alice)
        assert alice.get("/api/v1/reporting/dashboard").json()["total_reports"] >= 1
        assert bob.get("/api/v1/reporting/dashboard").json()["total_reports"] == 0


class TestUnauthenticated:
    def test_no_token_is_rejected(self) -> None:
        anon = TestClient(_app)
        assert anon.get("/api/v1/reporting/reports").status_code == 401
        assert (
            anon.post("/api/v1/reporting/reports", json={"report_type": "compliance"}).status_code
            == 401
        )
