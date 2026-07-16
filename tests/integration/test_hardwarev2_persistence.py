# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wearable Connection Persistence Round-Trip Tests
"""Restart-survival round-trip for the ORM-backed hardware-v2 wearable store.

The point of Tier 4.1 wiring: wearable connections and standalone sessions
written through the HTTP routes must land in the ORM ``GenericStore`` (engine
``"hardwarev2"``) and be served back by a *different*
``WearableIntegrationSuite`` on a *different* session bound to the same
database — the situation after a process restart. The former module-global
in-memory suites lost every pairing on restart, and the v1 and v3 routers each
held their *own* singleton, so a wearable connected through one surface was
invisible to the other; one shared store closes both gaps.

A connection is one row keyed ``user:provider`` with the owner on the
``user_id`` column and only the *masked* OAuth token in the payload; a session
is one owner-scoped row per id.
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


def _as(uid: str) -> TestClient:
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return c


class TestRestartSurvival:
    def test_connection_survives_a_restart(self) -> None:
        alice = _as("alice-hw")
        created = alice.post(
            f"{_V1}/providers/oura/connect", json={"access_token": "abcd1234efgh5678"}
        ).json()

        # "Restart": a brand-new suite on a brand-new session, same database.
        with _TestSession() as fresh_db:
            status = WearableIntegrationSuite(db=fresh_db).get_status("oura", "alice-hw")
        assert status["status"] == "connected"
        assert status["connection_id"] == created["connection_id"]
        assert status["access_token_masked"] == "abcd****5678"

    def test_disconnect_survives_a_restart(self) -> None:
        alice = _as("alice-hw")
        alice.post(f"{_V1}/providers/whoop/connect", json={"access_token": "abcd1234efgh5678"})
        alice.post(f"{_V1}/providers/whoop/disconnect")

        with _TestSession() as fresh_db:
            revived = WearableIntegrationSuite(db=fresh_db)
            assert revived.get_status("whoop", "alice-hw")["status"] == "disconnected"
            # A dead pairing no longer authorises the gated read.
            with pytest.raises(PermissionError):
                revived.get_whoop_recovery("alice-hw")

    def test_connection_gates_read_from_the_store_after_a_restart(self) -> None:
        _as("alice-hw").post(
            f"{_V1}/providers/oura/connect", json={"access_token": "abcd1234efgh5678"}
        )
        with _TestSession() as fresh_db:
            readiness = WearableIntegrationSuite(db=fresh_db).get_oura_readiness("alice-hw")
        assert readiness["user_id"] == "alice-hw"

    def test_session_survives_a_restart_owner_scoped(self) -> None:
        alice = _as("alice-hw")
        sid = alice.post(f"{_V1}/standalone-session", json={"device_type": "polar_h10"}).json()[
            "session_id"
        ]

        with _TestSession() as fresh_db:
            revived = WearableIntegrationSuite(db=fresh_db)
            owned = revived.get_session(sid, user_id="alice-hw")
            assert owned is not None and owned["session_id"] == sid
            # A foreign owner folds into the same None a missing id returns.
            assert revived.get_session(sid, user_id="bob-hw") is None


class TestStoreShape:
    def test_reconnect_upserts_one_row_per_user_and_provider(self) -> None:
        alice = _as("alice-hw")
        alice.post(f"{_V1}/providers/oura/connect", json={"access_token": "first000token00"})
        second = alice.post(
            f"{_V1}/providers/oura/connect", json={"access_token": "abcd1234efgh5678"}
        ).json()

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
        # The re-pairing replaced the record, not duplicated it.
        assert second["access_token_masked"] == "abcd****5678"

    def test_raw_token_never_reaches_the_store(self) -> None:
        _as("alice-hw").post(
            f"{_V1}/providers/oura/connect", json={"access_token": "SECRET-RAW-TOKEN-VALUE"}
        )
        with _TestSession() as db:
            row = db.query(GenericStore).filter(GenericStore.engine == "hardwarev2").one()
        assert "SECRET-RAW-TOKEN-VALUE" not in row.data_json
        assert "SECR****ALUE" in row.data_json

    def test_session_row_pins_its_owner_column(self) -> None:
        sid = (
            _as("alice-hw")
            .post(f"{_V1}/standalone-session", json={"device_type": "x"})
            .json()["session_id"]
        )
        with _TestSession() as db:
            row = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == "hardwarev2",
                    GenericStore.entity_type == "session",
                    GenericStore.entity_id == sid,
                )
                .one()
            )
        assert row.user_id == "alice-hw"


class TestUnifiedSurfaces:
    """v1 and v3 previously held separate in-memory singletons; now one store."""

    def test_v3_pairing_is_visible_on_v1(self) -> None:
        alice = _as("alice-hw")
        alice.post(f"{_V3}/connect", json={"provider": "oura", "access_token": "abcd1234efgh5678"})
        assert alice.get(f"{_V1}/status/oura").json()["status"] == "connected"
        assert alice.get(f"{_V1}/oura/readiness").status_code == 200

    def test_v1_session_is_served_by_v3(self) -> None:
        alice = _as("alice-hw")
        sid = alice.post(f"{_V1}/standalone-session", json={"device_type": "polar_h10"}).json()[
            "session_id"
        ]
        assert alice.get(f"{_V3}/standalone-session/{sid}").status_code == 200

    def test_v1_disconnect_gates_v3_reads(self) -> None:
        alice = _as("alice-hw")
        alice.post(f"{_V3}/connect", json={"provider": "whoop", "access_token": "abcd1234efgh5678"})
        alice.post(f"{_V1}/providers/whoop/disconnect")
        assert alice.get(f"{_V3}/whoop/recovery").status_code == 403
