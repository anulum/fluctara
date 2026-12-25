# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Hardware Integration v2 Route Contract Tests
"""End-to-end contract tests for the ``/api/v1/hardwarev2`` route module.

Drives the real HTTP surface through ``TestClient`` against the ORM-backed
``WearableIntegrationSuite`` (no mocks): the provider list with the hardware API's
integration status, the 501 refusal of connections, provider readings, Apple Watch
complications and standalone sessions, the validation that still answers 404 or 400
first, the reporting of connection and session rows stored by earlier versions, and the
auth contract (anonymous -> 401). Cross-user isolation lives in
``test_hardwarev2_authz.py``.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base
from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.hardwarev2.wearables import WearableIntegrationSuite
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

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
def app() -> FastAPI:
    """Return the application bound to the isolated database."""
    return _app


@pytest.fixture(autouse=True)
def reset_engine() -> Iterator[None]:
    """Each test starts from an empty wearable store (isolated StaticPool database)."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _as(app: FastAPI, uid: str) -> TestClient:
    """Return a client authenticated as ``uid``."""
    c = TestClient(app)
    c.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return c


def _legacy_connection(provider: str, user_id: str) -> None:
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


def _legacy_session(session_id: str, user_id: str) -> None:
    """Store a session row shaped like the ones earlier versions wrote."""
    with _TestSession() as db:
        WearableIntegrationSuite(db=db)._store(
            "session",
            session_id,
            {
                "session_id": session_id,
                "user_id": user_id,
                "device_type": "polar_h10",
                "config": {},
                "started_at": "2026-04-01T10:00:00+00:00",
                "status": "active",
                "sampling_hz": 4,
            },
            user_id=user_id,
        )


def _assert_refused(response: Any, provider: str) -> None:
    """Assert a 501 refusal body for ``provider``."""
    assert response.status_code == 501, response.text
    body = response.json()
    assert body["provider"] == provider
    assert body["integration"] == "not_integrated"
    assert body["requirement"]


class TestProviderCatalogue:
    """The provider list reports the catalogue's integration status."""

    def test_lists_all_five_providers_with_integration(self, app: FastAPI) -> None:
        """Every provider carries integration and requirement, and no accuracy."""
        alice = _as(app, "alice-hw")
        providers = {
            p["provider_id"]: p
            for p in alice.get("/api/v1/hardwarev2/providers").json()["providers"]
        }
        assert set(providers) == {"oura", "whoop", "apple_watch", "garmin", "polar"}
        oura = providers["oura"]
        for key, name in (("oura", "Oura"), ("whoop", "WHOOP")):
            row = providers[key]
            assert row["integration"] == "not_integrated"
            assert "Hardware connections are unavailable" in row["requirement"]
            assert f"Settings → Integrations → {name}" in row["requirement"]
        assert oura == {
            "provider_id": "oura",
            "name": "Oura Ring",
            "features": ["hrv", "sleep", "readiness", "activity"],
            "auth_method": "OAuth2",
            "integration": "not_integrated",
            "requirement": (
                "Hardware connections are unavailable. Only the separate wellness tracker "
                "can import saved records. "
                + DEVICE_CATALOG[DeviceType.OURA_RING].paths[0].requirement
            ),
        }
        assert providers["apple_watch"]["auth_method"] == "HealthKit"
        assert "accuracy" not in providers["apple_watch"]


class TestConnectionLifecycle:
    """Connections are refused; stored rows are reported and can be disconnected."""

    def test_connect_is_refused_without_storing_the_token(self, app: FastAPI) -> None:
        """A token is refused, not echoed, and leaves the caller unconnected."""
        alice = _as(app, "alice-hw")
        r = alice.post(
            "/api/v1/hardwarev2/providers/oura/connect",
            json={"access_token": "SECRET-RAW-TOKEN-VALUE"},
        )
        _assert_refused(r, "oura")
        assert "SECRET" not in r.text
        assert alice.get("/api/v1/hardwarev2/status/oura").json()["status"] == "not_connected"

    def test_connect_unknown_provider_is_404(self, app: FastAPI) -> None:
        """An unknown provider is 404 before the refusal."""
        alice = _as(app, "alice-hw")
        r = alice.post(
            "/api/v1/hardwarev2/providers/fitbit2000/connect", json={"access_token": "x"}
        )
        assert r.status_code == 404
        assert r.json() == {"detail": "Unknown provider: fitbit2000"}

    def test_status_without_and_with_a_stored_connection(self, app: FastAPI) -> None:
        """Status is not_connected without a row and unverified for a stored one."""
        alice = _as(app, "alice-hw")
        rows = alice.get("/api/v1/hardwarev2/providers").json()["providers"]
        oura = next(row for row in rows if row["provider_id"] == "oura")
        assert alice.get("/api/v1/hardwarev2/status/oura").json() == {
            "provider": "oura",
            "user_id": "alice-hw",
            "status": "not_connected",
            "integration": "not_integrated",
            "requirement": oura["requirement"],
        }
        _legacy_connection("oura", "alice-hw")
        after = alice.get("/api/v1/hardwarev2/status/oura").json()
        assert after["status"] == "unverified"
        assert after["connection_id"] == "0123456789abcdef"

    def test_status_of_unknown_provider_is_404(self, app: FastAPI) -> None:
        """An unknown provider has no status."""
        alice = _as(app, "alice-hw")
        r = alice.get("/api/v1/hardwarev2/status/bogus")
        assert r.status_code == 404
        assert r.json() == {"detail": "Unknown provider: bogus"}

    def test_disconnect_flips_status_and_missing_is_404(self, app: FastAPI) -> None:
        """Disconnect marks a stored row; nothing stored is 404."""
        alice = _as(app, "alice-hw")
        _legacy_connection("whoop", "alice-hw")
        r = alice.post("/api/v1/hardwarev2/providers/whoop/disconnect")
        assert r.status_code == 200
        assert r.json() == {"disconnected": True, "provider": "whoop"}
        assert alice.get("/api/v1/hardwarev2/status/whoop").json()["status"] == "disconnected"
        assert alice.post("/api/v1/hardwarev2/providers/bogus/disconnect").status_code == 404


class TestProviderReadings:
    """Provider readings are refused even for a stored connection."""

    def test_oura_readiness_is_refused(self, app: FastAPI) -> None:
        """Oura readiness answers 501 with and without a stored row."""
        alice = _as(app, "alice-hw")
        _assert_refused(alice.get("/api/v1/hardwarev2/oura/readiness"), "oura")
        _legacy_connection("oura", "alice-hw")
        _assert_refused(alice.get("/api/v1/hardwarev2/oura/readiness"), "oura")

    def test_whoop_recovery_is_refused(self, app: FastAPI) -> None:
        """WHOOP recovery answers 501 with and without a stored row."""
        alice = _as(app, "alice-hw")
        _assert_refused(alice.get("/api/v1/hardwarev2/whoop/recovery"), "whoop")
        _legacy_connection("whoop", "alice-hw")
        _assert_refused(alice.get("/api/v1/hardwarev2/whoop/recovery"), "whoop")


class TestAppleWatchComplication:
    """Complications are validated and then refused."""

    def test_invalid_complication_type_is_400(self, app: FastAPI) -> None:
        """An unknown complication type is 400."""
        alice = _as(app, "alice-hw")
        r = alice.post(
            "/api/v1/hardwarev2/apple-watch/complication",
            json={"complication_type": "weather"},
        )
        assert (r.status_code, r.json()) == (
            400,
            {
                "detail": "complication_type must be one of: hrv_gauge, readiness_ring, "
                "recovery_score, sleep_quality, strain_bar"
            },
        )

    def test_valid_complication_is_refused(self, app: FastAPI) -> None:
        """A valid complication answers 501; no watchOS app exists."""
        alice = _as(app, "alice-hw")
        r = alice.post(
            "/api/v1/hardwarev2/apple-watch/complication",
            json={"complication_type": "readiness_ring", "data_source": "oura"},
        )
        _assert_refused(r, "apple_watch")


class TestStandaloneSession:
    """Standalone sessions are refused; stored ones are reported as not recording."""

    def test_start_is_refused(self, app: FastAPI) -> None:
        """Starting a session answers 501."""
        alice = _as(app, "alice-hw")
        r = alice.post(
            "/api/v1/hardwarev2/standalone-session",
            json={"device_type": "polar_h10", "config": {"sampling_hz": 10}},
        )
        _assert_refused(r, "standalone_recorder")

    def test_get_stored_and_missing(self, app: FastAPI) -> None:
        """A stored session is returned as not recording; a missing one is 404."""
        alice = _as(app, "alice-hw")
        _legacy_session("sess-alice", "alice-hw")
        got = alice.get("/api/v1/hardwarev2/standalone-session/sess-alice")
        assert got.status_code == 200
        assert got.json()["session_id"] == "sess-alice"
        assert got.json()["status"] == "not_recording"
        assert got.json()["recording"] is False
        assert alice.get("/api/v1/hardwarev2/standalone-session/nope").status_code == 404


class TestAuthContract:
    """Routes require a token."""

    def test_routes_require_a_token(self, app: FastAPI) -> None:
        """Anonymous requests are 401."""
        anon = TestClient(app)
        assert anon.get("/api/v1/hardwarev2/providers").status_code == 401
        assert anon.get("/api/v1/hardwarev2/oura/readiness").status_code == 401
        assert (
            anon.post(
                "/api/v1/hardwarev2/standalone-session", json={"device_type": "x"}
            ).status_code
            == 401
        )
