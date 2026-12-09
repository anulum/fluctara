# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Mobile Platform Persistence Round-Trip Tests
"""Restart-survival round-trips for the ORM-backed mobile suite.

The point of Tier 4.1 wiring: device registrations, offline sync queues,
HealthKit authorisations and Google Fit connections written through the HTTP
routes must land in the ORM ``GenericStore`` (engine ``"mobile"``) and be
served back by a *different* ``MobileSuite`` on a *different* session bound to
the same database — the situation after a process restart. The former
module-global in-memory suite lost every device pairing, queued offline edit
and health authorisation on restart.

Entity model pinned here: a ``device`` row per registration (owner on the
``user_id`` column, listing recovered into registration order), ONE ``queue``
row per device holding its append-ordered items (appends run through the
atomic ``_mutate``, so concurrent submissions all land), a ``healthkit`` row
per user, and a ``googlefit`` row per user that stores only the MASKED OAuth
token — the raw token never reaches the database.
"""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from fluctara.db.deps import get_db
from fluctara.db.engine import sqlite_url_for_path
from fluctara.db.models import Base, GenericStore
from fluctara.mobile.suite import MobileSuite
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_BASE = "/api/v1/mobile"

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


def _register(client: TestClient, platform: str = "ios", **info: Any) -> dict[str, Any]:
    r = client.post(f"{_BASE}/device/register", json={"platform": platform, "device_info": info})
    assert r.status_code == 200, r.text
    return dict(r.json())


class TestRestartSurvival:
    def test_device_registration_survives_a_restart(self) -> None:
        wire = _register(_as("alice-mob"), "android", push_token="tok-a", device_model="Pixel")

        # "Restart": a brand-new suite on a brand-new session, same database.
        with _TestSession() as fresh_db:
            devices = MobileSuite(db=fresh_db).get_user_devices("alice-mob")
        assert devices == [wire]

    def test_push_token_update_survives_a_restart(self) -> None:
        alice = _as("alice-mob")
        did = _register(alice)["device_id"]
        r = alice.patch(f"{_BASE}/device/{did}/push-token", json={"push_token": "fresh-tok"})
        assert r.status_code == 200, r.text

        with _TestSession() as fresh_db:
            revived = MobileSuite(db=fresh_db)
            (device,) = revived.get_user_devices("alice-mob")
            assert device["push_token"] == "fresh-tok"
            # The revived token is what push delivery counts on.
            assert revived.send_notification("alice-mob", "Hi", "There")["total_sent"] == 1

    def test_sync_queue_survives_a_restart(self) -> None:
        alice = _as("alice-mob")
        did = _register(alice)["device_id"]
        for rid in ("res-1", "res-2"):
            r = alice.post(
                f"{_BASE}/sync/queue",
                json={
                    "device_id": did,
                    "action": "create",
                    "resource_type": "session",
                    "resource_id": rid,
                },
            )
            assert r.status_code == 200, r.text

        with _TestSession() as fresh_db:
            revived = MobileSuite(db=fresh_db)
            status = revived.get_sync_status(did, owner="alice-mob")
            assert status["total_queued"] == 2
            assert status["pending_count"] == 2
            # Conflict detection reads the persisted queue: replaying a queued
            # resource as an update conflicts even after the restart.
            results = revived.process_sync_batch(
                did,
                [
                    {"item_id": "a", "resource_id": "res-1", "action": "update"},
                    {"item_id": "b", "resource_id": "res-9", "action": "update"},
                ],
                owner="alice-mob",
            )
            by_id = {r["item_id"]: r["sync_status"] for r in results}
            assert by_id["a"] == "conflict"
            assert by_id["b"] == "synced"

    def test_healthkit_authorisation_survives_a_restart(self) -> None:
        alice = _as("alice-mob")
        r = alice.post(f"{_BASE}/healthkit/authorize", json={"types": ["heart_rate", "hrv"]})
        assert r.status_code == 200, r.text

        with _TestSession() as fresh_db:
            synced = MobileSuite(db=fresh_db).healthkit_sync(
                "alice-mob", {"heart_rate": 61, "hrv": 48.0, "steps": 4000}
            )
        assert synced["synced_fields"] == {"heart_rate": 61, "hrv": 48.0}
        assert synced["skipped_fields"] == ["steps"]

    def test_device_listing_recovers_registration_order(self) -> None:
        alice = _as("alice-mob")
        for platform in ("ios", "android", "web"):
            _register(alice, platform)

        with _TestSession() as fresh_db:
            devices = MobileSuite(db=fresh_db).get_user_devices("alice-mob")
        assert [d["platform"] for d in devices] == ["ios", "android", "web"]


class TestOwnerScoping:
    def test_re_pointed_owner_column_folds_into_not_found(self) -> None:
        alice = _as("alice-mob")
        did = _register(alice)["device_id"]

        # Simulate a corrupted / re-pointed owner column: the scoping decision
        # must sit on the column, not on the JSON payload.
        with _TestSession() as db:
            row = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == "mobile",
                    GenericStore.entity_type == "device",
                    GenericStore.entity_id == did,
                )
                .one()
            )
            row.user_id = "mallory"
            db.commit()

        assert (
            alice.patch(f"{_BASE}/device/{did}/push-token", json={"push_token": "x"}).status_code
            == 404
        )
        assert alice.get(f"{_BASE}/sync/status/{did}").status_code == 404
        assert alice.get(f"{_BASE}/device/user").json()["devices"] == []

    def test_queue_row_carries_the_device_owner(self) -> None:
        alice = _as("alice-mob")
        did = _register(alice)["device_id"]
        alice.post(
            f"{_BASE}/sync/queue",
            json={"device_id": did, "action": "create", "resource_type": "s", "resource_id": "r"},
        )

        with _TestSession() as db:
            row = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == "mobile",
                    GenericStore.entity_type == "queue",
                    GenericStore.entity_id == did,
                )
                .one()
            )
        assert row.user_id == "alice-mob"


class TestStoreShape:
    def test_rows_present_with_expected_kinds(self) -> None:
        alice = _as("alice-mob")
        did = _register(alice)["device_id"]
        alice.post(
            f"{_BASE}/sync/queue",
            json={"device_id": did, "action": "create", "resource_type": "s", "resource_id": "r"},
        )
        alice.post(f"{_BASE}/healthkit/authorize", json={"types": ["steps"]})
        alice.post(f"{_BASE}/googlefit/connect", json={"oauth_token": "oauth-raw-1234"})

        with _TestSession() as db:
            rows = {
                (r.entity_type, r.entity_id)
                for r in db.query(GenericStore).filter(GenericStore.engine == "mobile").all()
            }
        assert rows == {
            ("device", did),
            ("queue", did),
            ("healthkit", "alice-mob"),
            ("googlefit", "alice-mob"),
        }

    def test_raw_oauth_token_never_reaches_the_store(self) -> None:
        _as("alice-mob").post(
            f"{_BASE}/googlefit/connect", json={"oauth_token": "SECRET-RAW-OAUTH-VALUE"}
        )
        with _TestSession() as db:
            row = (
                db.query(GenericStore)
                .filter(
                    GenericStore.engine == "mobile",
                    GenericStore.entity_type == "googlefit",
                )
                .one()
            )
        assert "SECRET-RAW-OAUTH-VALUE" not in row.data_json
        assert "SECR****" in row.data_json

    def test_queue_appends_into_one_row_per_device(self) -> None:
        alice = _as("alice-mob")
        did = _register(alice)["device_id"]
        for rid in ("r1", "r2", "r3"):
            alice.post(
                f"{_BASE}/sync/queue",
                json={
                    "device_id": did,
                    "action": "create",
                    "resource_type": "s",
                    "resource_id": rid,
                },
            )

        with _TestSession() as db:
            rows = (
                db.query(GenericStore)
                .filter(GenericStore.engine == "mobile", GenericStore.entity_type == "queue")
                .all()
            )
        assert len(rows) == 1
        with _TestSession() as fresh_db:
            status = MobileSuite(db=fresh_db).get_sync_status(did, owner="alice-mob")
        assert status["total_queued"] == 3


class TestConcurrentQueueAppends:
    def test_concurrent_appends_all_land(self, tmp_path: Path) -> None:
        # Store-level pin on a FILE-backed database with one session per
        # thread (playbook: StaticPool's single shared connection is the wrong
        # oracle for cross-session races). The whole append runs under the
        # per-key stripe lock, so eight concurrent offline edits serialise and
        # every one of them survives — the former dict `setdefault().append()`
        # under no lock could lose items.
        engine = create_engine(sqlite_url_for_path(f"{tmp_path}/mobile.db"))
        Base.metadata.create_all(bind=engine)
        session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

        with session_factory() as db:
            did = MobileSuite(db=db).register_device("worker", "android").device_id

        def _append(i: int) -> None:
            with session_factory() as db:
                MobileSuite(db=db).queue_sync_action(
                    did, "create", "session", f"res-{i}", owner="worker"
                )

        with ThreadPoolExecutor(max_workers=8) as pool:
            list(pool.map(_append, range(8)))

        with session_factory() as db:
            status = MobileSuite(db=db).get_sync_status(did, owner="worker")
        assert status["total_queued"] == 8
        assert status["pending_count"] == 8
