# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research Export Compat Cross-Tenant Authorisation Tests
"""Two-token authorisation tests for /api/v2/research-export/*.

The research export service holds per-account state — a consent store, an
audit log and a pseudonym mapping — resolved per authenticated account. These
tests confirm that a second account (`intruder_bob`) cannot read, check,
withdraw or enumerate another account's (`owner_alice`) consent records, and
cannot read another account's export audit trail, while each account's own
records remain intact and an export is audited under the account that ran it.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.clinicalvalidation.research_export_compat as export_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def reset_state() -> None:
    export_module._services.clear()


def _auth(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


ALICE = _auth("owner_alice")
BOB = _auth("intruder_bob")


def _record_consent(
    client: TestClient,
    headers: dict[str, str],
    *,
    participant_id: str = "participant-alpha",
    study_id: str = "study-alice",
    signed_by: str = "alice",
) -> None:
    response = client.post(
        "/api/v2/research-export/consent/record",
        json={
            "participant_id": participant_id,
            "study_id": study_id,
            "consent_version": "1.0",
            "consent_types": ["export"],
            "metadata": {"signed_by": signed_by},
        },
        headers=headers,
    )
    assert response.status_code == 200
    assert response.json()["consent"]["status"] == "granted"


def _export(client: TestClient, headers: dict[str, str], study_id: str) -> None:
    response = client.post(
        "/api/v2/research-export/export",
        json={
            "format": "json",
            "data_types": ["sessions"],
            "deidentification_level": "none",
            "study_id": study_id,
            "compress": False,
            "data": {"sessions": [{"session_id": "s1", "participant_id": "participant-alpha"}]},
        },
        headers=headers,
    )
    assert response.status_code == 200
    assert response.headers["x-fluctara-export-format"] == "json"


class TestConsentOwnership:
    def test_check_does_not_read_other_account_consent(self, client: TestClient) -> None:
        _record_consent(client, ALICE)
        checked = client.get(
            "/api/v2/research-export/consent/check",
            params={"participant_id": "participant-alpha", "study_id": "study-alice"},
            headers=BOB,
        )
        assert checked.status_code == 200
        body = checked.json()
        assert body["has_valid_consent"] is False
        assert body["consent"] is None

    def test_withdraw_refused_for_other_account(self, client: TestClient) -> None:
        _record_consent(client, ALICE)
        withdrawn = client.post(
            "/api/v2/research-export/consent/withdraw",
            json={"participant_id": "participant-alpha", "study_id": "study-alice"},
            headers=BOB,
        )
        assert withdrawn.status_code == 404
        # Alice's consent remains granted — bob's attempt did not touch it.
        alice_view = client.get(
            "/api/v2/research-export/consent/check",
            params={"participant_id": "participant-alpha", "study_id": "study-alice"},
            headers=ALICE,
        )
        assert alice_view.json()["has_valid_consent"] is True

    def test_participants_enumeration_scoped(self, client: TestClient) -> None:
        _record_consent(client, ALICE)
        bob_view = client.get(
            "/api/v2/research-export/consent/participants",
            params={"study_id": "study-alice"},
            headers=BOB,
        )
        assert bob_view.status_code == 200
        assert bob_view.json()["participants"] == []
        assert bob_view.json()["count"] == 0
        alice_view = client.get(
            "/api/v2/research-export/consent/participants",
            params={"study_id": "study-alice"},
            headers=ALICE,
        )
        assert alice_view.json()["participants"] == ["participant-alpha"]

    def test_same_ids_are_isolated_per_account(self, client: TestClient) -> None:
        # Both accounts record consent under identical participant/study ids;
        # each account must see only its own record, not the other's metadata.
        _record_consent(client, ALICE, signed_by="alice")
        _record_consent(client, BOB, signed_by="bob")
        alice_view = client.get(
            "/api/v2/research-export/consent/check",
            params={"participant_id": "participant-alpha", "study_id": "study-alice"},
            headers=ALICE,
        )
        bob_view = client.get(
            "/api/v2/research-export/consent/check",
            params={"participant_id": "participant-alpha", "study_id": "study-alice"},
            headers=BOB,
        )
        assert alice_view.json()["consent"]["metadata"]["signed_by"] == "alice"
        assert bob_view.json()["consent"]["metadata"]["signed_by"] == "bob"


class TestAuditLogScoping:
    def test_audit_log_scoped_to_account(self, client: TestClient) -> None:
        _export(client, ALICE, study_id="study-alice-secret")
        bob_log = client.get("/api/v2/research-export/audit-log", headers=BOB)
        assert bob_log.status_code == 200
        assert bob_log.json()["entries"] == []

    def test_export_audited_under_calling_account(self, client: TestClient) -> None:
        _export(client, ALICE, study_id="study-alice-secret")
        alice_log = client.get("/api/v2/research-export/audit-log", headers=ALICE)
        assert alice_log.status_code == 200
        entries = alice_log.json()["entries"]
        assert len(entries) == 1
        assert entries[-1]["action"] == "export_data"
        assert entries[-1]["user_id"] == "owner_alice"
        assert entries[-1]["details"]["study_id"] == "study-alice-secret"
