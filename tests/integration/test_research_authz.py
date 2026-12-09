# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research Route Authorisation Tests
"""Two-token authorisation for the /api/v1/research/* routes.

The study surface originally had no owner concept: the module imported no
``get_current_user_id``, ``create_study`` recorded the client-supplied ``pi_id``
as the owner, and every read/list/mutation ran unscoped, so any authenticated
account could list + read every study, its roster, datapoints and publications,
advance another's study, enrol into it, record data and adverse events against
it — reproduced with two real tokens in ``repro_r69.py``.

These tests drive two bearer tokens (``alice`` the investigator, ``bob`` an
outsider) and confirm the fix: a study is owned by the authenticated creator
(not the request-body ``pi_id``); its sub-resources are reachable only through
it; a non-owner is refused identically to a missing record (404, no existence
oracle); the studies listing, publications listing and dashboard are scoped to
the caller. The institution / researcher / template directory is a deliberately
shared reference surface and is asserted as such.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from fluctara.db.engine import get_session, init_db, sqlite_url_for_path
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token
from fluctara.research.orm_store import ORMResearchStore
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/research"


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
    db_path = tmp_path_factory.mktemp("research-authz") / "research.sqlite"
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
        db.query(GenericStore).filter(GenericStore.engine == "research").delete()
        db.commit()
    finally:
        db.close()


def _make_study(caller: TestClient, title: str = "Alice RCT") -> str:
    r = caller.post(
        f"{_BASE}/studies",
        json={"title": title, "pi_id": "dr_who", "institution_id": "mit"},
    )
    assert r.status_code == 200, r.text
    return str(r.json()["study_id"])


def _enrol(caller: TestClient, study_id: str, group: str = "arm_a") -> str:
    r = caller.post(f"{_BASE}/studies/{study_id}/participants", json={"demographic_group": group})
    assert r.status_code == 200, r.text
    return str(r.json()["participant_id"])


class TestStudyOwnerConfinement:
    def test_owner_is_the_token_not_the_body_pi_id(self, alice: TestClient) -> None:
        sid = _make_study(alice)
        body = alice.get(f"{_BASE}/studies/{sid}").json()
        # pi_id is retained as attribution metadata; the owner is the caller.
        assert body["pi_id"] == "dr_who"
        assert body["owner_id"] == "alice"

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
        assert alice.get(f"{_BASE}/studies?status=draft").json()["studies"]
        assert _as("bob").get(f"{_BASE}/studies?status=draft").json()["studies"] == []

    def test_outsider_cannot_read_foreign_study_subresources(self, alice: TestClient) -> None:
        sid = _make_study(alice)
        _enrol(alice, sid)
        bob = _as("bob")
        assert bob.get(f"{_BASE}/studies/{sid}/participants").status_code == 404
        assert bob.get(f"{_BASE}/studies/{sid}/data").status_code == 404
        assert bob.get(f"{_BASE}/studies/{sid}/statistics").status_code == 404
        assert bob.get(f"{_BASE}/studies/{sid}/export").status_code == 404

    def test_outsider_cannot_mutate_a_foreign_study(self, alice: TestClient) -> None:
        sid = _make_study(alice)
        bob = _as("bob")
        assert (
            bob.post(f"{_BASE}/studies/{sid}/status", json={"new_status": "active"}).status_code
            == 404
        )
        assert (
            bob.post(
                f"{_BASE}/studies/{sid}/irb",
                json={
                    "protocol_number": "X",
                    "approved_date": "2026-01-01",
                    "expiry_date": "2027-01-01",
                },
            ).status_code
            == 404
        )
        assert (
            bob.post(
                f"{_BASE}/studies/{sid}/participants", json={"demographic_group": "tamper"}
            ).status_code
            == 404
        )
        assert (
            bob.post(
                f"{_BASE}/studies/{sid}/data",
                json={"participant_id": "p1", "metric": "spo2", "value": 1.0},
            ).status_code
            == 404
        )
        assert (
            bob.post(f"{_BASE}/studies/{sid}/publications", json={"title": "steal"}).status_code
            == 404
        )
        # alice's study is untouched — still a draft with an empty roster.
        assert alice.get(f"{_BASE}/studies/{sid}").json()["status"] == "draft"
        assert alice.get(f"{_BASE}/studies/{sid}/participants").json()["participants"] == []

    def test_owner_reads_and_drives_own_study(self, alice: TestClient) -> None:
        sid = _make_study(alice)
        pid = _enrol(alice, sid)
        assert (
            alice.post(f"{_BASE}/studies/{sid}/status", json={"new_status": "active"}).json()[
                "status"
            ]
            == "active"
        )
        alice.post(
            f"{_BASE}/studies/{sid}/data",
            json={"participant_id": pid, "metric": "hrv", "value": 55.0},
        )
        roster = alice.get(f"{_BASE}/studies/{sid}/participants").json()["participants"]
        assert [p["participant_id"] for p in roster] == [pid]
        data = alice.get(f"{_BASE}/studies/{sid}/data").json()["data"]
        assert [d["metric"] for d in data] == ["hrv"]
        assert alice.get(f"{_BASE}/studies/{sid}/statistics").status_code == 200
        assert alice.get(f"{_BASE}/studies/{sid}/export").status_code == 200

    def test_owner_sets_irb_on_own_study(self, alice: TestClient) -> None:
        sid = _make_study(alice)
        r = alice.post(
            f"{_BASE}/studies/{sid}/irb",
            json={
                "protocol_number": "IRB-2026-001",
                "approved_date": "2026-02-01",
                "expiry_date": "2027-02-01",
            },
        )
        assert r.status_code == 200
        # The engine binds the protocol number and approval date to the study.
        # ``expiry_date`` is accepted by the request model but ``set_irb`` neither
        # takes nor persists it, so the recorded record omits it (tracked finding).
        assert r.json() == {
            "study_id": sid,
            "protocol_number": "IRB-2026-001",
            "approved_date": "2026-02-01",
        }


class TestParticipantOwnerConfinement:
    def test_outsider_cannot_withdraw_a_foreign_participant(self, alice: TestClient) -> None:
        sid = _make_study(alice)
        pid = _enrol(alice, sid)
        bob = _as("bob")
        foreign = bob.post(f"{_BASE}/participants/{pid}/withdraw")
        missing = bob.post(f"{_BASE}/participants/does_not_exist/withdraw")
        assert foreign.status_code == missing.status_code == 404
        assert foreign.json() == missing.json()

    def test_outsider_cannot_report_ae_on_a_foreign_participant(self, alice: TestClient) -> None:
        sid = _make_study(alice)
        pid = _enrol(alice, sid)
        assert (
            _as("bob")
            .post(
                f"{_BASE}/participants/{pid}/adverse-event",
                json={"description": "tamper", "severity": "severe"},
            )
            .status_code
            == 404
        )

    def test_owner_withdraws_and_reports_ae(self, alice: TestClient) -> None:
        sid = _make_study(alice)
        pid = _enrol(alice, sid)
        wd = alice.post(f"{_BASE}/participants/{pid}/withdraw")
        assert wd.status_code == 200
        assert wd.json()["status"] == "withdrawn"
        ae = alice.post(
            f"{_BASE}/participants/{pid}/adverse-event",
            json={"description": "headache", "severity": "mild"},
        )
        assert ae.status_code == 200
        # The event is bound to the participant's real study, not a placeholder.
        assert ae.json()["study_id"] == sid

    def test_a_severity_outside_the_vocabulary_is_refused(self, alice: TestClient) -> None:
        """An unknown or omitted severity answers 422 with the labels; nothing is recorded."""
        sid = _make_study(alice)
        pid = _enrol(alice, sid)
        url = f"{_BASE}/participants/{pid}/adverse-event"
        unknown = alice.post(url, json={"description": "x", "severity": "grade 3"})
        assert unknown.status_code == 422
        assert all(
            label in unknown.text
            for label in ("mild", "moderate", "severe", "urgent_help_suggested")
        )
        omitted = alice.post(url, json={"description": "x"})
        assert omitted.status_code == 422
        assert "severity" in omitted.text
        urgent = alice.post(url, json={"description": "x", "severity": "urgent_help_suggested"})
        assert urgent.status_code == 200
        assert urgent.json()["severity"] == "urgent_help_suggested"


class TestPublicationsAndDashboardScoping:
    def test_publications_are_scoped_to_the_caller(self, alice: TestClient) -> None:
        sid = _make_study(alice)
        alice.post(f"{_BASE}/studies/{sid}/publications", json={"title": "Alice paper"})
        assert alice.get(f"{_BASE}/publications").json()["publications"]
        bob = _as("bob")
        # Neither the unfiltered listing nor a guessed study_id leaks alice's work.
        assert bob.get(f"{_BASE}/publications").json()["publications"] == []
        assert bob.get(f"{_BASE}/publications?study_id={sid}").json()["publications"] == []

    def test_dashboard_is_scoped_to_the_caller(self, alice: TestClient) -> None:
        _make_study(alice)
        assert alice.get(f"{_BASE}/dashboard").json()["total_studies"] == 1
        assert _as("bob").get(f"{_BASE}/dashboard").json()["total_studies"] == 0


class TestSharedReferenceDirectory:
    def test_institution_and_researcher_directory_is_shared(self, alice: TestClient) -> None:
        alice.post(f"{_BASE}/institutions", json={"name": "MIT", "country": "US"})
        alice.post(
            f"{_BASE}/researchers",
            json={"name": "Dr A", "email": "a@mit.edu", "institution_id": "mit"},
        )
        bob = _as("bob")
        institutions = bob.get(f"{_BASE}/institutions").json()["institutions"]
        researchers = bob.get(f"{_BASE}/researchers").json()["researchers"]
        assert any(i["name"] == "MIT" for i in institutions)
        assert any(r["email"] == "a@mit.edu" for r in researchers)

    def test_templates_are_shared_reference(self, alice: TestClient) -> None:
        listing = alice.get(f"{_BASE}/templates")
        assert listing.status_code == 200
        assert isinstance(listing.json()["templates"], list)
        assert alice.get(f"{_BASE}/templates/nope").status_code == 404

    def test_seeded_template_is_readable_by_any_caller(self, alice: TestClient) -> None:
        # Protocol templates are system-provided reference content (there is no
        # create route); a seeded template reads back for any authenticated caller.
        db = get_session()
        try:
            ORMResearchStore(db=db)._store(
                "template", "tmpl_rct", {"template_id": "tmpl_rct", "name": "RCT"}
            )
        finally:
            db.close()
        got = alice.get(f"{_BASE}/templates/tmpl_rct")
        assert got.status_code == 200
        assert got.json()["template_id"] == "tmpl_rct"
        assert _as("bob").get(f"{_BASE}/templates/tmpl_rct").json()["name"] == "RCT"


class TestAuth:
    def test_scoped_routes_require_authentication(self) -> None:
        anon = TestClient(create_app())
        for method, path in (
            ("post", f"{_BASE}/studies"),
            ("get", f"{_BASE}/studies"),
            ("get", f"{_BASE}/studies/x"),
            ("post", f"{_BASE}/participants/x/withdraw"),
            ("get", f"{_BASE}/publications"),
            ("get", f"{_BASE}/dashboard"),
        ):
            resp = anon.post(path, json={}) if method == "post" else anon.get(path)
            assert resp.status_code == 401, f"{method} {path} -> {resp.status_code}"
