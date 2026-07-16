# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Hardware-v2 Compat Routes Tests
"""End-to-end contract tests for the ``/api/v3/hardware-v2`` standalone-compat routes.

Real requests against ``create_app()`` and the live ORM-backed
``WearableIntegrationSuite`` — no mocks; every status code and body field is
pinned deterministically on an isolated per-test database. The v3 surface
shares one store with ``/api/v1/hardwarev2``, so a wearable paired here is the
same connection the v1 routes serve (pinned in
``test_hardwarev2_persistence.py``).
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v3/hardware-v2"

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)


def _override_get_db() -> Iterator[Any]:
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(scope="module")
def client() -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    """Each test starts from an empty wearable store (isolated StaticPool database)."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _connect(client: TestClient, provider: str, token: str = "abcd1234efgh5678") -> None:
    r = client.post(f"{_BASE}/connect", json={"provider": provider, "access_token": token})
    assert r.status_code == 200, r.text


class TestCatalogue:
    def test_root_status(self, client: TestClient) -> None:
        r = client.get(f"{_BASE}/status")
        assert r.status_code == 200
        body = r.json()
        assert body["service"] == "Hardware Integration v2"
        assert body["available"] is True
        assert len(body["providers"]) == 5

    def test_providers(self, client: TestClient) -> None:
        r = client.get(f"{_BASE}/providers")
        assert r.status_code == 200
        ids = {p["provider_id"] for p in r.json()["providers"]}
        assert ids == {"oura", "whoop", "apple_watch", "garmin", "polar"}


class TestConnectionLifecycle:
    def test_connect_binds_token_owner_and_masks(self, client: TestClient) -> None:
        r = client.post(
            f"{_BASE}/connect",
            json={
                "provider": "oura",
                "user_id": "somebody-else",
                "access_token": "abcd1234efgh5678",
            },
        )
        assert r.status_code == 200
        body = r.json()
        # The body's user_id is ignored; the connection binds the token owner.
        assert body["user_id"] == "test_user"
        assert body["provider"] == "oura"
        assert body["access_token_masked"] == "abcd****5678"
        assert body["status"] == "connected"

    def test_connect_unknown_provider_is_404(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/connect", json={"provider": "BOGUS", "access_token": "tok"})
        assert r.status_code == 404
        assert r.json() == {"detail": "Unknown provider: BOGUS"}

    def test_disconnect_without_connection_is_404(self, client: TestClient) -> None:
        r = client.delete(f"{_BASE}/disconnect/oura")
        assert r.status_code == 404
        assert r.json() == {"detail": "Connection not found"}

    def test_disconnect_flips_the_stored_status(self, client: TestClient) -> None:
        _connect(client, "whoop")
        r = client.delete(f"{_BASE}/disconnect/whoop")
        assert r.status_code == 200
        assert r.json() == {"disconnected": True, "provider": "whoop"}
        assert client.get(f"{_BASE}/status/whoop").json()["status"] == "disconnected"

    def test_provider_status_reflects_connection_state(self, client: TestClient) -> None:
        before = client.get(f"{_BASE}/status/oura")
        assert before.status_code == 200
        assert before.json() == {
            "provider": "oura",
            "user_id": "test_user",
            "status": "not_connected",
        }
        _connect(client, "oura")
        assert client.get(f"{_BASE}/status/oura").json()["status"] == "connected"


class TestConnectionGatedReads:
    def test_oura_readiness_requires_a_live_connection(self, client: TestClient) -> None:
        assert client.get(f"{_BASE}/oura/readiness").status_code == 403
        _connect(client, "oura")
        r = client.get(f"{_BASE}/oura/readiness")
        assert r.status_code == 200
        body = r.json()
        assert body["user_id"] == "test_user"
        assert 65 <= body["readiness_score"] <= 94

    def test_whoop_recovery_requires_a_live_connection(self, client: TestClient) -> None:
        assert client.get(f"{_BASE}/whoop/recovery").status_code == 403
        _connect(client, "whoop")
        r = client.get(f"{_BASE}/whoop/recovery")
        assert r.status_code == 200
        body = r.json()
        assert body["user_id"] == "test_user"
        assert body["recommendation"] in ("moderate", "optimal")


class TestAppleWatchComplication:
    def test_requires_apple_watch_connection(self, client: TestClient) -> None:
        r = client.post(f"{_BASE}/apple-watch/complication", json={})
        assert r.status_code == 403

    def test_invalid_complication_type_is_400(self, client: TestClient) -> None:
        _connect(client, "apple_watch")
        r = client.post(
            f"{_BASE}/apple-watch/complication",
            json={"complication_type": "totally_invalid_type", "data_source": "oura"},
        )
        assert r.status_code == 400
        assert "complication_type" in r.json()["detail"]

    def test_valid_configuration_returns_static_slots(self, client: TestClient) -> None:
        _connect(client, "apple_watch")
        r = client.post(
            f"{_BASE}/apple-watch/complication",
            json={"complication_type": "hrv_gauge", "data_source": "oura"},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["complication_type"] == "hrv_gauge"
        assert body["watch_face_slot"] == "corner"
        assert body["refresh_rate_minutes"] == 15


class TestStandaloneSession:
    def test_start_then_fetch_round_trip(self, client: TestClient) -> None:
        r = client.post(
            f"{_BASE}/standalone-session",
            json={"device_type": "polar_h10", "config": {"sampling_hz": 10}},
        )
        assert r.status_code == 200
        body = r.json()
        assert body["user_id"] == "test_user"
        assert body["sampling_hz"] == 10
        fetched = client.get(f"{_BASE}/standalone-session/{body['session_id']}")
        assert fetched.status_code == 200
        assert fetched.json() == body

    def test_unknown_session_is_404(self, client: TestClient) -> None:
        r = client.get(f"{_BASE}/standalone-session/nonexistent")
        assert r.status_code == 404
        assert r.json() == {"detail": "Session not found"}
