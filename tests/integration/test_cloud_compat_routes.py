# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cloud Sync Compat Routes Tests
"""Integration tests for the 9 /api/v3/cloud/* compat routes."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.cloudcompat as cloud_module
from fluctara.platform.auth import create_token
from fluctara.platform.roles import OPERATOR_ENV
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    cloud_module._sessions.clear()
    cloud_module._backups.clear()
    cloud_module._protocols.clear()
    cloud_module._ratings.clear()


def _as(user_id: str) -> TestClient:
    """Return a client authenticated as ``user_id``."""
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


def _login(client: TestClient, user_id: str = "alice") -> None:
    r = client.post("/api/v3/cloud/login", json={"user_id": user_id, "email": "a@x.example"})
    assert r.status_code == 200


def _client_as(app_client: TestClient, user_id: str) -> TestClient:
    """A client on the same app authenticated as ``user_id``.

    The cloud login derives its identity from the bearer token, so testing
    cross-user isolation means using distinct authenticated callers.
    """
    c = TestClient(app_client.app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


class TestLoginLogoutStatus:
    def test_login_success(self, client: TestClient) -> None:
        # A body user_id is ignored; the cloud session belongs to the token user.
        r = client.post("/api/v3/cloud/login", json={"user_id": "alice", "email": "a@x.example"})
        assert r.status_code == 200
        body = r.json()
        assert body["success"] is True
        assert body["user_id"] == "test_user"
        assert body["email"] == "a@x.example"

    def test_login_no_email(self, client: TestClient) -> None:
        r = client.post("/api/v3/cloud/login", json={"user_id": "bob"})
        assert r.status_code == 200
        assert r.json()["email"] is None

    def test_login_ignores_body_user_id(self, client: TestClient) -> None:
        # The body user_id is no longer part of the contract; an empty one is
        # simply ignored and the token still drives the session.
        r = client.post("/api/v3/cloud/login", json={"user_id": ""})
        assert r.status_code == 200
        assert r.json()["user_id"] == "test_user"

    def test_logout(self, client: TestClient) -> None:
        _login(client)
        r = client.post("/api/v3/cloud/logout")
        assert r.status_code == 200
        assert r.json() == {"success": True}
        assert cloud_module._sessions == {}

    def test_status_logged_out(self, client: TestClient) -> None:
        r = client.get("/api/v3/cloud/status")
        body = r.json()
        assert body["logged_in"] is False
        assert body["user_id"] is None

    def test_status_logged_in(self, client: TestClient) -> None:
        _login(client, "alice")
        body = client.get("/api/v3/cloud/status").json()
        assert body["logged_in"] is True
        assert body["user_id"] == "test_user"


class TestBackup:
    def test_backup_requires_login(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/cloud/backup",
            json={"session_id": "s1", "session_data": {"k": "v"}},
        )
        assert r.status_code == 401

    def test_backup_success(self, client: TestClient) -> None:
        _login(client)
        r = client.post(
            "/api/v3/cloud/backup",
            json={
                "session_id": "s_001",
                "session_data": {"protocol": "focus", "duration_min": 30},
                "encrypt": True,
            },
        )
        assert r.status_code == 200
        body = r.json()
        assert body["session_id"] == "s_001"
        assert body["encrypted"] is True
        assert "backup_id" in body

    def test_get_backups_requires_login(self, client: TestClient) -> None:
        r = client.get("/api/v3/cloud/backups")
        assert r.status_code == 401

    def test_get_backups_returns_owned(self, client: TestClient) -> None:
        _login(client, "alice")
        client.post(
            "/api/v3/cloud/backup",
            json={"session_id": "s1", "session_data": {}},
        )
        client.post(
            "/api/v3/cloud/backup",
            json={"session_id": "s2", "session_data": {}},
        )
        body = client.get("/api/v3/cloud/backups").json()
        assert len(body["backups"]) == 2

    def test_get_backups_isolation_between_users(self, client: TestClient) -> None:
        # Identity comes from the token, so two distinct authenticated callers
        # must back up to keep the per-user isolation observable.
        alice = _client_as(client, "alice")
        bob = _client_as(client, "bob")
        _login(alice)
        alice.post("/api/v3/cloud/backup", json={"session_id": "s_a", "session_data": {}})
        _login(bob)
        bob.post("/api/v3/cloud/backup", json={"session_id": "s_b", "session_data": {}})
        body = bob.get("/api/v3/cloud/backups").json()
        assert len(body["backups"]) == 1
        assert body["backups"][0]["session_id"] == "s_b"

    def test_get_backups_limit(self, client: TestClient) -> None:
        _login(client)
        for i in range(5):
            client.post(
                "/api/v3/cloud/backup",
                json={"session_id": f"s{i}", "session_data": {}},
            )
        body = client.get("/api/v3/cloud/backups", params={"limit": 2}).json()
        assert len(body["backups"]) == 2

    def test_get_backups_invalid_limit(self, client: TestClient) -> None:
        _login(client)
        r = client.get("/api/v3/cloud/backups", params={"limit": 0})
        assert r.status_code == 422


class TestProtocolShare:
    def _share_payload(self, **overrides: object) -> dict[str, object]:
        body: dict[str, object] = {
            "name": "Morning Focus",
            "description": "30-minute morning focus protocol",
            "goal": "focus",
            "parameters": {"duration_min": 30, "intensity": 0.7},
            "tags": ["morning", "focus"],
            "privacy": "public",
        }
        body.update(overrides)
        return body

    def test_share_requires_login(self, client: TestClient) -> None:
        r = client.post("/api/v3/cloud/protocols/share", json=self._share_payload())
        assert r.status_code == 401

    def test_share_success(self, client: TestClient) -> None:
        _login(client)
        r = client.post("/api/v3/cloud/protocols/share", json=self._share_payload())
        assert r.status_code == 200
        body = r.json()
        assert body["name"] == "Morning Focus"
        assert body["privacy"] == "public"
        assert "protocol_id" in body

    def test_share_invalid_privacy(self, client: TestClient) -> None:
        _login(client)
        r = client.post(
            "/api/v3/cloud/protocols/share",
            json=self._share_payload(privacy="restricted"),
        )
        assert r.status_code == 400

    def test_share_empty_name(self, client: TestClient) -> None:
        _login(client)
        r = client.post("/api/v3/cloud/protocols/share", json=self._share_payload(name=""))
        assert r.status_code == 422

    def test_share_name_too_long(self, client: TestClient) -> None:
        _login(client)
        r = client.post("/api/v3/cloud/protocols/share", json=self._share_payload(name="x" * 200))
        assert r.status_code == 422

    def test_share_friends_privacy(self, client: TestClient) -> None:
        _login(client)
        r = client.post(
            "/api/v3/cloud/protocols/share",
            json=self._share_payload(privacy="friends"),
        )
        assert r.status_code == 200


class TestProtocolBrowse:
    def test_browse_empty(self, client: TestClient) -> None:
        body = client.get("/api/v3/cloud/protocols/browse").json()
        assert body["total"] == 0
        assert body["protocols"] == []

    def test_browse_only_public(self, client: TestClient) -> None:
        _login(client)
        client.post(
            "/api/v3/cloud/protocols/share",
            json={
                "name": "Public",
                "description": "x",
                "goal": "focus",
                "parameters": {},
                "privacy": "public",
            },
        )
        client.post(
            "/api/v3/cloud/protocols/share",
            json={
                "name": "Private",
                "description": "x",
                "goal": "focus",
                "parameters": {},
                "privacy": "private",
            },
        )
        body = client.get("/api/v3/cloud/protocols/browse").json()
        assert body["total"] == 1
        assert body["protocols"][0]["name"] == "Public"

    def test_browse_filter_by_goal(self, client: TestClient) -> None:
        _login(client)
        client.post(
            "/api/v3/cloud/protocols/share",
            json={
                "name": "Focus 1",
                "description": "x",
                "goal": "focus",
                "parameters": {},
                "privacy": "public",
            },
        )
        client.post(
            "/api/v3/cloud/protocols/share",
            json={
                "name": "Sleep 1",
                "description": "x",
                "goal": "sleep",
                "parameters": {},
                "privacy": "public",
            },
        )
        body = client.get("/api/v3/cloud/protocols/browse", params={"goal": "sleep"}).json()
        assert body["total"] == 1
        assert body["protocols"][0]["goal"] == "sleep"

    def test_browse_pagination(self, client: TestClient) -> None:
        _login(client)
        for i in range(5):
            client.post(
                "/api/v3/cloud/protocols/share",
                json={
                    "name": f"P{i}",
                    "description": "x",
                    "goal": "focus",
                    "parameters": {},
                    "privacy": "public",
                },
            )
        body = client.get("/api/v3/cloud/protocols/browse", params={"limit": 2, "offset": 1}).json()
        assert body["total"] == 5
        assert len(body["protocols"]) == 2

    def test_browse_invalid_offset(self, client: TestClient) -> None:
        r = client.get("/api/v3/cloud/protocols/browse", params={"offset": -1})
        assert r.status_code == 422


class TestProtocolRate:
    def _share(self, client: TestClient) -> str:
        r = client.post(
            "/api/v3/cloud/protocols/share",
            json={
                "name": "P",
                "description": "x",
                "goal": "focus",
                "parameters": {},
                "privacy": "public",
            },
        )
        pid: str = r.json()["protocol_id"]
        return pid

    def test_rate_requires_login(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/cloud/protocols/rate",
            json={"protocol_id": "p1", "rating": 5},
        )
        assert r.status_code == 401

    def test_rate_unknown_protocol(self, client: TestClient) -> None:
        _login(client)
        r = client.post(
            "/api/v3/cloud/protocols/rate",
            json={"protocol_id": "no-such", "rating": 5},
        )
        assert r.status_code == 404

    def test_rate_success(self, client: TestClient) -> None:
        _login(client)
        pid = self._share(client)
        r = client.post(
            "/api/v3/cloud/protocols/rate",
            json={"protocol_id": pid, "rating": 4, "review": "Good"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["rating"] == 4
        assert body["average_rating"] == 4.0
        assert body["rating_count"] == 1

    def test_rating_again_replaces_the_first(self, client: TestClient) -> None:
        """One account, one rating: repeating cannot move the average."""
        _login(client)
        pid = self._share(client)
        client.post("/api/v3/cloud/protocols/rate", json={"protocol_id": pid, "rating": 5})
        body = client.post(
            "/api/v3/cloud/protocols/rate", json={"protocol_id": pid, "rating": 3}
        ).json()
        assert body["average_rating"] == 3.0
        assert body["rating_count"] == 1

    def test_two_accounts_average_their_ratings(self, client: TestClient) -> None:
        """Different accounts each count once."""
        _login(client)
        pid = self._share(client)
        client.post("/api/v3/cloud/protocols/rate", json={"protocol_id": pid, "rating": 5})
        other = _as("rater-two")
        other.post("/api/v3/cloud/login", json={})
        body = other.post(
            "/api/v3/cloud/protocols/rate", json={"protocol_id": pid, "rating": 3}
        ).json()
        assert body["average_rating"] == 4.0
        assert body["rating_count"] == 2

    def test_rate_invalid_rating(self, client: TestClient) -> None:
        _login(client)
        pid = self._share(client)
        r = client.post(
            "/api/v3/cloud/protocols/rate",
            json={"protocol_id": pid, "rating": 6},
        )
        assert r.status_code == 422


class TestInsights:
    def test_insights_are_operator_only(
        self, client: TestClient, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Shared protocols and open sessions are counted across the platform."""
        assert client.get("/api/v3/cloud/insights").status_code == 403
        monkeypatch.setenv(OPERATOR_ENV, "cloud-operator")
        body = _as("cloud-operator").get("/api/v3/cloud/insights").json()
        assert body["total_protocols_shared"] == 0
        assert body["public_protocols"] == 0
        assert body["total_ratings"] == 0
        assert body["community_avg_rating"] == 0.0
        assert body["active_users"] == 0

    def test_insights_with_data(self, client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setenv(OPERATOR_ENV, "cloud-operator")
        _login(client)
        client.post(
            "/api/v3/cloud/protocols/share",
            json={
                "name": "P1",
                "description": "x",
                "goal": "focus",
                "parameters": {},
                "privacy": "public",
            },
        )
        client.post(
            "/api/v3/cloud/protocols/share",
            json={
                "name": "P2",
                "description": "x",
                "goal": "focus",
                "parameters": {},
                "privacy": "private",
            },
        )
        pid = list(cloud_module._protocols.keys())[0]
        client.post("/api/v3/cloud/protocols/rate", json={"protocol_id": pid, "rating": 5})
        body = _as("cloud-operator").get("/api/v3/cloud/insights").json()
        assert body["total_protocols_shared"] == 2
        assert body["public_protocols"] == 1
        assert body["total_ratings"] == 1
        assert body["community_avg_rating"] == 5.0
        assert body["active_users"] == 1
