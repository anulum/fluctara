# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Auth Routes

from __future__ import annotations

import os

from fastapi.testclient import TestClient

import fluctara.platform.user_store_provider as provider
from fluctara.platform.auth import create_token
from fluctara.platform.store import UserStore
from fluctara.server import _AUTH_SECRET, create_app


def _fresh_client():
    # The auth routes resolve their store through the shared provider; reset it
    # and seed a fresh in-memory store so each test starts with no users.
    provider.reset_user_store()
    provider._store = UserStore(":memory:")
    os.environ["FLUCTARA_AUTH_SECRET"] = "test-secret"
    c = TestClient(create_app())
    _tok = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_tok}"
    return c


def test_register_returns_201():
    client = _fresh_client()
    r = client.post(
        "/api/v1/auth/register",
        json={"email": "a@b.com", "password": "secret123", "display_name": "Alice"},
    )
    assert r.status_code == 201
    assert "token" in r.json()
    assert "user" in r.json()
    assert "id" in r.json()["user"]


def test_register_duplicate_returns_409():
    client = _fresh_client()
    body = {"email": "a@b.com", "password": "secret123", "display_name": "Alice"}
    client.post("/api/v1/auth/register", json=body)
    r = client.post("/api/v1/auth/register", json=body)
    assert r.status_code == 409


def test_login_returns_token():
    client = _fresh_client()
    client.post(
        "/api/v1/auth/register",
        json={"email": "a@b.com", "password": "secret123", "display_name": "Alice"},
    )
    r = client.post("/api/v1/auth/login", json={"email": "a@b.com", "password": "secret123"})
    assert r.status_code == 200
    assert "token" in r.json()


def test_login_wrong_password_returns_401():
    client = _fresh_client()
    client.post(
        "/api/v1/auth/register",
        json={"email": "a@b.com", "password": "secret123", "display_name": "Alice"},
    )
    r = client.post("/api/v1/auth/login", json={"email": "a@b.com", "password": "wrong"})
    assert r.status_code == 401


def test_me_with_token():
    client = _fresh_client()
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "a@b.com", "password": "secret123", "display_name": "Alice"},
    ).json()
    r = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {reg['token']}"})
    assert r.status_code == 200
    assert r.json()["email"] == "a@b.com"


def test_me_without_token_returns_401():
    client = _fresh_client()
    r = client.get("/api/v1/auth/me")
    assert r.status_code == 401


def test_update_preferences():
    client = _fresh_client()
    reg = client.post(
        "/api/v1/auth/register",
        json={"email": "a@b.com", "password": "secret123", "display_name": "Alice"},
    ).json()
    r = client.patch(
        "/api/v1/auth/preferences",
        json={"preferences": {"theme": "dark"}},
        headers={"Authorization": f"Bearer {reg['token']}"},
    )
    assert r.status_code == 200
    assert r.json()["preferences"]["theme"] == "dark"


def test_health_not_blocked():
    client = _fresh_client()
    r = client.get("/health")
    assert r.status_code == 200
