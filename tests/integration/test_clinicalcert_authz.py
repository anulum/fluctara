# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical Certification Route Authorisation Tests
"""Two-token authorisation for the /api/v1/clinicalcert/* routes.

The submission and trial surface originally had no owner concept: the module
imported no ``get_current_user_id``, ``create_submission`` recorded the
client-supplied regulatory ``region`` string in the owner column while reads ran
unscoped, and trials were stored with no owner at all — so any authenticated
account could read a foreign regulatory submission, read and list every trial,
enrol planted participants, forge adverse events and read trial metrics
(reproduced with two real tokens in ``repro_r70.py``).

These tests drive two bearer tokens (``alice`` the filing account, ``bob`` an
outsider) and confirm the fix: a submission and a trial are owned by the
authenticated creator (not the request body); their reads, lists and mutations
resolve only through that owner; a non-owner is refused identically to a missing
record (404, no existence oracle). The regulatory roadmap / checklists /
compliance-gap / insurance-code / reimbursement surfaces are deliberately shared
reference content and are asserted as such.
"""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient

from fluctara.db.engine import get_session, init_db, sqlite_url_for_path
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/clinicalcert"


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
    db_path = tmp_path_factory.mktemp("clinicalcert-authz") / "cc.sqlite"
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
        db.query(GenericStore).filter(GenericStore.engine == "clinicalcert").delete()
        db.commit()
    finally:
        db.close()


def _make_submission(caller: TestClient) -> str:
    r = caller.post(
        f"{_BASE}/regulatory/submissions",
        json={
            "region": "fda_usa",
            "device_class": "class_ii",
            "submission_type": "510k",
            "product_code": "QMT",
        },
    )
    assert r.status_code == 200, r.text
    return str(r.json()["submission_id"])


def _make_trial(caller: TestClient, sponsor: str = "AliceCorp") -> str:
    r = caller.post(
        f"{_BASE}/trials",
        json={"sponsor": sponsor, "principal_investigator": "Dr Alice", "sites": ["S1"]},
    )
    assert r.status_code == 200, r.text
    return str(r.json()["trial_id"])


def _enrol(caller: TestClient, trial_id: str, participant_id: str = "p1") -> None:
    r = caller.post(
        f"{_BASE}/trials/{trial_id}/enroll",
        json={"participant_id": participant_id, "site": "S1"},
    )
    assert r.status_code == 200, r.text


class TestSubmissionOwnerConfinement:
    def test_owner_is_the_token_not_the_region(self, alice: TestClient) -> None:
        sid = _make_submission(alice)
        body = alice.get(f"{_BASE}/regulatory/submissions/{sid}").json()
        # The owner is the caller; the regulatory descriptors are retained as data.
        assert body["user_id"] == "alice"
        assert body["region"] == "fda_usa"
        assert body["device_class"] == "class_ii"
        assert body["submission_type"] == "510k"
        assert body["protocol_id"] == "QMT"

    def test_outsider_cannot_read_a_foreign_submission(self, alice: TestClient) -> None:
        sid = _make_submission(alice)
        assert _as("bob").get(f"{_BASE}/regulatory/submissions/{sid}").status_code == 404

    def test_foreign_submission_matches_a_missing_one(self, alice: TestClient) -> None:
        sid = _make_submission(alice)
        bob = _as("bob")
        foreign = bob.get(f"{_BASE}/regulatory/submissions/{sid}")
        missing = bob.get(f"{_BASE}/regulatory/submissions/does_not_exist")
        assert foreign.status_code == missing.status_code == 404
        assert foreign.json() == missing.json()

    def test_owner_reads_own_submission(self, alice: TestClient) -> None:
        sid = _make_submission(alice)
        assert alice.get(f"{_BASE}/regulatory/submissions/{sid}").json()["status"] == "pending"


class TestTrialOwnerConfinement:
    def test_outsider_cannot_read_a_foreign_trial(self, alice: TestClient) -> None:
        tid = _make_trial(alice)
        bob = _as("bob")
        foreign = bob.get(f"{_BASE}/trials/{tid}")
        missing = bob.get(f"{_BASE}/trials/does_not_exist")
        assert foreign.status_code == missing.status_code == 404
        assert foreign.json() == missing.json()

    def test_listing_is_scoped_to_the_caller(self, alice: TestClient) -> None:
        _make_trial(alice)
        assert alice.get(f"{_BASE}/trials").json()["trials"]
        assert _as("bob").get(f"{_BASE}/trials").json()["trials"] == []

    def test_outsider_cannot_read_foreign_trial_metrics(self, alice: TestClient) -> None:
        tid = _make_trial(alice)
        bob = _as("bob")
        foreign = bob.get(f"{_BASE}/trials/{tid}/metrics")
        missing = bob.get(f"{_BASE}/trials/does_not_exist/metrics")
        assert foreign.status_code == missing.status_code == 404
        assert foreign.json() == missing.json()

    def test_outsider_cannot_enrol_into_a_foreign_trial(self, alice: TestClient) -> None:
        tid = _make_trial(alice)
        bob = _as("bob")
        foreign = bob.post(
            f"{_BASE}/trials/{tid}/enroll", json={"participant_id": "planted", "site": "X"}
        )
        missing = bob.post(
            f"{_BASE}/trials/does_not_exist/enroll", json={"participant_id": "planted", "site": "X"}
        )
        assert foreign.status_code == missing.status_code == 404
        assert foreign.json() == missing.json()
        # alice's trial is untouched — no planted enrolment.
        assert alice.get(f"{_BASE}/trials/{tid}/metrics").json()["enrollment"] == 0

    def test_outsider_cannot_report_ae_on_a_foreign_trial(self, alice: TestClient) -> None:
        tid = _make_trial(alice)
        bob = _as("bob")
        forged = {"description": "forged", "severity": "mild"}
        foreign = bob.post(f"{_BASE}/trials/{tid}/adverse-event", json=forged)
        missing = bob.post(f"{_BASE}/trials/does_not_exist/adverse-event", json=forged)
        assert foreign.status_code == missing.status_code == 404
        assert foreign.json() == missing.json()
        assert alice.get(f"{_BASE}/trials/{tid}/metrics").json()["adverse_events"] == 0

    def test_owner_drives_own_trial_and_metrics_count(self, alice: TestClient) -> None:
        tid = _make_trial(alice)
        got = alice.get(f"{_BASE}/trials/{tid}").json()
        assert got["sponsor"] == "AliceCorp"
        assert got["principal_investigator"] == "Dr Alice"
        assert got["sites"] == ["S1"]
        _enrol(alice, tid, "p1")
        _enrol(alice, tid, "p2")
        alice.post(
            f"{_BASE}/trials/{tid}/adverse-event",
            json={"description": "headache", "severity": "mild"},
        )
        metrics = alice.get(f"{_BASE}/trials/{tid}/metrics").json()
        assert metrics["enrollment"] == 2
        assert metrics["adverse_events"] == 1

    def test_a_severity_outside_the_vocabulary_is_refused_and_counted_nowhere(
        self, alice: TestClient
    ) -> None:
        """An unknown or omitted severity answers 422 with the labels; nothing is counted."""
        tid = _make_trial(alice)
        unknown = alice.post(
            f"{_BASE}/trials/{tid}/adverse-event",
            json={"description": "x", "severity": "life_threatening"},
        )
        assert unknown.status_code == 422
        assert all(
            label in unknown.text
            for label in ("mild", "moderate", "severe", "urgent_help_suggested")
        )
        omitted = alice.post(f"{_BASE}/trials/{tid}/adverse-event", json={"description": "x"})
        assert omitted.status_code == 422
        assert "severity" in omitted.text
        assert alice.get(f"{_BASE}/trials/{tid}/metrics").json()["adverse_events"] == 0
        urgent = alice.post(
            f"{_BASE}/trials/{tid}/adverse-event",
            json={"description": "chest pain", "severity": "urgent_help_suggested"},
        )
        assert urgent.status_code == 200
        assert urgent.json()["severity"] == "urgent_help_suggested"
        assert alice.get(f"{_BASE}/trials/{tid}/metrics").json()["adverse_events"] == 1


class TestSharedReferenceDirectory:
    def test_roadmap_and_checklists_are_shared(self, alice: TestClient) -> None:
        bob = _as("bob")
        assert bob.get(f"{_BASE}/roadmap").status_code == 200
        assert bob.get(f"{_BASE}/regulatory/510k/checklist").status_code == 200
        assert bob.get(f"{_BASE}/regulatory/ce/requirements").status_code == 200

    def test_compliance_gap_is_a_shared_calculator(self, alice: TestClient) -> None:
        """Any caller may compare its own reported items against the submission contents."""
        r = _as("bob").post(
            f"{_BASE}/regulatory/compliance-gap",
            json={"completed_items": ["Indications for use statement"]},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["reported_complete"] == ["indications for use statement"]
        assert body["outstanding"]
        assert "Nothing was inspected" in body["basis"]

    def test_insurance_directory_and_reimbursement_are_shared(self, alice: TestClient) -> None:
        from fluctara.clinicalcert.orm_store import ORMCertificationStore

        db = get_session()
        try:
            store = ORMCertificationStore(db=db)
            store.add_insurance_code("NF-001", "Neurofeedback session", "neurofeedback")
            for idx in range(105):
                store.add_insurance_code(f"GEN-{idx:03d}", "General code", "general")
        finally:
            db.close()

        bob = _as("bob")
        assert bob.get(f"{_BASE}/insurance/codes").status_code == 200
        nf = bob.get(f"{_BASE}/insurance/codes/neurofeedback")
        assert nf.status_code == 200
        # Earlier neurofeedback code remains visible behind >100 newer codes in another category.
        assert [c["code"] for c in nf.json()["codes"]] == ["NF-001"]
        r = bob.post(
            f"{_BASE}/insurance/reimbursement",
            json={"code": "90901", "units": 1.0, "payer": "medicare"},
        )
        assert r.status_code == 200


class TestAuth:
    def test_scoped_routes_require_authentication(self) -> None:
        anon = TestClient(create_app())
        for method, path in (
            ("post", f"{_BASE}/regulatory/submissions"),
            ("get", f"{_BASE}/regulatory/submissions/x"),
            ("post", f"{_BASE}/trials"),
            ("get", f"{_BASE}/trials"),
            ("get", f"{_BASE}/trials/x"),
            ("post", f"{_BASE}/trials/x/enroll"),
            ("post", f"{_BASE}/trials/x/adverse-event"),
            ("get", f"{_BASE}/trials/x/metrics"),
        ):
            resp = anon.post(path, json={}) if method == "post" else anon.get(path)
            assert resp.status_code == 401, f"{method} {path} -> {resp.status_code}"
