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
not read or mutate the first user's (alice's) wearable connections, provider
readings, or standalone sessions; an unauthenticated caller must get 401.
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

_ALICE = {"Authorization": f"Bearer {create_token('alice', _AUTH_SECRET)}"}
_BOB = {"Authorization": f"Bearer {create_token('bob', _AUTH_SECRET)}"}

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
    return TestClient(_app)


@pytest.fixture(autouse=True)
def _reset_engines() -> Iterator[None]:
    """Each test starts from a clean connection/session store (isolated StaticPool database)."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


class TestV3CompatOwnerScoping:
    """/api/v3/hardware-v2 — the standalone-compat surface, previously
    actor-from-body: it trusted a client-supplied user_id on every route."""

    def test_readiness_and_recovery_are_owner_scoped(self, client: TestClient) -> None:
        client.post(
            "/api/v3/hardware-v2/connect",
            json={"provider": "oura", "access_token": "ALICE_OURA"},
            headers=_ALICE,
        )
        client.post(
            "/api/v3/hardware-v2/connect",
            json={"provider": "whoop", "access_token": "ALICE_WHOOP"},
            headers=_ALICE,
        )
        # alice reads her own — connected.
        assert client.get("/api/v3/hardware-v2/oura/readiness", headers=_ALICE).status_code == 200
        assert client.get("/api/v3/hardware-v2/whoop/recovery", headers=_ALICE).status_code == 200
        # bob names alice in the query but is answered as himself — no connection.
        assert (
            client.get("/api/v3/hardware-v2/oura/readiness?user_id=alice", headers=_BOB).status_code
            == 403
        )
        assert (
            client.get("/api/v3/hardware-v2/whoop/recovery?user_id=alice", headers=_BOB).status_code
            == 403
        )

    def test_status_does_not_leak_foreign_connection(self, client: TestClient) -> None:
        client.post(
            "/api/v3/hardware-v2/connect",
            json={"provider": "oura", "access_token": "ALICE_OURA_TOKEN"},
            headers=_ALICE,
        )
        alice_status = client.get("/api/v3/hardware-v2/status/oura", headers=_ALICE).json()
        assert alice_status["status"] == "connected"
        # bob passing ?user_id=alice sees his own (absent) connection, not hers.
        bob_status = client.get(
            "/api/v3/hardware-v2/status/oura?user_id=alice", headers=_BOB
        ).json()
        assert bob_status["status"] == "not_connected"
        assert bob_status["user_id"] == "bob"

    def test_foreign_disconnect_cannot_freeze_owner(self, client: TestClient) -> None:
        client.post(
            "/api/v3/hardware-v2/connect",
            json={"provider": "oura", "access_token": "ALICE_OURA"},
            headers=_ALICE,
        )
        # bob's disconnect names alice but acts on bob — nothing to disconnect.
        assert (
            client.delete(
                "/api/v3/hardware-v2/disconnect/oura?user_id=alice", headers=_BOB
            ).status_code
            == 404
        )
        # alice's connection is untouched.
        assert client.get("/api/v3/hardware-v2/oura/readiness", headers=_ALICE).status_code == 200

    def test_connect_binds_the_token_owner_not_the_body(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/hardware-v2/connect",
            json={"provider": "garmin", "user_id": "alice", "access_token": "BOB_TOKEN"},
            headers=_BOB,
        )
        assert r.status_code == 200
        # the body's user_id=alice is ignored; the connection is bound to bob.
        assert r.json()["user_id"] == "bob"

    def test_session_by_id_is_owner_scoped(self, client: TestClient) -> None:
        r = client.post(
            "/api/v3/hardware-v2/standalone-session",
            json={"user_id": "alice", "device_type": "polar_h10", "config": {"secret": 1}},
            headers=_ALICE,
        )
        sid = r.json()["session_id"]
        # the session is bound to the token owner, not the body user_id.
        assert r.json()["user_id"] == "alice"
        assert (
            client.get(f"/api/v3/hardware-v2/standalone-session/{sid}", headers=_BOB).status_code
            == 404
        )
        assert (
            client.get(f"/api/v3/hardware-v2/standalone-session/{sid}", headers=_ALICE).status_code
            == 200
        )


class TestV1SessionScoping:
    """/api/v1/hardwarev2 — token-scoped everywhere, but get_session had left
    the by-id read unowned (residual R66)."""

    def test_standalone_session_by_id_is_owner_scoped(self, client: TestClient) -> None:
        r = client.post(
            "/api/v1/hardwarev2/standalone-session",
            json={"device_type": "polar_h10", "config": {"secret": 2}},
            headers=_ALICE,
        )
        sid = r.json()["session_id"]
        assert (
            client.get(f"/api/v1/hardwarev2/standalone-session/{sid}", headers=_BOB).status_code
            == 404
        )
        assert (
            client.get(f"/api/v1/hardwarev2/standalone-session/{sid}", headers=_ALICE).status_code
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
        r = client.request(method, path)
        assert r.status_code == 401
