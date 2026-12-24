# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — fNIRS Persistence Round-Trip Tests
"""Restart-survival round-trip for the ORM-backed ``/api/v1/fnirs`` surface.

The point of Tier 4.1 wiring: devices, sessions and neurofeedback trainings
written through the HTTP routes must land in the ORM ``GenericStore`` (engine
``"fnirs"``) and be served back by a *different* ``FNIRSSuite`` instance on a
*different* session bound to the same database — the situation after a process
restart. The former module-global in-memory suite lost everything on restart.
Also pins that the owner lives in the ``GenericStore.user_id`` column (owner
scoping on the DB backend) and that a neurofeedback training's accumulated
samples survive the round-trip.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.models import Base, GenericStore
from fluctara.fnirs.suite import FNIRSSuite
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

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
    def test_device_written_via_http_is_served_by_a_fresh_suite(self) -> None:
        alice = _as("alice-fn")
        created = alice.post("/api/v1/fnirs/device/connect", json={"device": "sensai"})
        assert created.status_code == 200
        did = created.json()["id"]

        # "Restart": a brand-new suite on a brand-new session, same database.
        with _TestSession() as fresh_db:
            revived = FNIRSSuite(db=fresh_db).list_devices(user_id="alice-fn")
        assert [d["id"] for d in revived] == [did]
        assert revived[0] == created.json()

    def test_session_and_ended_status_persist_across_suites(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice-fn")
        alice = _as("alice-fn")
        sid = alice.post("/api/v1/fnirs/session/start", json={"device": "nirx"}).json()["id"]
        assert alice.post(f"/api/v1/fnirs/session/{sid}/stop").json()["ended_at"] is not None

        with _TestSession() as fresh_db:
            revived = FNIRSSuite(db=fresh_db).get_session(sid, user_id="alice-fn")
        assert revived["id"] == sid
        assert revived["ended_at"] is not None

    def test_training_samples_round_trip_through_the_database(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice-fn")
        alice = _as("alice-fn")
        sid = alice.post("/api/v1/fnirs/session/start", json={"device": "generic"}).json()["id"]
        tid = alice.post(
            "/api/v1/fnirs/training/start",
            json={"session_id": sid, "protocol": "focus_training", "difficulty": 3},
        ).json()["id"]
        feedback = f"/api/v1/fnirs/training/{tid}/feedback"
        other = _as("mallory-fn")
        foreign = {"values": {"hbo": 99.0}}
        denied = other.post(feedback, json=foreign)
        assert denied.status_code == 403
        assert denied.json()["detail"]["reason"] == "missing_grant"
        grant_biometrics("mallory-fn")
        assert other.post(feedback, json=foreign).status_code == 404

        # Only the two owner samples may appear in a fresh database session.
        for value in (10.0, 11.0):
            accepted = alice.post(feedback, json={"values": {"hbo": value}})
            assert accepted.status_code == 200

        with _TestSession() as fresh_db:
            summary = FNIRSSuite(db=fresh_db).neurofeedback.end_training(tid, user_id="alice-fn")
        assert summary["training_id"] == tid
        assert summary["samples_collected"] == 2
        assert summary["avg_value"] == 10.5

    def test_owner_lives_in_the_store_column_for_a_session(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice-fn")
        alice = _as("alice-fn")
        sid = alice.post("/api/v1/fnirs/session/start", json={"device": "generic"}).json()["id"]

        with _TestSession() as db:
            row = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == "fnirs",
                    GenericStore.entity_type == "session",
                    GenericStore.entity_id == sid,
                )
                .one()
            )
            assert row.user_id == "alice-fn"

    def test_owner_scoping_holds_on_the_db_backend(
        self, grant_biometrics: Callable[[str], None]
    ) -> None:
        grant_biometrics("alice-fn")
        alice = _as("alice-fn")
        sid = alice.post("/api/v1/fnirs/session/start", json={"device": "generic"}).json()["id"]
        did = alice.post("/api/v1/fnirs/device/connect", json={"device": "sensai"}).json()["id"]

        mallory = _as("mallory-fn")
        assert mallory.get(f"/api/v1/fnirs/session/{sid}").status_code == 404
        assert mallory.get("/api/v1/fnirs/session/active").json()["sessions"] == []
        assert mallory.get(f"/api/v1/fnirs/device/{did}/status").status_code == 404
        assert mallory.get("/api/v1/fnirs/device/list").json()["devices"] == []
        # The owner is unaffected by the foreign probes.
        assert alice.get(f"/api/v1/fnirs/session/{sid}").json()["ended_at"] is None
