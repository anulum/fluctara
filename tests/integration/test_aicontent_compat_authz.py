# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — AI Content Cross-User Authorisation Tests
"""Two-token authorisation tests for /api/v5/ai-content/*.

Generated content and active sessions are stamped with the caller's account
id. Before the ownership fix `GET /content/{id}`, `POST /session/start`,
`POST /adapt` and `POST /session/{id}/complete` resolved the record by its id
alone behind the global ``AuthMiddleware``: any authenticated account could
read another's generated script (built from their biometric context), start a
session on another's content, adapt against another's session, and complete
(delete) another's session. These tests pin the boundary — a foreign content
or session id is indistinguishable from a missing one (404, no oracle).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.aicontentcompat as ai_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_E = "/api/v5/ai-content"


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    return TestClient(create_app())


@pytest.fixture(autouse=True)
def reset_state() -> Iterator[None]:
    """Only clear scripts and sessions owned by the two test accounts."""
    for owner in ("alice", "bob"):
        ai_module.erase_user_data(owner)
    yield
    for owner in ("alice", "bob"):
        ai_module.erase_user_data(owner)


def _auth(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


def _alice_content(client: TestClient) -> str:
    r = client.post(
        f"{_E}/generate",
        json={"intent": "relaxation", "duration_minutes": 20},
        headers=_auth("alice"),
    )
    assert r.status_code == 200
    cid: str = r.json()["content_id"]
    return cid


def _alice_session(client: TestClient, cid: str) -> str:
    r = client.post(f"{_E}/session/start", json={"content_id": cid}, headers=_auth("alice"))
    assert r.status_code == 200
    sid: str = r.json()["session_id"]
    return sid


class TestContentReadConfinement:
    def test_foreign_content_read_returns_404(self, app_client: TestClient) -> None:
        cid = _alice_content(app_client)
        assert app_client.get(f"{_E}/content/{cid}", headers=_auth("bob")).status_code == 404

    def test_owner_reads_own_content(self, app_client: TestClient) -> None:
        cid = _alice_content(app_client)
        r = app_client.get(f"{_E}/content/{cid}", headers=_auth("alice"))
        assert r.status_code == 200
        assert r.json()["user_id"] == "alice"

    def test_foreign_and_missing_content_both_404(self, app_client: TestClient) -> None:
        cid = _alice_content(app_client)
        foreign = app_client.get(f"{_E}/content/{cid}", headers=_auth("bob"))
        missing = app_client.get(f"{_E}/content/ghost", headers=_auth("bob"))
        assert foreign.status_code == missing.status_code == 404


class TestSessionStartConfinement:
    def test_foreign_cannot_start_session_on_another_users_content(
        self, app_client: TestClient
    ) -> None:
        cid = _alice_content(app_client)
        r = app_client.post(f"{_E}/session/start", json={"content_id": cid}, headers=_auth("bob"))
        assert r.status_code == 404


class TestAdaptConfinement:
    def test_foreign_cannot_adapt_another_users_session(
        self, app_client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        sid = _alice_session(app_client, _alice_content(app_client))
        grant_biometrics("alice")
        payload = {
            "session_id": sid,
            "biometric_context": {"stress_index": 85.0},
            "current_segment": 0,
        }
        path = f"{_E}/adapt"
        denied = app_client.post(path, json=payload, headers=_auth("bob"))
        assert denied.status_code == 403
        assert denied.json()["detail"]["reason"] == "missing_grant"

        grant_biometrics("bob")
        r = app_client.post(path, json=payload, headers=_auth("bob"))
        assert r.status_code == 404
        missing = app_client.post(
            path, json={**payload, "session_id": "absent"}, headers=_auth("bob")
        )
        assert missing.status_code == 404
        assert r.content == missing.content

        owner = app_client.post(path, json=payload, headers=_auth("alice"))
        assert owner.status_code == 200
        assert owner.json()["audio_adjustment"]["action"] == "deepen_relaxation"
        assert owner.json()["applied"] is False

    def test_owner_can_adapt_own_session(
        self, app_client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        sid = _alice_session(app_client, _alice_content(app_client))
        grant_biometrics("alice")
        r = app_client.post(
            f"{_E}/adapt",
            json={"session_id": sid, "biometric_context": {}, "current_segment": 0},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        assert r.json()["session_id"] == sid
        assert r.json()["audio_adjustment"] is None


class TestCompleteConfinement:
    def test_foreign_complete_does_not_destroy_another_users_session(
        self, app_client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("bob")
        sid = _alice_session(app_client, _alice_content(app_client))
        # Bob's complete must not delete alice's session.
        assert (
            app_client.post(f"{_E}/session/{sid}/complete", headers=_auth("bob")).status_code == 404
        )
        feedback = {"feedback": {"rating": 5}}
        foreign = app_client.post(
            f"{_E}/session/{sid}/complete", json=feedback, headers=_auth("bob")
        )
        assert foreign.status_code == 404
        denied = app_client.post(
            f"{_E}/session/{sid}/complete", json=feedback, headers=_auth("alice")
        )
        assert denied.status_code == 403
        assert denied.json()["detail"]["reason"] == "missing_grant"
        # The owner can still complete the session without submitting feedback.
        assert (
            app_client.post(f"{_E}/session/{sid}/complete", headers=_auth("alice")).status_code
            == 200
        )


class TestUnauthenticated:
    def test_generate_requires_authentication(self, app_client: TestClient) -> None:
        r = app_client.post(f"{_E}/generate", json={"intent": "relaxation"})
        assert r.status_code == 401

    def test_content_read_requires_authentication(self, app_client: TestClient) -> None:
        assert app_client.get(f"{_E}/content/anything").status_code == 401

    def test_adapt_requires_authentication(self, app_client: TestClient) -> None:
        r = app_client.post(
            f"{_E}/adapt",
            json={"session_id": "x", "biometric_context": {}, "current_segment": 0},
        )
        assert r.status_code == 401
