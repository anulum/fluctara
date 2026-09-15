# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wearable Connection Persistence Round-Trip Tests
"""Stored hardware-v2 records across restarts and across the v1 and v3 surfaces.

Earlier versions wrote one ``GenericStore`` row per ``user:provider`` connection (from any
client token, keeping only its mask) and one owner-scoped row per standalone session.
Nothing writes such rows any more, but existing ones must stay readable by their owner
after a restart, be served identically by ``/api/v1/hardwarev2`` and
``/api/v3/hardware-v2``, and be disconnectable, without ever being presented as a live
connection or recording. Refused requests must leave the store untouched.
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
from fluctara.db.models import Base, GenericStore
from fluctara.hardwarev2.wearables import WearableIntegrationSuite
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_V1 = "/api/v1/hardwarev2"
_V3 = "/api/v3/hardware-v2"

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


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    """Each test starts from an empty store."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _as(uid: str) -> TestClient:
    """Return a client authenticated as ``uid``."""
    c = TestClient(_app)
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


def _hardwarev2_rows() -> int:
    """Count every hardware-v2 row in the store."""
    with _TestSession() as db:
        return db.query(GenericStore).filter(GenericStore.engine == "hardwarev2").count()


class TestRestartSurvival:
    """Stored rows are read back by a new suite on a new session."""

    def test_stored_connection_survives_a_restart_as_unverified(self) -> None:
        """A stored connection is found after a restart and reported as unverified."""
        _legacy_connection("oura", "alice-hw")
        with _TestSession() as fresh_db:
            status = WearableIntegrationSuite(db=fresh_db).get_status("oura", "alice-hw")
        assert status["status"] == "unverified"
        assert status["connection_id"] == "0123456789abcdef"
        assert status["access_token_masked"] == "abcd****5678"

    def test_disconnect_survives_a_restart(self) -> None:
        """A disconnect through the route is seen by a new suite."""
        _legacy_connection("whoop", "alice-hw")
        _as("alice-hw").post(f"{_V1}/providers/whoop/disconnect")
        with _TestSession() as fresh_db:
            revived = WearableIntegrationSuite(db=fresh_db)
            assert revived.get_status("whoop", "alice-hw")["status"] == "disconnected"

    def test_stored_session_survives_a_restart_owner_scoped(self) -> None:
        """A stored session is read by its owner only after a restart."""
        _legacy_session("sess-alice", "alice-hw")
        with _TestSession() as fresh_db:
            revived = WearableIntegrationSuite(db=fresh_db)
            owned = revived.get_session("sess-alice", user_id="alice-hw")
            assert owned is not None and owned["status"] == "not_recording"
            # A foreign owner folds into the same None a missing id returns.
            assert revived.get_session("sess-alice", user_id="bob-hw") is None


class TestRefusalsWriteNothing:
    """Refused requests leave the store unchanged."""

    def test_refused_connects_and_sessions_store_no_rows(self) -> None:
        """Connect on both surfaces and a standalone session add no row and keep no token."""
        alice = _as("alice-hw")
        assert (
            alice.post(
                f"{_V1}/providers/oura/connect", json={"access_token": "SECRET-RAW-TOKEN-VALUE"}
            ).status_code
            == 501
        )
        assert (
            alice.post(
                f"{_V3}/connect",
                json={"provider": "whoop", "access_token": "SECRET-RAW-TOKEN-VALUE"},
            ).status_code
            == 501
        )
        assert alice.post(f"{_V1}/standalone-session", json={"device_type": "x"}).status_code == 501
        assert _hardwarev2_rows() == 0

    def test_refused_connect_leaves_a_stored_row_unchanged(self) -> None:
        """A refused reconnect does not replace or duplicate the stored row."""
        _legacy_connection("oura", "alice-hw")
        _as("alice-hw").post(
            f"{_V1}/providers/oura/connect", json={"access_token": "SECRET-RAW-TOKEN-VALUE"}
        )
        with _TestSession() as db:
            rows = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == "hardwarev2",
                    GenericStore.entity_type == "connection",
                )
                .all()
            )
        assert len(rows) == 1
        assert rows[0].entity_id == "alice-hw:oura"
        assert rows[0].user_id == "alice-hw"
        assert "SECRET-RAW-TOKEN-VALUE" not in rows[0].data_json
        assert "abcd****5678" in rows[0].data_json


class TestUnifiedSurfaces:
    """v1 and v3 read and write the same store."""

    def test_stored_connection_is_reported_on_both_surfaces(self) -> None:
        """Both surfaces report the stored connection as unverified."""
        _legacy_connection("oura", "alice-hw")
        alice = _as("alice-hw")
        assert alice.get(f"{_V1}/status/oura").json()["status"] == "unverified"
        assert alice.get(f"{_V3}/status/oura").json()["status"] == "unverified"

    def test_v1_stored_session_is_served_by_v3(self) -> None:
        """A stored session is served by the v3 route."""
        _legacy_session("sess-alice", "alice-hw")
        assert _as("alice-hw").get(f"{_V3}/standalone-session/sess-alice").status_code == 200

    def test_v3_disconnect_is_seen_by_v1(self) -> None:
        """A v3 disconnect is reported by the v1 status route."""
        _legacy_connection("whoop", "alice-hw")
        alice = _as("alice-hw")
        assert alice.delete(f"{_V3}/disconnect/whoop").status_code == 200
        assert alice.get(f"{_V1}/status/whoop").json()["status"] == "disconnected"
