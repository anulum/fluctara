# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Validation Route Authorisation Tests
"""Two-token authorisation for the /api/v1/clinicalvalidation/* routes.

The whole surface originally had NO owner concept (the module imported no
``get_current_user_id`` and no route scoped to the caller), so any authenticated
account could list + read every study, read a study's participants and adverse
events, enrol into another's study, read a participant by id, record assessments
and adverse events against another's participant, and register/update/read any
study's compliance — reproduced with two real tokens in ``repro_r68.py``.

These tests drive two bearer tokens (``alice`` the investigator, ``bob`` an
outsider) and confirm the fix: a study is owned by its creator; participants and
adverse events are owned by the enrolling/reporting investigator; compliance is
bound to its registrant. A non-owner is refused identically to a missing record
(404, no existence oracle), and a second account cannot clobber a registration.
The pure statistics/randomisation/instrument helpers are stateless shared
reference surfaces and are covered by the contract suite.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from fluctara.clinicalvalidation.orm_studies import ORMValidationStudyStore
from fluctara.db.engine import get_session, init_db, sqlite_url_for_path
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/clinicalvalidation"


def _client(db_url: str, user_id: str) -> TestClient:
    init_db(db_url)
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


def _as(user_id: str) -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(scope="module")
def db_url(tmp_path_factory: pytest.TempPathFactory) -> str:
    db_path = tmp_path_factory.mktemp("clinicalvalidation-authz") / "cv.sqlite"
    return sqlite_url_for_path(db_path)


@pytest.fixture(scope="module")
def alice(db_url: str) -> Iterator[TestClient]:
    c = _client(db_url, "alice")
    try:
        yield c
    finally:
        c.close()


@pytest.fixture(autouse=True)
def reset_state() -> None:
    db = get_session()
    try:
        db.query(GenericStore).filter(GenericStore.engine == "clinicalvalidation").delete()
        db.commit()
    finally:
        db.close()


def _make_study(caller: TestClient, title: str = "Alice RCT") -> str:
    r = caller.post(
        f"{_BASE}/studies/create",
        json={"title": title, "arms": [{"name": "a"}], "primary_endpoints": ["ep"]},
    )
    assert r.status_code == 200, r.text
    return str(r.json()["study_id"])


def _enrol(caller: TestClient, study_id: str) -> str:
    r = caller.post(f"{_BASE}/participants/enroll", json={"study_id": study_id})
    assert r.status_code == 200, r.text
    return str(r.json()["participant_id"])


class TestStudyOwnerConfinement:
    def test_outsider_cannot_read_a_foreign_study(self, alice: TestClient) -> None:
        sid = _make_study(alice)
        assert _as("bob").get(f"{_BASE}/studies/{sid}").status_code == 404

    def test_foreign_study_matches_a_genuinely_missing_one(self, alice: TestClient) -> None:
        sid = _make_study(alice)
        bob = _as("bob")
        foreign = bob.get(f"{_BASE}/studies/{sid}")
        missing = bob.get(f"{_BASE}/studies/does_not_exist")
        assert foreign.status_code == missing.status_code == 404
        assert foreign.json() == missing.json()

    def test_listing_is_scoped_to_the_caller(self, alice: TestClient) -> None:
        _make_study(alice, "Alice private RCT")
        titles = [s["title"] for s in _as("bob").get(f"{_BASE}/studies").json()["studies"]]
        assert titles == []

    def test_status_filter_stays_within_the_caller(self, alice: TestClient) -> None:
        _make_study(alice)
        # Seed 54 additional studies so total (55) exceeds the legacy 50-row cap.
        db = get_session()
        try:
            store = ORMValidationStudyStore(db=db)
            for i in range(54):
                store.create_study(f"Study {i}", "PI", user_id="alice")
        finally:
            db.close()
        # A draft study belongs to alice; bob's filtered listing is still empty.
        assert len(alice.get(f"{_BASE}/studies?status=draft").json()["studies"]) == 55
        assert _as("bob").get(f"{_BASE}/studies?status=draft").json()["studies"] == []

    def test_outsider_cannot_read_foreign_study_subresources(self, alice: TestClient) -> None:
        sid = _make_study(alice)
        _enrol(alice, sid)
        bob = _as("bob")
        assert bob.get(f"{_BASE}/studies/{sid}/analysis").status_code == 404
        assert bob.get(f"{_BASE}/studies/{sid}/participants").status_code == 404
        assert bob.get(f"{_BASE}/studies/{sid}/adverse-events").status_code == 404

    def test_outsider_cannot_enrol_into_a_foreign_study(self, alice: TestClient) -> None:
        sid = _make_study(alice)
        assert (
            _as("bob").post(f"{_BASE}/participants/enroll", json={"study_id": sid}).status_code
            == 404
        )
        # alice's roster is untouched — only her own enrolment (none yet).
        assert alice.get(f"{_BASE}/studies/{sid}/participants").json()["participants"] == []

    def test_owner_reads_and_drives_own_study(self, alice: TestClient) -> None:
        sid = _make_study(alice)
        pid = _enrol(alice, sid)
        # Enrol 105 participants in another study so the legacy 100-row cap would hide pid.
        other_sid = _make_study(alice, "Other RCT")
        db = get_session()
        try:
            store = ORMValidationStudyStore(db=db)
            for _ in range(105):
                store.enroll_participant(other_sid, "alice", arm="active")
        finally:
            db.close()
        assert alice.get(f"{_BASE}/studies/{sid}").json()["study_id"] == sid
        assert alice.get(f"{_BASE}/studies/{sid}/analysis").json()["analysis"] == "pending"
        roster = alice.get(f"{_BASE}/studies/{sid}/participants").json()["participants"]
        assert [p["participant_id"] for p in roster] == [pid]


class TestParticipantOwnerConfinement:
    def test_outsider_cannot_read_a_foreign_participant(self, alice: TestClient) -> None:
        sid = _make_study(alice)
        pid = _enrol(alice, sid)
        bob = _as("bob")
        foreign = bob.get(f"{_BASE}/participants/{pid}")
        missing = bob.get(f"{_BASE}/participants/does_not_exist")
        assert foreign.status_code == missing.status_code == 404
        assert foreign.json() == missing.json()

    def test_outsider_cannot_write_against_a_foreign_participant(self, alice: TestClient) -> None:
        sid = _make_study(alice)
        pid = _enrol(alice, sid)
        bob = _as("bob")
        assert (
            bob.post(
                f"{_BASE}/assessments/record",
                json={"participant_id": pid, "instrument_id": "phq9", "responses": [1, 2, 3]},
            ).status_code
            == 404
        )
        assert (
            bob.post(
                f"{_BASE}/adverse-events/report",
                json={"participant_id": pid, "description": "tamper", "severity": "severe"},
            ).status_code
            == 404
        )

    def test_an_unknown_or_missing_severity_is_422_with_the_accepted_values(
        self, alice: TestClient
    ) -> None:
        """Nothing is stored as a milder label: unknown and omitted severities are refused."""
        sid = _make_study(alice, "Severity RCT")
        pid = _enrol(alice, sid)
        report = f"{_BASE}/adverse-events/report"
        unknown = alice.post(
            report, json={"participant_id": pid, "description": "fall", "severity": "catastrophic"}
        )
        assert unknown.status_code == 422
        for label in ("mild", "moderate", "severe", "urgent_help_suggested"):
            assert label in unknown.text
        missing = alice.post(report, json={"participant_id": pid, "description": "fall"})
        assert missing.status_code == 422
        assert "severity" in missing.text
        assert alice.get(f"{_BASE}/studies/{sid}/adverse-events").json() == {"adverse_events": []}
        stored = alice.post(
            report,
            json={
                "participant_id": pid,
                "description": "fall",
                "severity": "urgent_help_suggested",
            },
        )
        assert stored.json()["severity"] == "urgent_help_suggested"

    def test_owner_reports_ae_linked_to_the_participants_study(self, alice: TestClient) -> None:
        sid = _make_study(alice)
        pid = _enrol(alice, sid)
        rec = alice.post(
            f"{_BASE}/adverse-events/report",
            json={"participant_id": pid, "description": "headache", "severity": "mild"},
        )
        assert rec.status_code == 200
        # Report 105 events in another study so the legacy 100-row cap would hide sid's AE.
        other_sid = _make_study(alice, "Other AE RCT")
        db = get_session()
        try:
            store = ORMValidationStudyStore(db=db)
            for i in range(105):
                store.report_adverse_event(
                    other_sid, f"other_{i}", "mild", "noise", user_id="alice"
                )
        finally:
            db.close()
        # The event is bound to the participant's real study, so it lists back.
        aes = alice.get(f"{_BASE}/studies/{sid}/adverse-events").json()["adverse_events"]
        assert [a["participant_id"] for a in aes] == [pid]
        assert aes[0]["study_id"] == sid

    def test_owner_records_assessment_for_own_participant(self, alice: TestClient) -> None:
        sid = _make_study(alice)
        pid = _enrol(alice, sid)
        rec = alice.post(
            f"{_BASE}/assessments/record",
            json={
                "participant_id": pid,
                "instrument_id": "PHQ-9",
                "responses": [3, 3, 3, 3, 0, 0, 0, 0, 0],
            },
        )
        assert rec.status_code == 200
        assert rec.json()["score"] == 12
        unfit = alice.post(
            f"{_BASE}/assessments/record",
            json={"participant_id": pid, "instrument_id": "PHQ-9", "responses": [3, 4, 5]},
        )
        assert unfit.status_code == 422
        assert unfit.json() == {"detail": "PHQ-9 needs 9 answers, got 3"}


class TestComplianceRegistrantConfinement:
    def test_second_account_cannot_clobber_a_registration(self, alice: TestClient) -> None:
        alice.post(f"{_BASE}/compliance/register", json={"study_id": "S1", "region": "US"})
        clobber = _as("bob").post(
            f"{_BASE}/compliance/register", json={"study_id": "S1", "region": "EU"}
        )
        assert clobber.status_code == 400

    def test_outsider_cannot_touch_a_foreign_studys_compliance(self, alice: TestClient) -> None:
        alice.post(f"{_BASE}/compliance/register", json={"study_id": "S2", "region": "US"})
        bob = _as("bob")
        assert (
            bob.post(
                f"{_BASE}/compliance/update",
                json={"study_id": "S2", "requirement": "irb", "status": "revoked"},
            ).status_code
            == 404
        )
        assert bob.get(f"{_BASE}/compliance/S2/report").status_code == 404
        assert bob.get(f"{_BASE}/compliance/S2/audit-trail").status_code == 404

    def test_registrant_updates_and_reads_own_compliance(self, alice: TestClient) -> None:
        alice.post(f"{_BASE}/compliance/register", json={"study_id": "S3", "region": "US"})
        upd = alice.post(
            f"{_BASE}/compliance/update",
            json={"study_id": "S3", "requirement": "irb", "status": "approved"},
        )
        assert upd.status_code == 200
        assert alice.get(f"{_BASE}/compliance/S3/report").status_code == 200
        assert alice.get(f"{_BASE}/compliance/S3/audit-trail").status_code == 200

    def test_re_register_by_same_owner_is_allowed(self, alice: TestClient) -> None:
        alice.post(f"{_BASE}/compliance/register", json={"study_id": "S4", "region": "US"})
        again = alice.post(f"{_BASE}/compliance/register", json={"study_id": "S4", "region": "EU"})
        assert again.status_code == 200


class TestDashboardAndAuth:
    def test_dashboard_is_scoped_to_the_caller(self, alice: TestClient) -> None:
        sid = _make_study(alice)
        _enrol(alice, sid)
        # Exceed all legacy 50/100 list caps to verify exact SQL counts.
        db = get_session()
        try:
            store = ORMValidationStudyStore(db=db)
            for i in range(54):
                store.create_study(f"Dash {i}", "PI", user_id="alice")
            for _ in range(105):
                store.enroll_participant(sid, "alice", arm="active")
            for i in range(106):
                store.report_adverse_event(sid, f"p_{i}", "mild", "desc", user_id="alice")
        finally:
            db.close()
        overview = alice.get(f"{_BASE}/dashboard/overview").json()
        assert overview["total_studies"] == 55
        assert overview["total_participants"] == 106
        assert overview["total_aes"] == 106
        assert _as("bob").get(f"{_BASE}/dashboard/overview").json()["total_studies"] == 0

    def test_instrument_catalogue_is_shared_reference(self, alice: TestClient) -> None:
        # The instrument catalogue is shared reference content — not per-user.
        listing = alice.get(f"{_BASE}/instruments").json()["instruments"]
        assert {i["instrument_id"] for i in listing} >= {"PHQ-9", "GAD-7"}
        detail = alice.get(f"{_BASE}/instruments/PHQ-9")
        assert detail.status_code == 200
        assert detail.json()["instrument_id"] == "PHQ-9"
        assert alice.get(f"{_BASE}/instruments/nope").status_code == 404
        # A different account sees the identical catalogue.
        assert _as("bob").get(f"{_BASE}/instruments/PHQ-9").json()["instrument_id"] == "PHQ-9"

    def test_scoped_routes_require_authentication(self) -> None:
        anon = TestClient(create_app())
        for method, path in (
            ("post", f"{_BASE}/studies/create"),
            ("get", f"{_BASE}/studies"),
            ("get", f"{_BASE}/studies/x"),
            ("get", f"{_BASE}/participants/x"),
            ("post", f"{_BASE}/compliance/register"),
            ("get", f"{_BASE}/dashboard/overview"),
        ):
            resp = anon.post(path, json={}) if method == "post" else anon.get(path)
            assert resp.status_code == 401, f"{method} {path} -> {resp.status_code}"
