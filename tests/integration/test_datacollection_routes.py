# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Data Collection Route Contract Tests
"""End-to-end contract for the GDPR data-collection surface at ``/api/v1/data``.

Real e2e against ``create_app()`` on a temporary SQLite database — no mocks; the
routes run the real ``ORMDataCollectionStore`` (persisted through the generic
store, owner-scoped by the JWT subject). Covers the full consent lifecycle
(grant, list, per-purpose check, revoke, and the 404 when no active consent
exists), session outcomes, self-reports, the aggregate export (default JSON +
alternate format tag), the account-data deletion, per-subject isolation, and the
authentication gate. Engine-level unit coverage lives in
``tests/unit/test_datacollection{,_orm}.py``; this file pins the HTTP wiring.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.db import engine as engine_mod
from fluctara.db.engine import sqlite_url_for_path
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/data"


@pytest.fixture
def data_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    app_db = tmp_path / "data.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(app_db))
    engine_mod.init_db(sqlite_url_for_path(app_db))
    try:
        yield create_app()
    finally:
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_factory


def _client(app: Any, subject: str) -> TestClient:
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(subject, _AUTH_SECRET)}"
    return client


class TestConsent:
    def test_grant_records_a_consent_owned_by_the_subject(self, data_app: Any) -> None:
        client = _client(data_app, "alice")
        body = client.post(f"{_BASE}/consent/grant", json={"purpose": "research"}).json()
        assert body["user_id"] == "alice"
        assert body["purpose"] == "research"
        assert body["granted"] is True
        assert body["consent_id"]

    def test_list_and_check_reflect_the_grant(self, data_app: Any) -> None:
        client = _client(data_app, "alice")
        client.post(f"{_BASE}/consent/grant", json={"purpose": "research"})
        listed = client.get(f"{_BASE}/consent").json()["consents"]
        assert [c["purpose"] for c in listed] == ["research"]
        assert client.get(f"{_BASE}/consent/check/research").json() == {"has_consent": True}
        # An un-granted purpose is not consented.
        assert client.get(f"{_BASE}/consent/check/marketing").json() == {"has_consent": False}

    def test_revoke_active_consent_reports_true_and_clears_the_check(self, data_app: Any) -> None:
        client = _client(data_app, "alice")
        # Granting the same purpose twice and revoking once must revoke EVERY active grant.
        client.post(f"{_BASE}/consent/grant", json={"purpose": "research"})
        client.post(f"{_BASE}/consent/grant", json={"purpose": "research"})
        revoked = client.post(f"{_BASE}/consent/revoke", json={"purpose": "research"})
        assert revoked.status_code == 200
        assert revoked.json() == {"revoked": True}
        assert client.get(f"{_BASE}/consent/check/research").json() == {"has_consent": False}
        assert (
            client.post(f"{_BASE}/consent/revoke", json={"purpose": "research"}).status_code == 404
        )

    def test_revoke_without_an_active_consent_is_404(self, data_app: Any) -> None:
        client = _client(data_app, "alice")
        resp = client.post(f"{_BASE}/consent/revoke", json={"purpose": "never-granted"})
        assert resp.status_code == 404
        assert resp.json()["detail"] == "Active consent not found"


class TestOutcomes:
    def test_record_and_list_a_session_outcome(self, data_app: Any) -> None:
        client = _client(data_app, "alice")
        body = client.post(
            f"{_BASE}/outcomes",
            json={
                "session_id": "s1",
                "protocol_id": "p1",
                "pre_score": 3.0,
                "post_score": 8.0,
            },
        ).json()
        assert body["user_id"] == "alice"
        assert body["session_id"] == "s1"
        assert body["protocol_id"] == "p1"
        assert body["pre_score"] == 3.0
        assert body["post_score"] == 8.0
        assert body["outcome_id"]
        listed = client.get(f"{_BASE}/outcomes").json()["outcomes"]
        assert [o["outcome_id"] for o in listed] == [body["outcome_id"]]


class TestReports:
    def test_submit_and_list_a_self_report(self, data_app: Any) -> None:
        client = _client(data_app, "alice")
        body = client.post(
            f"{_BASE}/reports",
            json={"session_id": "s1", "mood": 7, "notes": "calmer"},
        ).json()
        assert body["user_id"] == "alice"
        assert body["mood"] == 7
        assert body["notes"] == "calmer"
        assert body["report_id"]
        listed = client.get(f"{_BASE}/reports").json()["reports"]
        assert [r["report_id"] for r in listed] == [body["report_id"]]


class TestExportAndDelete:
    def test_export_aggregates_the_subject_data(self, data_app: Any) -> None:
        client = _client(data_app, "alice")
        client.post(f"{_BASE}/consent/grant", json={"purpose": "research"})
        client.post(f"{_BASE}/outcomes", json={"session_id": "s1", "protocol_id": "p1"})
        client.post(f"{_BASE}/reports", json={"mood": 6})
        body = client.get(f"{_BASE}/export").json()
        assert body["user_id"] == "alice"
        assert body["format"] == "json"
        assert len(body["consents"]) == 1
        assert len(body["outcomes"]) == 1
        assert len(body["reports"]) == 1

    def test_export_carries_the_requested_format_tag(self, data_app: Any) -> None:
        client = _client(data_app, "alice")
        assert client.get(f"{_BASE}/export?fmt=csv").json()["format"] == "csv"

    def test_delete_user_reports_erasure(self, data_app: Any) -> None:
        alice = _client(data_app, "alice")
        bob = _client(data_app, "bob")
        # Seed records for both alice and bob before erasing alice.
        alice.post(f"{_BASE}/consent/grant", json={"purpose": "research"})
        alice.post(f"{_BASE}/outcomes", json={"session_id": "s1", "protocol_id": "p1"})
        alice.post(f"{_BASE}/reports", json={"mood": 6, "notes": "alice note"})
        bob.post(f"{_BASE}/consent/grant", json={"purpose": "research"})
        bob.post(f"{_BASE}/outcomes", json={"session_id": "s2", "protocol_id": "p2"})
        bob.post(f"{_BASE}/reports", json={"mood": 8, "notes": "bob note"})

        deleted = alice.request("DELETE", f"{_BASE}/user")
        assert deleted.status_code == 200
        # The one consent decision is kept as a minimised proof (RET-CONSENT-PROOF).
        assert deleted.json() == {"deleted": True, "user_id": "alice", "consent_proofs_retained": 1}

        # Every record of alice is gone while bob's records remain untouched.
        alice_export = alice.get(f"{_BASE}/export").json()
        assert alice_export["consents"] == []
        assert alice_export["outcomes"] == []
        assert alice_export["reports"] == []
        assert alice_export["data_points"] == []
        assert alice.get(f"{_BASE}/consent/check/research").json() == {"has_consent": False}

        bob_export = bob.get(f"{_BASE}/export").json()
        assert len(bob_export["consents"]) == 1
        assert len(bob_export["outcomes"]) == 1
        assert len(bob_export["reports"]) == 1


class TestIsolationAndAuth:
    def test_consents_are_scoped_to_the_subject(self, data_app: Any) -> None:
        _client(data_app, "alice").post(f"{_BASE}/consent/grant", json={"purpose": "research"})
        # Bob sees his own (empty) ledger, never alice's consent.
        assert _client(data_app, "bob").get(f"{_BASE}/consent").json() == {"consents": []}
        assert _client(data_app, "bob").get(f"{_BASE}/consent/check/research").json() == {
            "has_consent": False
        }

    def test_routes_require_authentication(self, data_app: Any) -> None:
        anon = TestClient(data_app)
        assert anon.get(f"{_BASE}/consent").status_code == 401
        assert anon.post(f"{_BASE}/consent/grant", json={"purpose": "x"}).status_code == 401
