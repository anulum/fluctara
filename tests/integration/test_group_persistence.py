# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Group Room Persistence Tests
"""Persistence contract for the group-session room store.

Pins the Tier 4.1 conversion of ``GroupRoomManager`` onto the ORM store:
rooms, rosters, lifecycle timestamps and EVS scores survive a process restart
(simulated by a brand-new manager over a brand-new session on the same
database); the REST routes and the ``/ws/group`` socket serve ONE store — the
two previously independent module-global managers made a room created on one
surface invisible to the other; the stored row shape (engine/entity/owner
column) is pinned; concurrent joins cannot overfill a room (the in-memory
predecessor's check-then-append race); the REST end response is the
post-mutation snapshot; and an externally purged room is reported as missing
by the socket's per-message reads.
"""

from __future__ import annotations

from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import fluctara.ws.group_session as ws_group
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.db.deps import get_db
from fluctara.db.models import Base, GenericStore
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import PURPOSE_REGISTRY_VERSION
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.sessions.group import GroupRoomManager, RoomStatus
from fluctara.ws.auth import BIOMETRIC_CHOICE_REQUIRED

_BASE = "/api/v1/sessions/group"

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
def _fresh_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Isolated empty database per test, served to REST and the WS factory alike."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    monkeypatch.setattr(ws_group, "_session_factory", _TestSession)
    yield


@pytest.fixture(autouse=True)
def _isolated_rights(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A private rights store per test; nobody has the biometric choice until granted."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    yield
    reset_rights_store()


def _grant_biometric(subject: str) -> None:
    get_rights_store().record_grant(
        subject,
        "PUR-BIOMETRIC",
        PURPOSE_REGISTRY_VERSION,
        granted=True,
        decision_code="test.granted",
    )


def _as(uid: str) -> TestClient:
    client = TestClient(_app)
    client.headers["Authorization"] = f"Bearer {create_token(uid, _AUTH_SECRET)}"
    return client


def _ws_url(uid: str) -> str:
    return f"/ws/group?token={create_token(uid, _AUTH_SECRET)}"


def _host_room(host: TestClient, **overrides: Any) -> str:
    body: dict[str, Any] = {"max_participants": 5, **overrides}
    r = host.post(f"{_BASE}/rooms", json=body)
    assert r.status_code == 200, r.text
    return str(r.json()["room_id"])


def _fresh_manager() -> GroupRoomManager:
    """A restart-equivalent reader: new manager, new session, no shared state."""
    return GroupRoomManager(db=_TestSession())


class TestRestartSurvival:
    def test_room_and_roster_survive_restart(self) -> None:
        alice, carol = _as("gp_alice"), _as("gp_carol")
        rid = _host_room(alice, protocol_id="calm_circle")
        joined = carol.post(f"{_BASE}/rooms/{rid}/join", json={"display_name": "Carol"})
        assert joined.json()["joined"] is True

        room = _fresh_manager().get_room(rid)
        assert room is not None
        assert room.host_user_id == "gp_alice"
        assert room.protocol_id == "calm_circle"
        assert room.max_participants == 5
        assert room.status == RoomStatus.WAITING
        assert [p.user_id for p in room.participants] == ["gp_carol"]
        assert room.participants[0].display_name == "Carol"
        assert room.participants[0].joined_at

    def test_lifecycle_timestamps_survive_restart(self) -> None:
        alice = _as("gp2_alice")
        rid = _host_room(alice)
        assert alice.post(f"{_BASE}/rooms/{rid}/start").json()["started"] is True

        active = _fresh_manager().get_room(rid)
        assert active is not None
        assert active.status == RoomStatus.ACTIVE
        assert active.started_at

        assert alice.post(f"{_BASE}/rooms/{rid}/end").json()["status"] == "ended"
        ended = _fresh_manager().get_room(rid)
        assert ended is not None
        assert ended.status == RoomStatus.ENDED
        assert ended.ended_at

    def test_evs_scores_survive_restart(self) -> None:
        _grant_biometric("gp3_host")
        host = _as("gp3_host")
        with host.websocket_connect(_ws_url("gp3_host")) as ws:
            ws.send_json({"action": "create", "display_name": "Hostess"})
            rid = ws.receive_json()["room_id"]
            ws.send_json({"action": "evs_update", "evs_score": 80.0})
            assert ws.receive_json()["group_avg"] == 80.0

        room = _fresh_manager().get_room(rid)
        assert room is not None
        assert room.participants[0].evs_score == 80.0
        assert _fresh_manager().group_evs_avg(rid) == 80.0
        assert host.get(f"{_BASE}/rooms/{rid}/evs").json() == {"evs_avg": 80.0}

    def test_evs_needs_the_biometric_choice_and_withdrawal_clears_it(self) -> None:
        """No choice, no score stored or sent; withdrawing clears it and keeps the seat."""
        host = _as("gp_evs_host")
        with host.websocket_connect(_ws_url("gp_evs_host")) as ws:
            ws.send_json({"action": "create", "display_name": "Hostess"})
            rid = ws.receive_json()["room_id"]
            ws.send_json({"action": "evs_update", "evs_score": 80.0})
            assert ws.receive_json() == BIOMETRIC_CHOICE_REQUIRED
            assert _fresh_manager().group_evs_avg(rid) is None

            _grant_biometric("gp_evs_host")
            ws.send_json({"action": "evs_update", "evs_score": 80.0})
            assert ws.receive_json()["group_avg"] == 80.0

        withdrawn = host.post("/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC")
        assert withdrawn.json() == {"withdrawn": True}
        room = _fresh_manager().get_room(rid)
        assert room is not None
        assert [(p.user_id, p.evs_score) for p in room.participants] == [("gp_evs_host", None)]
        assert host.get(f"{_BASE}/rooms/{rid}/evs").json() == {"evs_avg": None}


class TestUnifiedSurfaces:
    def test_ws_created_room_served_by_rest(self) -> None:
        host = _as("uni_host")
        with host.websocket_connect(_ws_url("uni_host")) as ws:
            ws.send_json({"action": "create", "protocol_id": "sync_breath"})
            rid = ws.receive_json()["room_id"]

        read = host.get(f"{_BASE}/rooms/{rid}")
        assert read.status_code == 200
        body = read.json()
        assert body["room_id"] == rid
        assert body["host_user_id"] == "uni_host"
        assert body["protocol_id"] == "sync_breath"
        # The WS create enrols the host as the first participant.
        assert [p["user_id"] for p in body["participants"]] == ["uni_host"]

    def test_rest_created_room_joinable_via_ws(self) -> None:
        alice, guest = _as("uni2_alice"), _as("uni2_guest")
        rid = _host_room(alice)
        with guest.websocket_connect(_ws_url("uni2_guest")) as ws:
            ws.send_json({"action": "join", "room_id": rid, "display_name": "Guest"})
            assert ws.receive_json() == {"type": "joined", "room_id": rid}

        roster = alice.get(f"{_BASE}/rooms/{rid}").json()["participants"]
        assert [p["user_id"] for p in roster] == ["uni2_guest"]


class TestStoreShape:
    def test_room_is_one_row_with_host_on_owner_column(self) -> None:
        alice = _as("shape_alice")
        rid = _host_room(alice)
        db = _TestSession()
        try:
            rows = db.query(GenericStore).all()
            assert len(rows) == 1
            row = rows[0]
            assert row.engine == "group"
            assert row.entity_type == "room"
            assert row.entity_id == rid
            assert row.user_id == "shape_alice"
        finally:
            db.close()


class TestJoinRaceAtomicity:
    def test_concurrent_joins_cannot_overfill_the_room(self) -> None:
        room = _fresh_manager().create_room("race_host", max_participants=3)

        def _join(i: int) -> bool:
            return _fresh_manager().join_room(room.room_id, f"racer_{i}", f"R{i}")

        with ThreadPoolExecutor(max_workers=8) as pool:
            outcomes = list(pool.map(_join, range(8)))

        assert sum(outcomes) == 3
        final = _fresh_manager().get_room(room.room_id)
        assert final is not None
        assert len(final.participants) == 3
        assert len({p.user_id for p in final.participants}) == 3


class TestEndReturnsPostState:
    def test_rest_end_response_is_the_post_mutation_snapshot(self) -> None:
        alice = _as("end_alice")
        rid = _host_room(alice)
        ended = alice.post(f"{_BASE}/rooms/{rid}/end")
        assert ended.status_code == 200
        body = ended.json()
        assert body["status"] == "ended"
        assert body["ended_at"] is not None
        # The response body equals the persisted truth, not a stale pre-image.
        assert alice.get(f"{_BASE}/rooms/{rid}").json() == body


def _purge_room(room_id: str) -> None:
    db = _TestSession()
    try:
        db.query(GenericStore).filter(GenericStore.entity_id == room_id).delete()
        db.commit()
    finally:
        db.close()


class TestExternalPurge:
    """Per-message sessions make an externally deleted room visible mid-socket."""

    def test_ws_status_after_purge_reports_not_found(self) -> None:
        host = _as("purge_host")
        with host.websocket_connect(_ws_url("purge_host")) as ws:
            ws.send_json({"action": "create"})
            rid = ws.receive_json()["room_id"]
            _purge_room(rid)
            ws.send_json({"action": "status"})
            assert ws.receive_json() == {"type": "error", "msg": "room not found"}

    def test_ws_end_after_purge_reports_not_found(self) -> None:
        host = _as("purge2_host")
        with host.websocket_connect(_ws_url("purge2_host")) as ws:
            ws.send_json({"action": "create"})
            rid = ws.receive_json()["room_id"]
            _purge_room(rid)
            ws.send_json({"action": "end"})
            assert ws.receive_json() == {"type": "error", "msg": "room not found"}
