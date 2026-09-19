# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Hardware-v2 Authorisation Tests
"""Two-token BOLA regression for the hardware-v2 wearable surfaces.

Both the v1 (/api/v1/hardwarev2) and the v3 standalone-compat
(/api/v3/hardware-v2) routes derive the owner from the authenticated token,
never from the request body or query. A second authenticated user (bob) must
not read or mutate the first user's (alice's) stored wearable connections or
standalone sessions, and a refusal must not reveal them; an unauthenticated
caller must get 401.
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

_ALICE = {"Authorization": f"Bearer {create_token('alice', _AUTH_SECRET)}"}
_BOB = {"Authorization": f"Bearer {create_token('bob', _AUTH_SECRET)}"}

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
    """Return an unauthenticated client; tests pass each user's headers."""
    return TestClient(_app)


@pytest.fixture(autouse=True)
def _reset_engines() -> Iterator[None]:
    """Each test starts from a clean connection/session store (isolated StaticPool database)."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _legacy_connection(provider: str, user_id: str) -> None:
    """Store a connection row shaped like the ones earlier versions wrote."""
    with _TestSession() as db:
        WearableIntegrationSuite(db=db)._store(
            "connection",
            f"{user_id}:{provider}",
            {
                "connection_id": "a11ce0000000cafe",
                "provider": provider,
                "user_id": user_id,
                "access_token_masked": "ALIC****OKEN",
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
                "config": {"secret": 1},
                "started_at": "2026-04-01T10:00:00+00:00",
                "status": "active",
                "sampling_hz": 4,
            },
            user_id=user_id,
        )


class TestV3CompatOwnerScoping:
    """/api/v3/hardware-v2 — the standalone-compat surface, previously
    actor-from-body: it trusted a client-supplied user_id on every route."""

    def test_refused_readings_do_not_reveal_a_foreign_connection(self, client: TestClient) -> None:
        """Bob naming alice gets the same refusal alice gets, with none of her data."""
        _legacy_connection("oura", "alice")
        alice = client.get("/api/v3/hardware-v2/oura/readiness", headers=_ALICE)
        bob = client.get("/api/v3/hardware-v2/oura/readiness?user_id=alice", headers=_BOB)
        assert alice.status_code == bob.status_code == 501
        assert alice.json() == bob.json()
        assert "alice" not in bob.text

    def test_status_does_not_leak_foreign_connection(self, client: TestClient) -> None:
        """Bob passing user_id=alice sees his own absent connection."""
        _legacy_connection("oura", "alice")
        alice_status = client.get("/api/v3/hardware-v2/status/oura", headers=_ALICE).json()
        assert alice_status["status"] == "unverified"
        bob_status = client.get(
            "/api/v3/hardware-v2/status/oura?user_id=alice", headers=_BOB
        ).json()
        assert bob_status["status"] == "not_connected"
        assert bob_status["user_id"] == "bob"
        assert "ALIC" not in str(bob_status)

    def test_foreign_disconnect_cannot_touch_owner(self, client: TestClient) -> None:
        """Bob's disconnect naming alice acts on bob and leaves alice's row."""
        _legacy_connection("oura", "alice")
        assert (
            client.delete(
                "/api/v3/hardware-v2/disconnect/oura?user_id=alice", headers=_BOB
            ).status_code
            == 404
        )
        assert (
            client.get("/api/v3/hardware-v2/status/oura", headers=_ALICE).json()["status"]
            == "unverified"
        )

    def test_refused_connect_ignores_the_body_user(self, client: TestClient) -> None:
        """A connect naming alice in the body is refused without writing to her."""
        r = client.post(
            "/api/v3/hardware-v2/connect",
            json={"provider": "garmin", "user_id": "alice", "access_token": "BOB_TOKEN"},
            headers=_BOB,
        )
        assert r.status_code == 501
        assert "alice" not in r.text
        assert (
            client.get("/api/v3/hardware-v2/status/garmin", headers=_ALICE).json()["status"]
            == "not_connected"
        )

    def test_session_by_id_is_owner_scoped(self, client: TestClient) -> None:
        """A stored session is served to its owner only."""
        _legacy_session("sess-alice", "alice")
        assert (
            client.get(
                "/api/v3/hardware-v2/standalone-session/sess-alice", headers=_BOB
            ).status_code
            == 404
        )
        assert (
            client.get(
                "/api/v3/hardware-v2/standalone-session/sess-alice", headers=_ALICE
            ).status_code
            == 200
        )


class TestV1SessionScoping:
    """/api/v1/hardwarev2 — token-scoped everywhere, but get_session had left
    the by-id read unowned (residual R66)."""

    def test_standalone_session_by_id_is_owner_scoped(self, client: TestClient) -> None:
        """A stored session is served to its owner only."""
        _legacy_session("sess-alice", "alice")
        assert (
            client.get("/api/v1/hardwarev2/standalone-session/sess-alice", headers=_BOB).status_code
            == 404
        )
        assert (
            client.get(
                "/api/v1/hardwarev2/standalone-session/sess-alice", headers=_ALICE
            ).status_code
            == 200
        )


class TestUnauthenticated:
    """Every per-user route rejects an unauthenticated caller with 401."""

    @pytest.mark.parametrize(
        "method,path",
        [
            ("get", "/api/v3/hardware-v2/oura/readiness"),
            ("get", "/api/v3/hardware-v2/whoop/recovery"),
            ("get", "/api/v3/hardware-v2/status/oura"),
            ("delete", "/api/v3/hardware-v2/disconnect/oura"),
            ("get", "/api/v3/hardware-v2/standalone-session/x"),
            ("get", "/api/v1/hardwarev2/standalone-session/x"),
            ("get", "/api/v1/hardwarev2/oura/readiness"),
        ],
    )
    def test_anonymous_is_rejected(self, client: TestClient, method: str, path: str) -> None:
        """Anonymous requests are 401."""
        r = client.request(method, path)
        assert r.status_code == 401
