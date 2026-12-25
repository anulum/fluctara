# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Hardware-v2 Compat Routes Tests
"""End-to-end contract tests for the ``/api/v3/hardware-v2`` standalone-compat routes.

Real requests against ``create_app()`` and the ORM-backed ``WearableIntegrationSuite`` —
no mocks; every status code and body field is pinned on an isolated per-test database.
The v3 surface shares one store with ``/api/v1/hardwarev2`` (pinned in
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
from fluctara.hardwarev2.wearables import WearableIntegrationSuite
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
    """Yield a session on the isolated test database."""
    db = _TestSession()
    try:
        yield db
    finally:
        db.close()


_app = create_app()
_app.dependency_overrides[get_db] = _override_get_db


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Return a client authenticated as ``test_user``."""
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token('test_user', _AUTH_SECRET)}"
    return c


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    """Each test starts from an empty wearable store (isolated StaticPool database)."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _legacy_connection(provider: str, user_id: str = "test_user") -> None:
    """Store a connection row shaped like the ones earlier versions wrote."""
    with _TestSession() as db:
        WearableIntegrationSuite(db=db)._store(
            "connection",
            f"{user_id}:{provider}",
            {
                "connection_id": "0123456789abcdef",
                "provider": provider,
                "user_id": user_id,
                "access_token_masked": "abcd****5678",
                "connected_at": "2026-04-01T10:00:00+00:00",
                "status": "connected",
            },
            user_id=user_id,
        )


class TestCatalogue:
    """Root status and provider list state that nothing is integrated."""

    def test_root_status(self, client: TestClient) -> None:
        """The service reports itself unavailable and not integrated."""
        r = client.get(f"{_BASE}/status")
        assert r.status_code == 200
        body = r.json()
        assert body["service"] == "Hardware Integration v2"
        assert body["available"] is False
        assert body["integration"] == "not_integrated"
        assert len(body["providers"]) == 5

    def test_providers(self, client: TestClient) -> None:
        """The standalone API cannot connect providers through tracker imports."""
        r = client.get(f"{_BASE}/providers")
        assert r.status_code == 200
        providers = r.json()["providers"]
        assert {p["provider_id"] for p in providers} == {
            "oura",
            "whoop",
            "apple_watch",
            "garmin",
            "polar",
        }
        assert all(p["integration"] == "not_integrated" for p in providers)
        for row in providers:
            if row["provider_id"] in {"oura", "whoop", "polar"}:
                assert "separate wellness tracker" in row["requirement"]
                status = client.get(f"{_BASE}/status/{row['provider_id']}").json()
                assert status["integration"] == "not_integrated"
                assert status["requirement"] == row["requirement"]


class TestConnectionLifecycle:
    """Connections are refused; stored rows are reported and can be disconnected."""

    def test_connect_is_refused_without_echoing_the_token(self, client: TestClient) -> None:
        """A token is refused and never appears in the answer."""
        r = client.post(
            f"{_BASE}/connect",
            json={
                "provider": "oura",
                "user_id": "somebody-else",
                "access_token": "SECRET-RAW-TOKEN-VALUE",
            },
        )
        assert r.status_code == 501
        assert r.json()["provider"] == "oura"
        assert "SECRET" not in r.text
        assert "somebody-else" not in r.text

    def test_connect_unknown_provider_is_404(self, client: TestClient) -> None:
        """An unknown provider is 404 before the refusal."""
        r = client.post(f"{_BASE}/connect", json={"provider": "BOGUS", "access_token": "tok"})
        assert r.status_code == 404
        assert r.json() == {"detail": "Unknown provider: BOGUS"}

    def test_disconnect_without_connection_is_404(self, client: TestClient) -> None:
        """Disconnecting nothing stored is 404."""
        r = client.delete(f"{_BASE}/disconnect/oura")
        assert r.status_code == 404
        assert r.json() == {"detail": "Connection not found"}

    def test_disconnect_flips_the_stored_status(self, client: TestClient) -> None:
        """Disconnect marks a stored row disconnected."""
        _legacy_connection("whoop")
        r = client.delete(f"{_BASE}/disconnect/whoop")
        assert r.status_code == 200
        assert r.json() == {"disconnected": True, "provider": "whoop"}
        assert client.get(f"{_BASE}/status/whoop").json()["status"] == "disconnected"

    def test_provider_status_reflects_stored_state(self, client: TestClient) -> None:
        """Status is not_connected without a row and unverified for a stored one."""
        before = client.get(f"{_BASE}/status/oura")
        assert before.status_code == 200
        assert before.json()["status"] == "not_connected"
        assert before.json()["user_id"] == "test_user"
        _legacy_connection("oura")
        assert client.get(f"{_BASE}/status/oura").json()["status"] == "unverified"

    def test_provider_status_of_unknown_provider_is_404(self, client: TestClient) -> None:
        """An unknown provider has no status."""
        assert client.get(f"{_BASE}/status/bogus").status_code == 404


class TestProviderReadings:
    """Provider readings are refused even for a stored connection."""

    @pytest.mark.parametrize(
        ("path", "provider"), [("oura/readiness", "oura"), ("whoop/recovery", "whoop")]
    )
    def test_reading_is_refused(self, client: TestClient, path: str, provider: str) -> None:
        """The reading answers 501 with and without a stored row."""
        assert client.get(f"{_BASE}/{path}").status_code == 501
        _legacy_connection(provider)
        r = client.get(f"{_BASE}/{path}")
        assert r.status_code == 501
        assert r.json()["provider"] == provider


class TestAppleWatchComplication:
    """Complications are validated and then refused."""

    def test_invalid_complication_type_is_400(self, client: TestClient) -> None:
        """An unknown complication type is 400."""
        r = client.post(
            f"{_BASE}/apple-watch/complication",
            json={"complication_type": "totally_invalid_type", "data_source": "oura"},
        )
        assert (r.status_code, r.json()) == (
            400,
            {
                "detail": "complication_type must be one of: hrv_gauge, readiness_ring, "
                "recovery_score, sleep_quality, strain_bar"
            },
        )

    def test_valid_complication_is_refused(self, client: TestClient) -> None:
        """A valid complication answers 501."""
        r = client.post(
            f"{_BASE}/apple-watch/complication",
            json={"complication_type": "hrv_gauge", "data_source": "oura"},
        )
        assert r.status_code == 501
        assert r.json()["provider"] == "apple_watch"


class TestStandaloneSession:
    """Standalone sessions are refused."""

    def test_start_is_refused(self, client: TestClient) -> None:
        """Starting a session answers 501."""
        r = client.post(
            f"{_BASE}/standalone-session",
            json={"device_type": "polar_h10", "config": {"sampling_hz": 10}},
        )
        assert r.status_code == 501
        assert r.json()["provider"] == "standalone_recorder"

    def test_unknown_session_is_404(self, client: TestClient) -> None:
        """A missing session is 404."""
        r = client.get(f"{_BASE}/standalone-session/nonexistent")
        assert r.status_code == 404
        assert r.json() == {"detail": "Session not found"}
