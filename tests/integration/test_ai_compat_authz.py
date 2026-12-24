# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — AI Optimisation Session Cross-User Authorisation Tests
"""Two-token authorisation tests for /api/v3/ai/* optimisation sessions.

`start_session` stamps the caller as owner of a server-generated session id.
Before the ownership fix `/session/update`, `/session/end` and
`/session/{id}/status` resolved the session by its id alone behind the global
``AuthMiddleware``: any authenticated account could read another's session
(goal + owner id), adjust its protocol, and end (delete) it. These tests pin
the boundary — a foreign session id is indistinguishable from a missing one
(404 for update/end, inactive for status; no existence oracle). Profiles are
keyed by the account id and the `profile/{id}` path is decorative — a caller
only ever sees their own profile.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import fluctara.api.v1.aicompat as ai_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET

_E = "/api/v3/ai"
_BIO = {"focus_score": 60.0, "eeg_beta": 30.0, "eeg_gamma": 10.0}


@pytest.fixture
def app_client(app: FastAPI) -> Iterator[TestClient]:
    """Leave the client anonymous unless a request supplies its own bearer token."""
    try:
        yield TestClient(app)
    finally:
        for user in ("alice", "bob"):
            ai_module.erase_user_data(user)


def _auth(uid: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_token(uid, _AUTH_SECRET)}"}


def _alice_session(client: TestClient, goal: str = "focus") -> str:
    r = client.post(f"{_E}/session/start", json={"goal": goal}, headers=_auth("alice"))
    assert r.status_code == 200
    sid: str = r.json()["session_id"]
    return sid


class TestStatusConfinement:
    def test_foreign_status_is_inactive_no_leak(self, app_client: TestClient) -> None:
        sid = _alice_session(app_client)
        r = app_client.get(f"{_E}/session/{sid}/status", headers=_auth("bob"))
        assert r.status_code == 200
        body = r.json()
        # No goal / owner id leaked — folds into the same shape a missing id gives.
        assert body == {"session_id": sid, "active": False}

    def test_owner_sees_own_status(self, app_client: TestClient) -> None:
        sid = _alice_session(app_client)
        r = app_client.get(f"{_E}/session/{sid}/status", headers=_auth("alice"))
        assert r.status_code == 200
        body = r.json()
        assert body["active"] is True
        assert body["goal"] == "focus"
        assert body["user_id"] == "alice"

    def test_foreign_and_missing_status_identical(self, app_client: TestClient) -> None:
        sid = _alice_session(app_client)
        foreign = app_client.get(f"{_E}/session/{sid}/status", headers=_auth("bob")).json()
        missing = app_client.get(f"{_E}/session/ghost/status", headers=_auth("bob")).json()
        assert foreign["active"] == missing["active"] is False


class TestUpdateConfinement:
    def test_foreign_cannot_update_another_users_session(
        self, app_client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        sid = _alice_session(app_client)
        grant_biometrics("bob")
        r = app_client.post(
            f"{_E}/session/update",
            json={"session_id": sid, "current_biometrics": _BIO},
            headers=_auth("bob"),
        )
        assert r.status_code == 404

    def test_owner_can_update_own_session(
        self, app_client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        sid = _alice_session(app_client)
        grant_biometrics("bob")
        denied = app_client.post(
            f"{_E}/session/update",
            json={"session_id": sid, "current_biometrics": _BIO},
            headers=_auth("alice"),
        )
        assert denied.status_code == 403
        assert denied.json()["detail"]["reason"] == "missing_grant"
        grant_biometrics("alice")
        r = app_client.post(
            f"{_E}/session/update",
            json={"session_id": sid, "current_biometrics": _BIO},
            headers=_auth("alice"),
        )
        assert r.status_code == 200
        assert r.json()["adjustments"] == 1

    def test_foreign_update_does_not_mutate(
        self, app_client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        sid = _alice_session(app_client)
        grant_biometrics("bob")
        grant_biometrics("alice")
        foreign = app_client.post(
            f"{_E}/session/update",
            json={"session_id": sid, "current_biometrics": _BIO},
            headers=_auth("bob"),
        )
        assert foreign.status_code == 404
        # Alice's session is untouched — her first update is still adjustment #1.
        owner = app_client.post(
            f"{_E}/session/update",
            json={"session_id": sid, "current_biometrics": _BIO},
            headers=_auth("alice"),
        )
        assert owner.json()["adjustments"] == 1


class TestEndConfinement:
    def test_foreign_cannot_end_another_users_session(
        self, app_client: TestClient, grant_biometrics: Callable[[str], None]
    ) -> None:
        sid = _alice_session(app_client)
        grant_biometrics("bob")
        grant_biometrics("alice")
        # Bob's own grant cannot authorise ending Alice's session.
        assert (
            app_client.post(
                f"{_E}/session/end",
                json={"session_id": sid, "final_biometrics": _BIO},
                headers=_auth("bob"),
            ).status_code
            == 404
        )
        # Alice's session survived — she can still end it herself.
        assert (
            app_client.post(
                f"{_E}/session/end",
                json={"session_id": sid, "final_biometrics": _BIO},
                headers=_auth("alice"),
            ).status_code
            == 200
        )


class TestUnauthenticated:
    def test_start_requires_authentication(self, app_client: TestClient) -> None:
        assert app_client.post(f"{_E}/session/start", json={"goal": "focus"}).status_code == 401

    def test_status_requires_authentication(self, app_client: TestClient) -> None:
        assert app_client.get(f"{_E}/session/anything/status").status_code == 401

    def test_update_requires_authentication(self, app_client: TestClient) -> None:
        r = app_client.post(
            f"{_E}/session/update",
            json={"session_id": "x", "current_biometrics": _BIO},
        )
        assert r.status_code == 401

    def test_end_requires_authentication(self, app_client: TestClient) -> None:
        r = app_client.post(
            f"{_E}/session/end",
            json={"session_id": "x", "final_biometrics": _BIO},
        )
        assert r.status_code == 401
