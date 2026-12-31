# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cloud Sync Compat Route Isolation Tests
"""Per-account isolation for the /api/v3/cloud/* compat routes.

The cloud session, backups, and protocol ratings must each be scoped to the
bearer-token subject. A single process-global session (the earlier design) let
one caller's ``/login`` evict another's, misattributed every backup to whoever
logged in last, and let one caller's ``/logout`` sign everyone out. These tests
interleave two distinct authenticated callers so that global-session
cross-contamination would be observable, and confirm the public protocol browse
does not leak the sharer's account id.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.cloudcompat as cloud_module
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def app_client() -> TestClient:
    return TestClient(create_app())


def _as(app_client: TestClient, user_id: str) -> TestClient:
    c = TestClient(app_client.app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    cloud_module._sessions.clear()
    cloud_module._backups.clear()
    cloud_module._protocols.clear()
    cloud_module._ratings.clear()


def _backup(client: TestClient, session_id: str) -> None:
    r = client.post(
        "/api/v3/cloud/backup",
        json={"session_id": session_id, "session_data": {"marker": session_id}},
    )
    assert r.status_code == 200, r.text


class TestSessionIsolation:
    def test_login_and_status_are_per_account(self, app_client: TestClient) -> None:
        alice, bob = _as(app_client, "alice"), _as(app_client, "bob")
        alice.post("/api/v3/cloud/login", json={})
        # Bob never logged in: his own status must be logged-out even though
        # Alice is active.
        assert alice.get("/api/v3/cloud/status").json() == {
            "logged_in": True,
            "user_id": "alice",
        }
        assert bob.get("/api/v3/cloud/status").json() == {
            "logged_in": False,
            "user_id": None,
        }

    def test_one_logout_does_not_sign_the_other_out(self, app_client: TestClient) -> None:
        alice, bob = _as(app_client, "alice"), _as(app_client, "bob")
        alice.post("/api/v3/cloud/login", json={})
        bob.post("/api/v3/cloud/login", json={})
        bob.post("/api/v3/cloud/logout")
        # Alice's session survives bob's logout.
        assert alice.get("/api/v3/cloud/status").json()["logged_in"] is True
        assert bob.get("/api/v3/cloud/status").json()["logged_in"] is False
        # And bob, now logged out, is refused a login-gated route.
        assert (
            bob.post(
                "/api/v3/cloud/backup", json={"session_id": "x", "session_data": {}}
            ).status_code
            == 401
        )

    def test_login_gate_is_not_opened_by_another_users_login(self, app_client: TestClient) -> None:
        alice, bob = _as(app_client, "alice"), _as(app_client, "bob")
        alice.post("/api/v3/cloud/login", json={})
        # Bob has not logged in; Alice being logged in must not open his gate.
        assert (
            bob.post(
                "/api/v3/cloud/backup", json={"session_id": "x", "session_data": {}}
            ).status_code
            == 401
        )


class TestBackupOwnership:
    """Check that session switches preserve the caller's backup history."""

    def test_backup_after_another_login_is_attributed_to_the_caller(
        self, app_client: TestClient
    ) -> None:
        """Alice's backup remains hers after Bob signs in."""
        alice, bob = _as(app_client, "alice"), _as(app_client, "bob")
        alice.post("/api/v3/cloud/login", json={})
        bob.post("/api/v3/cloud/login", json={})
        _backup(alice, "alice_after_bob_login")
        backups = alice.get("/api/v3/cloud/backups").json()["backups"]
        assert [(b["owner"], b["session_id"]) for b in backups] == [
            ("alice", "alice_after_bob_login")
        ]
        assert bob.get("/api/v3/cloud/backups").json()["backups"] == []

    def test_each_caller_sees_only_its_own_backups(self, app_client: TestClient) -> None:
        alice, bob = _as(app_client, "alice"), _as(app_client, "bob")
        alice.post("/api/v3/cloud/login", json={})
        bob.post("/api/v3/cloud/login", json={})
        _backup(alice, "alice_1")
        _backup(bob, "bob_1")
        _backup(alice, "alice_2")
        alice_ids = {b["session_id"] for b in alice.get("/api/v3/cloud/backups").json()["backups"]}
        bob_ids = {b["session_id"] for b in bob.get("/api/v3/cloud/backups").json()["backups"]}
        assert alice_ids == {"alice_1", "alice_2"}
        assert bob_ids == {"bob_1"}


class TestRatingAttribution:
    """Keep shared protocol ratings attached to the accounts that submit them."""

    def test_rating_records_the_caller_as_rater(self, app_client: TestClient) -> None:
        """The retained rating names the account that made the request."""
        alice, bob = _as(app_client, "alice"), _as(app_client, "bob")
        alice.post("/api/v3/cloud/login", json={})
        bob.post("/api/v3/cloud/login", json={})
        pid = alice.post(
            "/api/v3/cloud/protocols/share",
            json={
                "name": "P",
                "description": "x",
                "goal": "focus",
                "parameters": {},
                "privacy": "public",
            },
        ).json()["protocol_id"]
        bob.post("/api/v3/cloud/protocols/rate", json={"protocol_id": pid, "rating": 5})
        ratings = cloud_module._ratings.for_target(pid)
        assert list(ratings) == ["bob"]
        assert ratings["bob"]["rater"] == "bob"


class TestBrowseDoesNotLeakOwner:
    def test_public_browse_omits_the_sharer_account_id(self, app_client: TestClient) -> None:
        alice = _as(app_client, "alice")
        alice.post("/api/v3/cloud/login", json={})
        alice.post(
            "/api/v3/cloud/protocols/share",
            json={
                "name": "Shared",
                "description": "x",
                "goal": "focus",
                "parameters": {},
                "privacy": "public",
            },
        )
        bob = _as(app_client, "bob")
        protocols = bob.get("/api/v3/cloud/protocols/browse").json()["protocols"]
        assert protocols
        assert all("owner" not in p for p in protocols)


class TestActiveUsersCountsSessions:
    def test_active_users_reflects_all_logged_in_accounts(
        self, app_client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The count spans accounts, so an operator reads it; members are refused."""
        alice, bob = _as(app_client, "alice"), _as(app_client, "bob")
        assert bob.get("/api/v3/cloud/insights").status_code == 403
        monkeypatch.setenv(OPERATOR_ENV, "cloud-platform-operator")
        operator = _as(app_client, "cloud-platform-operator")
        assert operator.get("/api/v3/cloud/insights").json()["active_users"] == 0
        alice.post("/api/v3/cloud/login", json={})
        bob.post("/api/v3/cloud/login", json={})
        assert operator.get("/api/v3/cloud/insights").json()["active_users"] == 2
        bob.post("/api/v3/cloud/logout")
        assert operator.get("/api/v3/cloud/insights").json()["active_users"] == 1
