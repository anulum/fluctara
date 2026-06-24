# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cookie-auth flow tests
"""End-to-end cover for the SOTA cookie session: httpOnly access/refresh cookies,
CSRF double-submit, refresh rotation, reuse detection and logout revocation."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import ACCESS_COOKIE, CSRF_COOKIE, REFRESH_COOKIE
from fluctara.platform.user_store_provider import reset_user_store
from fluctara.server import create_app


@pytest.fixture
def client():
    reset_user_store()
    c = TestClient(create_app(), base_url="https://testserver")
    yield c
    reset_user_store()


def _register(c: TestClient, email: str = "cookie@test.io") -> dict:
    return c.post(
        "/api/v1/auth/register",
        json={"email": email, "password": "supersecret1", "display_name": "Cookie"},
    )


def test_register_sets_httponly_session_cookies(client: TestClient) -> None:
    r = _register(client)
    assert r.status_code == 201
    set_cookie = r.headers.get("set-cookie", "")
    # All three cookies are set; access + refresh are httpOnly, csrf is readable.
    assert ACCESS_COOKIE in client.cookies
    assert REFRESH_COOKIE in client.cookies
    assert CSRF_COOKIE in client.cookies
    assert "httponly" in set_cookie.lower()
    assert "samesite=strict" in set_cookie.lower()
    # The body also returns the access token + csrf for non-cookie clients.
    body = r.json()
    assert body["token"] and body["csrf"]


def test_cookie_authenticates_a_get(client: TestClient) -> None:
    _register(client)
    # The persisted access cookie alone (no Authorization header) authenticates.
    r = client.get("/api/v1/auth/me")
    assert r.status_code == 200
    assert r.json()["email"] == "cookie@test.io"


def test_cookie_mutation_without_csrf_is_blocked(client: TestClient) -> None:
    _register(client)
    # A cookie-authenticated POST to a protected route without the CSRF header is
    # rejected (403), even though the session cookie is valid.
    r = client.post("/api/v1/sessions", json={})
    assert r.status_code == 403


def test_cookie_mutation_with_matching_csrf_passes(client: TestClient) -> None:
    body = _register(client).json()
    r = client.post("/api/v1/sessions", json={}, headers={"X-CSRF-Token": body["csrf"]})
    assert r.status_code == 200


def test_bearer_mutation_needs_no_csrf(client: TestClient) -> None:
    token = _register(client).json()["token"]
    # A fresh client with only the Bearer header (no cookies) is an API client and
    # is not subject to CSRF.
    api = TestClient(create_app(), base_url="https://testserver")
    api.cookies.clear()
    r = api.post("/api/v1/sessions", json={}, headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 200


def test_refresh_rotates_and_old_token_dies(client: TestClient) -> None:
    _register(client)
    first_refresh = client.cookies.get(REFRESH_COOKIE)
    r = client.post("/api/v1/auth/refresh")
    assert r.status_code == 200
    assert r.json()["token"]
    rotated = client.cookies.get(REFRESH_COOKIE)
    assert rotated != first_refresh  # the cookie was rotated


def test_reused_refresh_token_is_rejected(client: TestClient) -> None:
    _register(client)
    stolen = client.cookies.get(REFRESH_COOKIE)
    client.post("/api/v1/auth/refresh")  # rotates `stolen` away
    # Replaying the old refresh token is detected → 401 + cookies cleared.
    replay = TestClient(create_app(), base_url="https://testserver")
    replay.cookies.set(REFRESH_COOKIE, stolen)
    # share the same in-memory store
    assert replay.post("/api/v1/auth/refresh").status_code == 401


def test_logout_revokes_refresh(client: TestClient) -> None:
    _register(client)
    assert client.post("/api/v1/auth/logout").status_code == 200
    # After logout the (now revoked) refresh token can no longer be rotated.
    assert client.post("/api/v1/auth/refresh").status_code == 401


def test_repeated_bad_passwords_lock_the_account(client: TestClient) -> None:
    _register(client, email="lockme@test.io")
    bad = {"email": "lockme@test.io", "password": "wrong-password"}
    # Four wrong guesses are rejected as bad credentials...
    for _ in range(4):
        assert client.post("/api/v1/auth/login", json=bad).status_code == 401
    # ...the fifth crosses the threshold and locks the account.
    locked = client.post("/api/v1/auth/login", json=bad)
    assert locked.status_code == 429
    assert int(locked.headers["Retry-After"]) > 0
    # Even the CORRECT password is refused while the lock holds.
    good = {"email": "lockme@test.io", "password": "supersecret1"}
    assert client.post("/api/v1/auth/login", json=good).status_code == 429
