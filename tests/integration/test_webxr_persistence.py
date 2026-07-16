# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WebXR Persistence Round-Trip Tests
"""Restart-survival round-trip for the ORM-backed ``/api/v1/webxr`` surface.

The point of Tier 4.1 wiring: data written through the HTTP routes must land
in the ORM ``GenericStore`` and be served back by a *different* store
instance on a *different* session bound to the same database — the situation
after a process restart. The former module-global dicts lost everything.
Also pins that the session owner lives in the ``GenericStore.user_id``
column (owner-scoped queries on the DB backend, not the in-memory fallback).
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
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.webxr.orm_sessions import ORMXRSessionStore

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


@pytest.fixture(autouse=True)
def _fresh_db() -> Iterator[None]:
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    yield


def _as(user_id: str) -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(user_id, _AUTH_SECRET)}"
    return c


class TestRestartSurvival:
    def test_session_written_via_http_is_served_by_a_fresh_store_instance(self) -> None:
        alice = _as("alice-xr")
        created = alice.post("/api/v1/webxr/sessions", json={"session_type": "immersive_vr"})
        assert created.status_code == 200
        sid = created.json()["session_id"]

        # "Restart": a brand-new store on a brand-new session, same database.
        with _TestSession() as fresh_db:
            fresh_store = ORMXRSessionStore(db=fresh_db)
            revived = fresh_store.get_session(sid, "alice-xr")
        assert revived == created.json()

    def test_room_membership_round_trips_through_the_database(self) -> None:
        alice = _as("alice-xr")
        room = alice.post("/api/v1/webxr/rooms", json={"room_name": "Persistent Lab"}).json()
        sid = alice.post("/api/v1/webxr/sessions").json()["session_id"]
        assert (
            alice.post(
                f"/api/v1/webxr/rooms/{room['room_id']}/join", json={"session_id": sid}
            ).json()["joined"]
            is True
        )

        with _TestSession() as fresh_db:
            revived = ORMXRSessionStore(db=fresh_db).get_room(room["room_id"])
        assert revived is not None
        assert revived["participants"] == [sid]

        # And back out through HTTP on the same shared state.
        state = alice.get(f"/api/v1/webxr/rooms/{room['room_id']}/state").json()
        assert state == revived

    def test_owner_lives_in_the_store_column_not_the_payload(self) -> None:
        alice = _as("alice-xr")
        sid = alice.post("/api/v1/webxr/sessions").json()["session_id"]

        with _TestSession() as db:
            row = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == "webxr",
                    GenericStore.entity_type == "session",
                    GenericStore.entity_id == sid,
                )
                .one()
            )
            assert row.user_id == "alice-xr"
            assert "alice-xr" not in row.data_json  # wire payload stays owner-free

    def test_ended_status_persists_across_store_instances(self) -> None:
        alice = _as("alice-xr")
        sid = alice.post("/api/v1/webxr/sessions").json()["session_id"]
        assert alice.post(f"/api/v1/webxr/sessions/{sid}/end").json()["status"] == "ended"

        with _TestSession() as fresh_db:
            revived = ORMXRSessionStore(db=fresh_db).get_session(sid, "alice-xr")
        assert revived is not None
        assert revived["status"] == "ended"

    def test_owner_scoping_holds_on_the_db_backend(self) -> None:
        alice = _as("alice-xr")
        sid = alice.post("/api/v1/webxr/sessions").json()["session_id"]
        mallory = _as("mallory-xr")
        assert mallory.get(f"/api/v1/webxr/sessions/{sid}").status_code == 404
        assert mallory.get("/api/v1/webxr/sessions").json()["sessions"] == []
        assert mallory.post(f"/api/v1/webxr/sessions/{sid}/end").status_code == 404
        # The owner still sees an active session after the foreign end attempt.
        assert alice.get(f"/api/v1/webxr/sessions/{sid}").json()["status"] == "active"
