# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Auth v3 Compat Routes Tests
"""Integration tests for the 11 /api/v3/auth/* compat routes.

The v3 compat routes issue real fluctara JWTs via create_token, so the
returned access_token can be used as the global Authorization bearer.
The default test fixture token registers a "test_user" subject so all
non-protected routes pass through the global middleware; protected
routes (/me, /upgrade, etc.) require the v3-issued JWT to map back to
a registered user.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

import fluctara.api.v1.authv3compat as auth_module
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(create_app())
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def reset_state() -> None:
    auth_module._users.clear()
    auth_module._username_index.clear()
    auth_module._email_index.clear()
    auth_module._refresh_tokens.clear()
    auth_module._subject_index.clear()


def _register(
    client: TestClient,
    username: str = "alice",
    email: str = "alice@example.test",
    password: str = "secret123",
) -> None:
    r = client.post(
        "/api/v3/auth/register",
        json={"username": username, "email": email, "password": password},
    )
    assert r.status_code == 200, r.text


def _login(
    client: TestClient,
    username: str = "alice",
    password: str = "secret123",
) -> tuple[str, str]:
    r = client.post("/api/v3/auth/login", json={"username": username, "password": password})
    assert r.status_code == 200, r.text
    body = r.json()
    return body["access_token"], body["refresh_token"]


def _auth_headers(access: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access}"}


class TestRegister:
    def test_register_success(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/auth/register",
            json={"username": "bob", "email": "bob@x.test", "password": "secret123"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["message"] == "Account created successfully"
        assert body["user"]["username"] == "bob"
        assert body["user"]["tier"] == "free"
        assert body["user"]["roles"] == ["user"]

    def test_register_duplicate_username(self, client: TestClient) -> None:
        _register(client)
        r = client.post(
            "/api/v3/auth/register",
            json={
                "username": "alice",
                "email": "alice2@x.test",
                "password": "secret123",
            },
        )
        assert r.status_code == 400
        assert "Username already exists" in r.json()["detail"]

    def test_register_duplicate_email(self, client: TestClient) -> None:
        _register(client)
        r = client.post(
            "/api/v3/auth/register",
            json={
                "username": "alice2",
                "email": "alice@example.test",
                "password": "secret123",
            },
        )
        assert r.status_code == 400
        assert "Email already registered" in r.json()["detail"]

    def test_register_short_username(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/auth/register",
            json={"username": "ab", "email": "x@y.test", "password": "secret123"},
        )
        assert r.status_code == 422

    def test_register_short_password(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/auth/register",
            json={"username": "ccc", "email": "x@y.test", "password": "abc"},
        )
        assert r.status_code == 422


class TestLogin:
    def test_login_success(self, client: TestClient) -> None:
        _register(client)
        r = client.post(
            "/api/v3/auth/login",
            json={"username": "alice", "password": "secret123"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["token_type"] == "bearer"
        assert "access_token" in body
        assert "refresh_token" in body
        assert body["expires_in"] == 3600
        assert body["user"]["username"] == "alice"

    def test_login_wrong_password(self, client: TestClient) -> None:
        _register(client)
        r = client.post(
            "/api/v3/auth/login",
            json={"username": "alice", "password": "wrong"},
        )
        assert r.status_code == 401

    def test_login_unknown_user(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/auth/login",
            json={"username": "nobody", "password": "secret123"},
        )
        assert r.status_code == 401


class TestLogoutRefresh:
    def test_logout_with_token(self, client: TestClient) -> None:
        _register(client)
        _, refresh = _login(client)
        r = client.post("/api/v3/auth/logout", json={"refresh_token": refresh})
        assert r.status_code == 200
        assert r.json() == {"message": "Logged out successfully"}
        assert refresh not in auth_module._refresh_tokens

    def test_logout_without_token(self, client: TestClient) -> None:
        r = client.post("/api/v3/auth/logout", json={})
        assert r.status_code == 200

    def test_logout_unknown_token(self, client: TestClient) -> None:
        r = client.post("/api/v3/auth/logout", json={"refresh_token": "no-such-token"})
        assert r.status_code == 200

    def test_refresh_success(self, client: TestClient) -> None:
        _register(client)
        _, refresh_old = _login(client)
        r = client.post("/api/v3/auth/refresh", json={"refresh_token": refresh_old})
        assert r.status_code == 200
        body = r.json()
        assert "access_token" in body
        assert body["refresh_token"] != refresh_old
        assert refresh_old not in auth_module._refresh_tokens

    def test_refresh_invalid(self, client: TestClient) -> None:
        r = client.post("/api/v3/auth/refresh", json={"refresh_token": "invalid-token"})
        assert r.status_code == 401

    def test_refresh_inactive_user(self, client: TestClient) -> None:
        _register(client)
        _, refresh_old = _login(client)
        auth_module._users["alice"]["is_active"] = False
        r = client.post("/api/v3/auth/refresh", json={"refresh_token": refresh_old})
        assert r.status_code == 401


class TestMe:
    def test_get_me_success(self, client: TestClient) -> None:
        _register(client)
        access, _ = _login(client)
        r = client.get("/api/v3/auth/me", headers=_auth_headers(access))
        assert r.status_code == 200
        body = r.json()
        assert body["username"] == "alice"
        assert body["tier"] == "free"
        assert body["preferences"] == {}

    def test_get_me_unknown_user(self, client: TestClient) -> None:
        # Use a token signed for a user that was never registered.
        bogus = create_token("ghost", _AUTH_SECRET)
        r = client.get("/api/v3/auth/me", headers=_auth_headers(bogus))
        assert r.status_code == 404

    def test_get_me_inactive(self, client: TestClient) -> None:
        _register(client)
        access, _ = _login(client)
        auth_module._users["alice"]["is_active"] = False
        r = client.get("/api/v3/auth/me", headers=_auth_headers(access))
        assert r.status_code == 401

    def test_update_me_full(self, client: TestClient) -> None:
        _register(client)
        access, _ = _login(client)
        r = client.put(
            "/api/v3/auth/me",
            json={
                "display_name": "Alice Wonderland",
                "timezone": "Europe/Zurich",
                "preferences": {"theme": "dark"},
            },
            headers=_auth_headers(access),
        )
        assert r.status_code == 200
        assert r.json()["user"]["display_name"] == "Alice Wonderland"
        assert auth_module._users["alice"]["timezone"] == "Europe/Zurich"
        assert auth_module._users["alice"]["preferences"] == {"theme": "dark"}

    def test_update_me_only_timezone(self, client: TestClient) -> None:
        _register(client)
        access, _ = _login(client)
        r = client.put(
            "/api/v3/auth/me",
            json={"timezone": "UTC"},
            headers=_auth_headers(access),
        )
        assert r.status_code == 200
        assert auth_module._users["alice"]["timezone"] == "UTC"
        assert auth_module._users["alice"]["preferences"] == {}

    def test_update_me_only_preferences(self, client: TestClient) -> None:
        _register(client)
        access, _ = _login(client)
        r = client.put(
            "/api/v3/auth/me",
            json={"preferences": {"colour": "amber"}},
            headers=_auth_headers(access),
        )
        assert r.status_code == 200
        assert auth_module._users["alice"]["preferences"] == {"colour": "amber"}
        assert auth_module._users["alice"]["timezone"] is None

    def test_update_me_unknown_user(self, client: TestClient) -> None:
        bogus = create_token("ghost", _AUTH_SECRET)
        r = client.put(
            "/api/v3/auth/me",
            json={"display_name": "x"},
            headers=_auth_headers(bogus),
        )
        assert r.status_code == 404


class TestPassword:
    def test_change_password_success(self, client: TestClient) -> None:
        _register(client)
        access, _ = _login(client)
        r = client.put(
            "/api/v3/auth/me/password",
            json={"current_password": "secret123", "new_password": "newpass456"},
            headers=_auth_headers(access),
        )
        assert r.status_code == 200
        # Login with new password works
        r2 = client.post(
            "/api/v3/auth/login",
            json={"username": "alice", "password": "newpass456"},
        )
        assert r2.status_code == 200

    def test_change_password_wrong_current(self, client: TestClient) -> None:
        _register(client)
        access, _ = _login(client)
        r = client.put(
            "/api/v3/auth/me/password",
            json={"current_password": "wrong", "new_password": "newpass456"},
            headers=_auth_headers(access),
        )
        assert r.status_code == 400

    def test_change_password_short(self, client: TestClient) -> None:
        _register(client)
        access, _ = _login(client)
        r = client.put(
            "/api/v3/auth/me/password",
            json={"current_password": "secret123", "new_password": "abc"},
            headers=_auth_headers(access),
        )
        assert r.status_code == 422


class TestTierEndpoints:
    def test_tier_map_shape(self, client: TestClient) -> None:
        body = client.get("/api/v3/auth/tier-map").json()
        assert "feature_gates" in body
        assert body["tier_order"] == ["free", "starter", "pro", "enterprise"]
        assert body["feature_gates"]["basic_protocols"] == "free"
        assert body["feature_gates"]["ai_coach"] == "pro"

    def test_tier_info_shape(self, client: TestClient) -> None:
        body = client.get("/api/v3/auth/tier-info").json()
        assert {"free", "starter", "pro", "enterprise"} == set(body["tiers"].keys())
        assert body["tiers"]["pro"]["price_chf_per_month"] == 29.0
        for t in body["tiers"].values():
            assert {
                "name",
                "price_chf_per_month",
                "max_sessions_per_week",
                "features",
            } <= set(t.keys())


class TestUpgrade:
    def test_upgrade_success(self, client: TestClient) -> None:
        _register(client)
        access, _ = _login(client)
        r = client.post(
            "/api/v3/auth/upgrade",
            json={"target_tier": "pro"},
            headers=_auth_headers(access),
        )
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "pending"
        assert body["current_tier"] == "free"
        assert body["requested_tier"] == "pro"

    def test_upgrade_invalid_tier(self, client: TestClient) -> None:
        _register(client)
        access, _ = _login(client)
        r = client.post(
            "/api/v3/auth/upgrade",
            json={"target_tier": "platinum"},
            headers=_auth_headers(access),
        )
        assert r.status_code == 400

    def test_upgrade_unknown_user(self, client: TestClient) -> None:
        bogus = create_token("ghost", _AUTH_SECRET)
        r = client.post(
            "/api/v3/auth/upgrade",
            json={"target_tier": "pro"},
            headers=_auth_headers(bogus),
        )
        assert r.status_code == 404


class TestSessionUsage:
    def test_session_usage_authenticated(self, client: TestClient) -> None:
        _register(client)
        access, _ = _login(client)
        body = client.get("/api/v3/auth/session-usage", headers=_auth_headers(access)).json()
        assert body["allowed"] is True
        assert body["tier"] == "free"
        assert body["used"] == 0
        assert body["limit"] == 5

    def test_session_usage_pro_unlimited(self, client: TestClient) -> None:
        _register(client)
        access, _ = _login(client)
        auth_module._users["alice"]["tier"] = "pro"
        body = client.get("/api/v3/auth/session-usage", headers=_auth_headers(access)).json()
        assert body["limit"] == "unlimited"
        assert body["tier"] == "pro"

    def test_session_usage_guest_fallback(self, client: TestClient) -> None:
        # The default fixture token (test_user) is not registered as a v3 user,
        # so the route falls back to the guest defaults.
        body = client.get("/api/v3/auth/session-usage").json()
        assert body["tier"] == "free"
        assert body["allowed"] is True
        assert body["limit"] == 5


class TestBadInputRejection:
    """Non-string / malformed bodies must reject with 422, never 500.

    Pins the robustness-cluster contract (bad input → validation error)
    for the bodies FastAPI parses on this surface.
    """

    def test_refresh_non_string_token_is_422(self, client: TestClient) -> None:
        r = client.post("/api/v3/auth/refresh", json={"refresh_token": 12345})
        assert r.status_code == 422

    def test_refresh_missing_token_is_422(self, client: TestClient) -> None:
        r = client.post("/api/v3/auth/refresh", json={})
        assert r.status_code == 422

    def test_logout_non_string_token_is_422(self, client: TestClient) -> None:
        r = client.post("/api/v3/auth/logout", json={"refresh_token": {"nested": True}})
        assert r.status_code == 422

    def test_upgrade_non_string_tier_is_422(self, client: TestClient) -> None:
        _register(client)
        access, _ = _login(client)
        r = client.post(
            "/api/v3/auth/upgrade",
            json={"target_tier": ["pro"]},
            headers=_auth_headers(access),
        )
        assert r.status_code == 422

    def test_login_non_string_credentials_are_422(self, client: TestClient) -> None:
        r = client.post("/api/v3/auth/login", json={"username": 1, "password": 2})
        assert r.status_code == 422


class TestConstantTimePasswordCompare:
    """The stored digest is compared via hmac.compare_digest (no early exit).

    Behavioural pins: correct password still authenticates, wrong password
    still rejects — through the shared `_password_matches` helper both
    /login and /me/password now use.
    """

    def test_password_matches_true_and_false(self, client: TestClient) -> None:
        _register(client)
        user = auth_module._users["alice"]
        assert auth_module._password_matches(user, "secret123") is True
        assert auth_module._password_matches(user, "secret124") is False
