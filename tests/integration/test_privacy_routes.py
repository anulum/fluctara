# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Privacy route integration tests
"""End-to-end checks for ``/api/v1/privacy`` through the real app + auth stack.

The unit tests in ``test_privacy_orm.py`` pin the engine behaviour; these assert
the wiring: that the authenticated subject's profile actually reaches the access
export over HTTP, and that the export is scoped to the JWT subject rather than
any client-supplied identifier (OWASP API1:2023 / GDPR Art. 15).
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from fluctara.db import engine as engine_mod
from fluctara.db.models import Profile
from fluctara.platform import user_store_provider as provider
from fluctara.platform.auth import create_token
from fluctara.platform.orm_store import ORMUserStore
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture
def privacy_app(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Any]:
    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    app_db = tmp_path / "app.db"
    auth_db = tmp_path / "auth.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(app_db))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    provider.reset_user_store()
    engine_mod.init_db(f"sqlite:///{app_db}")
    try:
        yield create_app()
    finally:
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_factory
        provider.reset_user_store()


def _seed_user(email: str = "subject@x.com") -> str:
    """Create a bare user row in the app database, returning the user id."""
    db = engine_mod.get_session()
    try:
        return ORMUserStore(db).create_user(email, "Subject", "pw123456").id
    finally:
        db.close()


def _seed_user_with_profile(**profile_kwargs: Any) -> str:
    """Create a user + profile row in the app database, returning the user id."""
    db = engine_mod.get_session()
    try:
        user = ORMUserStore(db).create_user("subject@x.com", "Subject", "pw123456")
        db.add(Profile(user_id=user.id, **profile_kwargs))
        db.commit()
        return user.id
    finally:
        db.close()


def _client(app: Any, subject: str) -> TestClient:
    client = TestClient(app)
    client.headers["Authorization"] = f"Bearer {create_token(subject, _AUTH_SECRET)}"
    return client


def test_export_returns_subject_profile_over_http(privacy_app: Any) -> None:
    user_id = _seed_user_with_profile(
        birth_date="1988-03-14",
        birth_lat=47.3,
        birth_lon=9.5,
        has_pacemaker=True,
    )
    body = _client(privacy_app, user_id).get("/api/v1/privacy/export").json()
    assert body["user_id"] == user_id
    profile = body["sections"]["profile"]
    assert profile["birth_date"] == "1988-03-14"
    assert profile["birth_lat"] == 47.3
    assert profile["has_pacemaker"] is True


def test_export_ignores_client_supplied_identity(privacy_app: Any) -> None:
    # A different, un-provisioned subject must get their own (empty) export,
    # never the seeded subject's profile — the JWT subject is authoritative.
    _seed_user_with_profile(birth_date="1988-03-14")
    body = _client(privacy_app, "stranger").get("/api/v1/privacy/export").json()
    assert body["user_id"] == "stranger"
    assert "profile" not in body["sections"]


def test_export_requires_authentication(privacy_app: Any) -> None:
    resp = TestClient(privacy_app).get("/api/v1/privacy/export")
    assert resp.status_code == 401


def test_delete_data_erases_own_consents_over_http(privacy_app: Any) -> None:
    user_id = _seed_user()
    client = _client(privacy_app, user_id)
    assert (
        client.post(
            "/api/v1/privacy/consent",
            json={"purpose": "marketing", "granted": True},
        ).status_code
        == 200
    )
    deleted = client.request("DELETE", "/api/v1/privacy/data")
    assert deleted.status_code == 200
    assert deleted.json()["consents"] == 1
    # The consent ledger is empty afterwards.
    assert client.get("/api/v1/privacy/consent").json() == []
