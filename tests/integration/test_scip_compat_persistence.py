# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — SCIP Compat Persistence Tests
"""Persistence contract for the SCIP clinical compat store.

Pins the Tier 4.1 conversion of the /api/v3/scip surface onto the sealed ORM
store: clinical records survive a process restart (simulated by a brand-new
store over a brand-new session on the same database); the stored row shape —
including the composite session key that removes the cross-tenant session-id
clobber of the in-memory dicts — is pinned; ownership lives on the owner
COLUMN; the GDPR cascade removes patient/session/outcome rows at the database
level while retaining adverse events, the audit chain and import records; the
audit hash chain detects tampering and holds under concurrent appends; and
payloads seal at rest when the PHI key is configured.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient

from fluctara.clinical.orm_scip_compat_store import ORMScipCompatStore
from fluctara.db.engine import get_session, init_db, sqlite_url_for_path
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v3/scip"
_ENGINE = "scip_compat"


@pytest.fixture(scope="module", autouse=True)
def _scip_db(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    db_path = tmp_path_factory.mktemp("scip-compat-persistence") / "scip.sqlite"
    db_url = sqlite_url_for_path(db_path)
    init_db(db_url)
    yield db_url


@pytest.fixture(scope="module")
def app_client(_scip_db: str) -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def reset_state(_scip_db: str) -> None:
    db = get_session()
    try:
        db.query(GenericStore).filter(GenericStore.engine == _ENGINE).delete()
        db.commit()
    finally:
        db.close()


def _as(app_client: TestClient, uid: str) -> TestClient:
    client = TestClient(app_client.app)
    client.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return client


@pytest.fixture(autouse=True)
def _biometric_choice(grant_biometrics: Callable[[str], None]) -> None:
    """Recorded synchrony needs the ``PUR-BIOMETRIC`` choice, so the module's accounts hold it."""
    for account in ("sp_alice", "sp_bob", "sp_dora", "sp_edith"):
        grant_biometrics(account)


def _fresh_store_read(method: str, *args: object) -> object:
    """A restart-equivalent reader: new store, new session, no shared state."""
    db = get_session()
    try:
        return getattr(ORMScipCompatStore(db=db), method)(*args)
    finally:
        db.close()


def _create_patient(client: TestClient, **overrides: object) -> str:
    body: dict[str, object] = {"biological_sex": "female", "baseline_coherence": 0.5}
    body.update(overrides)
    r = client.post(f"{_BASE}/patients", json=body)
    assert r.status_code == 200, r.text
    return str(r.json()["id"])


def _record_session(client: TestClient, pid: str, sid: str, protocol: str = "alpha_relax") -> None:
    r = client.post(
        f"{_BASE}/sessions/{sid}/record",
        json={
            "patient_id": pid,
            "protocol_type": protocol,
            "pre_session_r_global": 0.4,
            "post_session_r_global": 0.7,
            "duration_minutes": 25.0,
        },
    )
    assert r.status_code == 200, r.text


class TestRestartSurvival:
    def test_patient_survives_a_fresh_store_read(self, app_client: TestClient) -> None:
        client = _as(app_client, "sp_alice")
        pid = _create_patient(client, ethnicity="basque")

        reloaded = _fresh_store_read("get_patient", "sp_alice", pid)
        assert isinstance(reloaded, dict)
        assert reloaded["ethnicity"] == "basque"
        # The REST read equals the restart-equivalent read (minus the
        # sensitive-fields projection the wire applies).
        wire = client.get(f"{_BASE}/patients/{pid}").json()
        assert wire == {k: v for k, v in reloaded.items() if k != "sensitive_fields"}

    def test_clinical_records_survive_restart(self, app_client: TestClient) -> None:
        client = _as(app_client, "sp_alice")
        pid = _create_patient(client)
        _record_session(client, pid, "s1")
        client.post(
            f"{_BASE}/outcomes/record",
            json={"patient_id": pid, "instrument": "PHQ9", "total_score": 8.0},
        )
        client.post(
            f"{_BASE}/adverse-events/record",
            json={
                "patient_id": pid,
                "event_type": "headache",
                "description": "mild",
                "severity": "mild",
            },
        )

        sessions = _fresh_store_read("sessions_for_patient", "sp_alice", pid)
        outcomes = _fresh_store_read("outcomes_for_patient", "sp_alice", pid)
        events = _fresh_store_read("adverse_events_for_patient", "sp_alice", pid)
        assert isinstance(sessions, list) and len(sessions) == 1
        assert sessions[0]["session_id"] == "s1"
        assert isinstance(outcomes, list) and outcomes[0]["total_score"] == 8.0
        assert isinstance(events, list) and events[0]["event_type"] == "headache"

    def test_audit_chain_survives_restart_and_verifies(self, app_client: TestClient) -> None:
        client = _as(app_client, "sp_alice")
        pid = _create_patient(client)
        client.get(f"{_BASE}/patients/{pid}")
        client.get(f"{_BASE}/privacy/export/{pid}")

        integrity = client.get(f"{_BASE}/privacy/audit/{pid}/integrity").json()
        assert integrity["intact"] is True
        assert integrity["entry_count"] == 3  # write, read, export
        entries = _fresh_store_read("audit_entries", "sp_alice", pid)
        assert isinstance(entries, list)
        assert [e["action"] for e in entries] == ["write", "read", "export"]
        # Every entry links to its predecessor.
        assert entries[1]["prev_hash"] == entries[0]["entry_hash"]
        assert entries[2]["prev_hash"] == entries[1]["entry_hash"]
        assert integrity["integrity_hash"] == entries[-1]["entry_hash"]


class TestStoreShape:
    def test_rows_carry_engine_entity_and_owner(self, app_client: TestClient) -> None:
        client = _as(app_client, "sp_dora")
        pid = _create_patient(client)
        _record_session(client, pid, "shape1")

        db = get_session()
        try:
            rows = {
                (r.entity_type, r.entity_id): r.user_id
                for r in db.query(GenericStore).filter(GenericStore.engine == _ENGINE).all()
            }
        finally:
            db.close()
        assert rows[("patient", pid)] == "sp_dora"
        # The session row is keyed by the composite owner:session id.
        assert rows[("session", "sp_dora:shape1")] == "sp_dora"
        assert rows[("audit", pid)] == "sp_dora"

    def test_same_session_id_no_longer_collides_across_accounts(
        self, app_client: TestClient
    ) -> None:
        # The in-memory dict keyed sessions globally, so another account could
        # overwrite a session by choosing the same id. The composite key ends
        # that: both records exist, each under its own account.
        alice, bob = _as(app_client, "sp_alice"), _as(app_client, "sp_bob")
        alice_pid = _create_patient(alice)
        bob_pid = _create_patient(bob)
        _record_session(alice, alice_pid, "shared-sid", protocol="alpha_relax")
        _record_session(bob, bob_pid, "shared-sid", protocol="gamma_40hz")

        alice_history = alice.get(f"{_BASE}/sessions/{alice_pid}/history").json()
        assert alice_history["count"] == 1
        assert alice_history["sessions"][0]["protocol_type"] == "alpha_relax"
        bob_history = bob.get(f"{_BASE}/sessions/{bob_pid}/history").json()
        assert bob_history["sessions"][0]["protocol_type"] == "gamma_40hz"


class TestOwnerScoping:
    def test_reads_trust_owner_column_not_payload(self, app_client: TestClient) -> None:
        # Ownership is matched on the GenericStore.user_id COLUMN. A row whose
        # owner column is re-pointed elsewhere stops being served — even though
        # its JSON payload still names the caller — folding into 404.
        client = _as(app_client, "sp_edith")
        pid = _create_patient(client)

        db = get_session()
        try:
            row = (
                db.query(GenericStore)
                .filter(GenericStore.engine == _ENGINE, GenericStore.entity_type == "patient")
                .one()
            )
            row.user_id = "someone_else"
            db.commit()
        finally:
            db.close()

        assert _fresh_store_read("get_patient", "sp_edith", pid) is None
        assert client.get(f"{_BASE}/patients/{pid}").status_code == 404


class TestGDPRDeleteScope:
    def test_delete_removes_rows_and_retains_evidence(self, app_client: TestClient) -> None:
        client = _as(app_client, "sp_alice")
        pid = _create_patient(client)
        _record_session(client, pid, "gdpr1")
        client.post(
            f"{_BASE}/outcomes/record",
            json={"patient_id": pid, "instrument": "PHQ9", "total_score": 5.0},
        )
        client.post(
            f"{_BASE}/adverse-events/record",
            json={
                "patient_id": pid,
                "event_type": "nausea",
                "description": "mild",
                "severity": "mild",
            },
        )
        client.post(
            f"{_BASE}/import/fhir",
            json={"patient_id": pid, "base_url": "https://x", "client_id": "a"},
        )

        body = client.delete(f"{_BASE}/privacy/delete/{pid}").json()
        assert body == {
            "deleted": True,
            "patient_id": pid,
            "sessions_removed": 1,
            "outcomes_removed": 1,
        }

        db = get_session()
        try:
            kinds = sorted(
                r.entity_type
                for r in db.query(GenericStore).filter(GenericStore.engine == _ENGINE).all()
            )
        finally:
            db.close()
        # Patient, session and outcome rows are gone; the adverse event
        # (pharmacovigilance), the audit chain (the deletion itself stays
        # evidenced) and the import record (account-level provenance) remain.
        assert kinds == ["adverse_event", "audit", "import"]


class TestAuditChainIntegrity:
    def test_tampered_entry_breaks_the_chain(self, app_client: TestClient) -> None:
        client = _as(app_client, "sp_alice")
        pid = _create_patient(client)
        client.get(f"{_BASE}/patients/{pid}")
        assert client.get(f"{_BASE}/privacy/audit/{pid}/integrity").json()["intact"] is True

        # Rewrite one evidential field directly in the stored payload (the
        # dev/test default stores plaintext JSON, so the row is editable).
        db = get_session()
        try:
            row = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == _ENGINE,
                    GenericStore.entity_type == "audit",
                    GenericStore.entity_id == pid,
                )
                .one()
            )
            row.data_json = row.data_json.replace('"read"', '"delete"')
            db.commit()
        finally:
            db.close()

        assert client.get(f"{_BASE}/privacy/audit/{pid}/integrity").json()["intact"] is False

    def test_concurrent_appends_keep_the_chain_intact(self, app_client: TestClient) -> None:
        # Eight concurrent audit appends on one patient, one session per
        # thread on the file-backed database (production hands every request
        # its own pooled connection). The whole read-link-append runs under
        # the per-key stripe lock, so the chain must come out unforked.
        client = _as(app_client, "sp_alice")
        pid = _create_patient(client)

        def _append(i: int) -> None:
            db = get_session()
            try:
                ORMScipCompatStore(db=db).append_audit(
                    "sp_alice", pid, "read", f"2026-07-16T12:00:{i:02d}+00:00"
                )
            finally:
                db.close()

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(_append, range(8)))

        integrity = client.get(f"{_BASE}/privacy/audit/{pid}/integrity").json()
        assert integrity["entry_count"] == 9  # the creation write + 8 reads
        assert integrity["intact"] is True


class TestSealingAtRest:
    def _raw_patient_row(self, pid: str) -> str:
        db = get_session()
        try:
            row = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == _ENGINE,
                    GenericStore.entity_type == "patient",
                    GenericStore.entity_id == pid,
                )
                .first()
            )
            assert row is not None
            return str(row.data_json)
        finally:
            db.close()

    def test_plaintext_at_rest_without_key(self, app_client: TestClient) -> None:
        client = _as(app_client, "sp_alice")
        pid = _create_patient(client)
        assert not self._raw_patient_row(pid).startswith("phi1:")

    def test_sealed_at_rest_when_key_configured(
        self, app_client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setenv("FLUCTARA_PHI_ENCRYPTION_KEY", "unit-test-phi-key-0123456789")
        client = _as(app_client, "sp_alice")
        pid = _create_patient(client, ethnicity="ConfidentialEthnicity")
        raw = self._raw_patient_row(pid)
        assert raw.startswith("phi1:")
        # The demographics do not appear in the at-rest bytes.
        assert "ConfidentialEthnicity" not in raw
        # Wire read still resolves the sealed record.
        assert client.get(f"{_BASE}/patients/{pid}").json()["ethnicity"] == "ConfidentialEthnicity"
