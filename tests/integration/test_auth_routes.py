# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Auth Routes

from __future__ import annotations

import base64
from datetime import UTC
from typing import cast

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from starlette.requests import Request

import fluctara.platform.user_store_provider as provider
from fluctara.api.v1 import auth as auth_routes
from fluctara.mail.provider import reset_mail_provider
from fluctara.platform.auth import create_token
from fluctara.platform.store import UserStore
from fluctara.server import _AUTH_SECRET, create_app


def _fresh_client() -> TestClient:
    # The auth routes resolve their store through the shared provider; reset it
    # and seed a fresh in-memory store so each test starts with no users.
    provider.reset_user_store()
    reset_mail_provider(close_store=True)
    provider._store = UserStore(":memory:")
    c = TestClient(create_app())
    _tok = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_tok}"
    return c


def _create_verified_user(email: str = "a@b.com") -> None:
    provider.get_user_store().create_user(email, "Alice", "secret123")


def _login(client: TestClient, email: str = "a@b.com") -> dict[str, object]:
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": "secret123"},
    )
    assert response.status_code == 200
    return cast(dict[str, object], response.json())


def test_register_returns_verification_required_without_token() -> None:
    client = _fresh_client()
    r = client.post(
        "/api/v1/auth/register",
        json={"email": "a@b.com", "password": "secret123", "display_name": "Alice"},
    )
    assert r.status_code == 201
    assert r.json()["verification_required"] is True
    assert "token" not in r.json()
    assert "user" in r.json()
    assert "id" in r.json()["user"]


def test_register_duplicate_returns_409() -> None:
    client = _fresh_client()
    body = {"email": "a@b.com", "password": "secret123", "display_name": "Alice"}
    client.post("/api/v1/auth/register", json=body)
    r = client.post("/api/v1/auth/register", json=body)
    assert r.status_code == 409


def test_login_returns_token() -> None:
    client = _fresh_client()
    _create_verified_user()
    assert "token" in _login(client)


def test_login_mints_ed25519_token_consumed_by_authenticated_route(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    private = Ed25519PrivateKey.generate()
    encoded = base64.urlsafe_b64encode(private.private_bytes_raw()).decode().rstrip("=")
    monkeypatch.setenv("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY", encoded)
    monkeypatch.setenv("FLUCTARA_TOKEN_SIGNING_KID", "integration")
    client = _fresh_client()
    _create_verified_user()

    login = _login(client)
    token = cast(str, login["token"])
    response = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})

    assert len(token.split(".")) == 3
    assert response.status_code == 200
    assert response.json()["email"] == "a@b.com"


def test_unverified_login_requires_email_verification() -> None:
    client = _fresh_client()
    client.post(
        "/api/v1/auth/register",
        json={"email": "a@b.com", "password": "secret123", "display_name": "Alice"},
    )
    r = client.post("/api/v1/auth/login", json={"email": "a@b.com", "password": "secret123"})
    assert r.status_code == 403
    assert r.json()["detail"]["code"] == "email_verification_required"


def test_login_wrong_password_returns_401() -> None:
    client = _fresh_client()
    _create_verified_user()
    r = client.post("/api/v1/auth/login", json={"email": "a@b.com", "password": "wrong"})
    assert r.status_code == 401


def test_me_with_token() -> None:
    client = _fresh_client()
    _create_verified_user()
    login = _login(client)
    r = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {login['token']}"})
    assert r.status_code == 200
    assert r.json()["email"] == "a@b.com"
    assert auth_routes._totp_clock().tzinfo == UTC
    pre_req = Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/v1/auth/me",
            "headers": [],
            "state": {"user_id": "preauthenticated-user"},
        }
    )
    assert auth_routes._extract_user_id(pre_req) == "preauthenticated-user"


def test_me_without_token_returns_401() -> None:
    client = _fresh_client()
    client.headers.pop("Authorization", None)
    r = client.get("/api/v1/auth/me")
    assert r.status_code == 401


def test_me_with_invalid_token_returns_401() -> None:
    # A syntactically-present but undecodable Bearer token reaches the handler's
    # own extraction fallback (the middleware leaves it for the route to reject).
    client = _fresh_client()
    r = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer garbage.token"})
    assert r.status_code == 401


def test_update_preferences() -> None:
    client = _fresh_client()
    _create_verified_user()
    login = _login(client)
    r = client.patch(
        "/api/v1/auth/preferences",
        json={"preferences": {"theme": "dark"}},
        headers={"Authorization": f"Bearer {login['token']}"},
    )
    assert r.status_code == 200
    assert r.json()["preferences"]["theme"] == "dark"


def test_health_not_blocked() -> None:
    client = _fresh_client()
    r = client.get("/health")
    assert r.status_code == 200


def test_auth_aggregate_rate_limit_spans_client_ips(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    provider.reset_user_store()
    reset_mail_provider(close_store=True)
    provider._store = UserStore(":memory:")
    monkeypatch.setenv("FLUCTARA_AUTH_RATE_LIMIT_REQUESTS", "10")
    monkeypatch.setenv("FLUCTARA_AUTH_GLOBAL_RATE_LIMIT_REQUESTS", "2")
    monkeypatch.setenv("FLUCTARA_TRUSTED_PROXIES", "testclient")
    client = TestClient(create_app())
    body = {"email": "missing@example.test", "password": "secret123"}

    first = client.post("/api/v1/auth/login", json=body, headers={"X-Forwarded-For": "1.2.3.4"})
    second = client.post("/api/v1/auth/login", json=body, headers={"X-Forwarded-For": "5.6.7.8"})
    blocked = client.post(
        "/api/v1/auth/login", json=body, headers={"X-Forwarded-For": "9.10.11.12"}
    )

    assert first.status_code == 401
    assert second.status_code == 401
    assert blocked.status_code == 429
    assert blocked.headers["X-RateLimit-Scope"] == "global"
