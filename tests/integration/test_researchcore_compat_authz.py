# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Research Core Compat Cross-Tenant Authorisation Tests
"""Two-token authorisation tests for /api/v3/research-core/*.

Every study is bound to its creating account. These tests confirm that a
second account (`intruder_bob`) cannot read, mutate, enrol into, export or
count another account's (`owner_alice`) studies — closing the whole-surface
BOLA where the study record carried a `user_id` that no route enforced.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.researchcorecompat as rc_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.usefixtures("pro_members")


@pytest.fixture(scope="module")
def client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def reset_state() -> None:
    rc_module._studies.clear()
    rc_module._participants.clear()


def _auth(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


ALICE = _auth("owner_alice")
BOB = _auth("intruder_bob")


def _create_study(client: TestClient, headers: dict[str, str], title: str = "S") -> str:
    r = client.post(
        "/api/v3/research-core/study/create",
        json={"title": title, "pi_name": "PI", "institution": "Inst"},
        headers=headers,
    )
    sid: str = r.json()["study_id"]
    return sid


class TestStudyOwnership:
    def test_bob_cannot_read_alice_study(self, client: TestClient) -> None:
        sid = _create_study(client, ALICE)
        r = client.get(f"/api/v3/research-core/study/{sid}", headers=BOB)
        assert r.status_code == 404
        assert r.json()["detail"] == "Study not found"
        # Owner still reads it.
        assert client.get(f"/api/v3/research-core/study/{sid}", headers=ALICE).status_code == 200

    def test_bob_cannot_approve_irb_on_alice_study(self, client: TestClient) -> None:
        sid = _create_study(client, ALICE)
        r = client.post(
            f"/api/v3/research-core/study/{sid}/approve-irb",
            json={"irb_number": "FORGED"},
            headers=BOB,
        )
        assert r.status_code == 404
        # Alice's study is untouched — IRB still not approved.
        owner_view = client.get(f"/api/v3/research-core/study/{sid}", headers=ALICE).json()
        assert owner_view["irb_approved"] is False

    def test_bob_cannot_export_alice_study(self, client: TestClient) -> None:
        sid = _create_study(client, ALICE)
        r = client.post(
            f"/api/v3/research-core/study/{sid}/export",
            json={"format": "csv"},
            headers=BOB,
        )
        assert r.status_code == 404


class TestParticipantOwnership:
    def test_bob_cannot_enroll_into_alice_study(self, client: TestClient) -> None:
        sid = _create_study(client, ALICE)
        r = client.post(
            f"/api/v3/research-core/study/{sid}/participant/enroll",
            json={"demographics": {"forged": True}},
            headers=BOB,
        )
        assert r.status_code == 404
        # No participant was injected into alice's study.
        alice_list = client.get(
            f"/api/v3/research-core/study/{sid}/participants", headers=ALICE
        ).json()
        assert alice_list["participants"] == []

    def test_bob_participant_list_is_empty_not_leaked(self, client: TestClient) -> None:
        sid = _create_study(client, ALICE)
        for _ in range(2):
            client.post(
                f"/api/v3/research-core/study/{sid}/participant/enroll",
                json={"demographics": {"age": 30}},
                headers=ALICE,
            )
        # Bob sees an empty list (no 404 oracle, no cross-tenant enumeration).
        bob_list = client.get(f"/api/v3/research-core/study/{sid}/participants", headers=BOB)
        assert bob_list.status_code == 200
        assert bob_list.json()["participants"] == []
        # Alice sees her two participants.
        alice_list = client.get(
            f"/api/v3/research-core/study/{sid}/participants", headers=ALICE
        ).json()
        assert len(alice_list["participants"]) == 2


class TestStatusScoping:
    def test_status_counts_only_own_studies(self, client: TestClient) -> None:
        alice_sid = _create_study(client, ALICE, "Alice")
        client.post(
            f"/api/v3/research-core/study/{alice_sid}/participant/enroll",
            json={"demographics": {}},
            headers=ALICE,
        )
        _create_study(client, BOB, "Bob")  # bob owns one study, no participants
        bob_status = client.get("/api/v3/research-core/status", headers=BOB).json()
        assert bob_status["total_studies"] == 1
        assert bob_status["total_participants"] == 0
        alice_status = client.get("/api/v3/research-core/status", headers=ALICE).json()
        assert alice_status["total_studies"] == 1
        assert alice_status["total_participants"] == 1


class TestCalculatorsRequireIdentity:
    """The study-template catalogue and the t-test / ANOVA / abstract-generation
    reference routes answered any caller. Each now requires identity; a token-less
    call is refused 401 (the authenticated 200 paths are covered by the routes suite)."""

    CASES = [
        ("get", "/api/v3/research-core/templates"),
        ("post", "/api/v3/research-core/analysis/ttest"),
        ("post", "/api/v3/research-core/analysis/anova"),
        ("post", "/api/v3/research-core/publication/generate-abstract"),
    ]

    @pytest.mark.parametrize(("method", "path"), CASES)
    def test_anonymous_is_401(self, client: TestClient, method: str, path: str) -> None:
        kwargs: dict[str, Any] = {"json": {}} if method == "post" else {}
        assert client.request(method.upper(), path, **kwargs).status_code == 401
