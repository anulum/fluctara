# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SCIP Compat Cross-Tenant Authorisation Tests
"""Two-token authorisation tests for the /api/v3/scip/* PHI surface.

The SCIP compat layer was ported from the single-tenant CCW standalone app
and lifted behind bearer auth. A patient carries its creating account's
`user_id`; every session, outcome, adverse event, import, cohort and job is
reachable only by the owning account. These tests drive two distinct real
tokens — `owner_alice` and `intruder_bob` — and assert that no route lets one
account read, export, mutate, poison or destroy another account's patient
records, and that a foreign id is reported as 404 (never a distinct "exists
but forbidden" oracle).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from fluctara.db.engine import get_session, init_db, sqlite_url_for_path
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_ENGINE = "scip_compat"


@pytest.fixture(scope="module", autouse=True)
def _scip_db(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    # The clinical state now persists in the sealed GenericStore; isolate this
    # module in its own SQLite file.
    db_path = tmp_path_factory.mktemp("scip-compat-authz") / "scip.sqlite"
    db_url = sqlite_url_for_path(db_path)
    init_db(db_url)
    yield db_url


@pytest.fixture(scope="module")
def client(_scip_db: str) -> TestClient:
    return TestClient(create_app())


def _auth(user_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(user_id, _AUTH_SECRET)}"}


@pytest.fixture(autouse=True)
def _biometric_choice(grant_biometrics: Callable[[str], None]) -> None:
    """Recorded synchrony needs the ``PUR-BIOMETRIC`` choice, so the module's accounts hold it."""
    for account in ("owner_alice", "intruder_bob"):
        grant_biometrics(account)


ALICE = _auth("owner_alice")
BOB = _auth("intruder_bob")


@pytest.fixture(autouse=True)
def reset_state(_scip_db: str) -> None:
    db = get_session()
    try:
        db.query(GenericStore).filter(GenericStore.engine == _ENGINE).delete()
        db.commit()
    finally:
        db.close()


def _create_patient(client: TestClient, headers: dict[str, str], **overrides: object) -> str:
    body: dict[str, object] = {"biological_sex": "female", "mrn": "MRN-SECRET"}
    body.update(overrides)
    r = client.post("/api/v3/scip/patients", json=body, headers=headers)
    assert r.status_code == 200
    return str(r.json()["id"])


def _record_session(client: TestClient, headers: dict[str, str], pid: str, sid: str) -> None:
    r = client.post(
        f"/api/v3/scip/sessions/{sid}/record",
        json={
            "patient_id": pid,
            "protocol_type": "alpha_relax",
            "pre_session_r_global": 0.4,
            "post_session_r_global": 0.7,
            "duration_minutes": 25.0,
        },
        headers=headers,
    )
    assert r.status_code == 200


class TestPatientOwnership:
    def test_bob_cannot_read_alices_patient(self, client: TestClient) -> None:
        pid = _create_patient(client, ALICE)
        assert client.get(f"/api/v3/scip/patients/{pid}", headers=BOB).status_code == 404

    def test_bob_cannot_read_sensitive_fields(self, client: TestClient) -> None:
        pid = _create_patient(client, ALICE, mrn="MRN-XYZ", insurance_id="INS-XYZ")
        r = client.get(f"/api/v3/scip/patients/{pid}?include_sensitive=true", headers=BOB)
        assert r.status_code == 404
        assert "sensitive_fields" not in r.json()

    def test_bob_cannot_update_alices_patient(self, client: TestClient) -> None:
        pid = _create_patient(client, ALICE)
        r = client.put(f"/api/v3/scip/patients/{pid}", json={"height_cm": 999.0}, headers=BOB)
        assert r.status_code == 404
        # Alice's record is untouched.
        alice_view = client.get(f"/api/v3/scip/patients/{pid}", headers=ALICE).json()
        assert alice_view.get("height_cm") is None

    def test_bob_cannot_read_alices_timeline(self, client: TestClient) -> None:
        pid = _create_patient(client, ALICE)
        _record_session(client, ALICE, pid, "s1")
        assert client.get(f"/api/v3/scip/patients/{pid}/timeline", headers=BOB).status_code == 404

    def test_owner_reads_own_patient(self, client: TestClient) -> None:
        pid = _create_patient(client, ALICE)
        r = client.get(f"/api/v3/scip/patients/{pid}", headers=ALICE)
        assert r.status_code == 200
        assert r.json()["id"] == pid


class TestSimilarEnumeration:
    def test_similar_does_not_leak_other_tenants_ids(self, client: TestClient) -> None:
        alice_pid = _create_patient(client, ALICE)
        bob_pid = _create_patient(client, BOB)
        r = client.get(f"/api/v3/scip/similar/{bob_pid}", headers=BOB)
        assert r.status_code == 200
        leaked = {s["patient_id"] for s in r.json()["similar_patients"]}
        assert alice_pid not in leaked

    def test_similar_on_foreign_patient_is_404(self, client: TestClient) -> None:
        alice_pid = _create_patient(client, ALICE)
        assert client.get(f"/api/v3/scip/similar/{alice_pid}", headers=BOB).status_code == 404

    def test_similar_returns_own_cohort(self, client: TestClient) -> None:
        a = _create_patient(client, ALICE)
        b = _create_patient(client, ALICE)
        r = client.get(f"/api/v3/scip/similar/{a}", headers=ALICE)
        peers = {s["patient_id"] for s in r.json()["similar_patients"]}
        assert peers == {b}


class TestSessionsOutcomesOwnership:
    def test_bob_cannot_record_session_for_alices_patient(self, client: TestClient) -> None:
        pid = _create_patient(client, ALICE)
        r = client.post(
            "/api/v3/scip/sessions/x1/record",
            json={"patient_id": pid, "protocol_type": "alpha_relax", "duration_minutes": 10.0},
            headers=BOB,
        )
        assert r.status_code == 404
        history = client.get(f"/api/v3/scip/sessions/{pid}/history", headers=ALICE).json()
        assert history["count"] == 0

    def test_bob_cannot_read_alices_session_history(self, client: TestClient) -> None:
        pid = _create_patient(client, ALICE)
        _record_session(client, ALICE, pid, "s1")
        assert client.get(f"/api/v3/scip/sessions/{pid}/history", headers=BOB).status_code == 404

    def test_bob_cannot_poison_alices_outcomes(self, client: TestClient) -> None:
        pid = _create_patient(client, ALICE)
        r = client.post(
            "/api/v3/scip/outcomes/record",
            json={"patient_id": pid, "instrument": "PHQ9", "total_score": 999.0},
            headers=BOB,
        )
        assert r.status_code == 404
        # No fabricated outcome reached alice's cohort.
        cid = client.post(
            "/api/v3/scip/cohorts", json={"name": "a", "inclusion_criteria": {}}, headers=ALICE
        ).json()["cohort_id"]
        assert (
            client.get(f"/api/v3/scip/cohorts/{cid}/outcomes", headers=ALICE).json()[
                "outcome_count"
            ]
            == 0
        )

    def test_bob_cannot_record_ae_for_alices_patient(self, client: TestClient) -> None:
        pid = _create_patient(client, ALICE)
        r = client.post(
            "/api/v3/scip/adverse-events/record",
            json={"patient_id": pid, "event_type": "x", "description": "y", "severity": "mild"},
            headers=BOB,
        )
        assert r.status_code == 404


class TestRecommendPredictOptimiseOwnership:
    def test_bob_cannot_recommend_on_alices_patient(self, client: TestClient) -> None:
        pid = _create_patient(client, ALICE)
        assert client.get(f"/api/v3/scip/recommend/{pid}", headers=BOB).status_code == 404

    def test_bob_cannot_predict_on_alices_patient(self, client: TestClient) -> None:
        pid = _create_patient(client, ALICE)
        assert client.get(f"/api/v3/scip/predict/{pid}/alpha_relax", headers=BOB).status_code == 404

    def test_bob_cannot_optimise_alices_patient(self, client: TestClient) -> None:
        pid = _create_patient(client, ALICE)
        assert client.post(f"/api/v3/scip/optimize/{pid}", headers=BOB).status_code == 404

    def test_protocol_analytics_do_not_pool_across_tenants(self, client: TestClient) -> None:
        # Alice records three sessions under a shared protocol; bob's identical
        # protocol analytics must not see any of alice's sessions.
        pid = _create_patient(client, ALICE)
        for i in range(3):
            _record_session(client, ALICE, pid, f"a{i}")
        bob_view = client.get("/api/v3/scip/analytics/causal/alpha_relax", headers=BOB).json()
        assert bob_view["sample_size"] == 0
        assert bob_view["average_treatment_effect"] is None
        alice_view = client.get("/api/v3/scip/analytics/causal/alpha_relax", headers=ALICE).json()
        assert alice_view["sample_size"] == 3


class TestCohortOwnership:
    def test_cohort_confined_to_own_patients(self, client: TestClient) -> None:
        _create_patient(client, ALICE)
        _create_patient(client, ALICE)
        _create_patient(client, BOB)
        cid = client.post(
            "/api/v3/scip/cohorts", json={"name": "bob", "inclusion_criteria": {}}, headers=BOB
        ).json()["cohort_id"]
        demo = client.get(f"/api/v3/scip/cohorts/{cid}/demographics", headers=BOB).json()
        assert demo["total_members"] == 1

    def test_bob_cannot_read_alices_cohort(self, client: TestClient) -> None:
        _create_patient(client, ALICE)
        cid = client.post(
            "/api/v3/scip/cohorts", json={"name": "a", "inclusion_criteria": {}}, headers=ALICE
        ).json()["cohort_id"]
        demo = client.get(f"/api/v3/scip/cohorts/{cid}/demographics", headers=BOB)
        assert demo.status_code == 404
        assert client.get(f"/api/v3/scip/cohorts/{cid}/outcomes", headers=BOB).status_code == 404

    def test_bob_cannot_compare_alices_cohorts(self, client: TestClient) -> None:
        _create_patient(client, ALICE)
        a = client.post(
            "/api/v3/scip/cohorts", json={"name": "a", "inclusion_criteria": {}}, headers=ALICE
        ).json()["cohort_id"]
        b = client.post(
            "/api/v3/scip/cohorts", json={"name": "b", "inclusion_criteria": {}}, headers=ALICE
        ).json()["cohort_id"]
        r = client.post(
            "/api/v3/scip/analytics/compare",
            json={"cohort_a": a, "cohort_b": b, "outcome_measure": "PHQ9"},
            headers=BOB,
        )
        assert r.status_code == 404


class TestPrivacyOwnership:
    def test_bob_cannot_export_alices_record(self, client: TestClient) -> None:
        pid = _create_patient(client, ALICE)
        assert client.get(f"/api/v3/scip/privacy/export/{pid}", headers=BOB).status_code == 404

    def test_bob_cannot_delete_alices_record(self, client: TestClient) -> None:
        pid = _create_patient(client, ALICE)
        assert client.delete(f"/api/v3/scip/privacy/delete/{pid}", headers=BOB).status_code == 404
        # Alice's patient survives the attempted destruction.
        assert client.get(f"/api/v3/scip/patients/{pid}", headers=ALICE).status_code == 200

    def test_bob_cannot_read_alices_audit(self, client: TestClient) -> None:
        pid = _create_patient(client, ALICE)
        client.get(f"/api/v3/scip/patients/{pid}", headers=ALICE)
        assert client.get(f"/api/v3/scip/privacy/audit/{pid}", headers=BOB).status_code == 404
        integrity = client.get(f"/api/v3/scip/privacy/audit/{pid}/integrity", headers=BOB)
        assert integrity.status_code == 404


class TestProvenanceOwnership:
    def test_provenance_confined_to_own_imports(self, client: TestClient) -> None:
        # Both accounts import against the same caller-chosen patient id string;
        # each sees only its own import records.
        client.post(
            "/api/v3/scip/import/fhir",
            json={"patient_id": "P1", "base_url": "https://alice", "client_id": "a"},
            headers=ALICE,
        )
        client.post(
            "/api/v3/scip/import/document",
            json={"patient_id": "P1", "document_type": "d", "content": "bob"},
            headers=BOB,
        )
        alice_prov = client.get("/api/v3/scip/provenance/P1", headers=ALICE).json()
        bob_prov = client.get("/api/v3/scip/provenance/P1", headers=BOB).json()
        assert alice_prov["import_count"] == 1
        assert bob_prov["import_count"] == 1
        assert alice_prov["imports"][0]["base_url"] == "https://alice"
        assert bob_prov["imports"][0]["type"] == "document"


class TestJobOwnership:
    def test_bob_cannot_read_alices_job(self, client: TestClient) -> None:
        jid = client.post(
            "/api/v3/scip/jobs/submit", json={"job_type": "cohort_analysis"}, headers=ALICE
        ).json()["job_id"]
        assert client.get(f"/api/v3/scip/jobs/{jid}/status", headers=BOB).status_code == 404
        assert client.get(f"/api/v3/scip/jobs/{jid}/result", headers=BOB).status_code == 404
        # Owner still reads their own job.
        assert client.get(f"/api/v3/scip/jobs/{jid}/status", headers=ALICE).status_code == 200


class TestQualityScoping:
    def test_quality_latest_counts_only_own_records(self, client: TestClient) -> None:
        alice_pid = _create_patient(client, ALICE)
        _record_session(client, ALICE, alice_pid, "s1")
        _create_patient(client, BOB)
        bob_view = client.get("/api/v3/scip/quality/reports/latest", headers=BOB).json()
        assert bob_view["patient_count"] == 1
        assert bob_view["session_count"] == 0
        alice_view = client.get("/api/v3/scip/quality/reports/latest", headers=ALICE).json()
        assert alice_view["patient_count"] == 1
        assert alice_view["session_count"] == 1


class TestReferenceRoutesRequireIdentity:
    """The RWE report/history/protocol routes, the quality-report-by-id route and
    the error catalogue answered any caller. They return synthetic/static data
    (they echo the id but read no per-account state, so no BOLA), but every other
    route on this router gates; each now requires identity. A token-less call is
    refused 401."""

    ROUTES = [
        "/api/v3/scip/analytics/rwe/report/some-id",
        "/api/v3/scip/analytics/rwe/history",
        "/api/v3/scip/analytics/rwe/some-protocol",
        "/api/v3/scip/quality/reports/some-id",
        "/api/v3/scip/errors/catalog",
    ]

    @pytest.mark.parametrize("path", ROUTES)
    def test_anonymous_is_401(self, client: TestClient, path: str) -> None:
        assert client.get(path).status_code == 401
