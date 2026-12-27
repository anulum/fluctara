# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Group room lifecycle
"""Exercise room completion, release and invitation state across real store boundaries."""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from dataclasses import asdict
from pathlib import Path
from threading import Barrier
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from fluctara.db.models import Base, GenericStore
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.rewards.store import RewardsStore
from fluctara.server import create_app
from fluctara.sessions.group import (
    JOIN_FAILURE_LIMIT,
    GroupRoom,
    GroupRoomManager,
    JoinAttemptsExceededError,
    RoomStatus,
    advance_release,
    average_tick,
    erase_group_seats,
    export_group_seats,
    export_hosted_room,
    forget_group_evs,
    server_now,
)


def test_host_end_retry_over_http() -> None:
    """A retried host request must return the first committed completion timestamp."""
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token('room-owner', get_auth_secret())}"
    rooms = "/api/v1/sessions/group/rooms"
    created = client.post(rooms, json={"max_participants": 4})
    assert created.status_code == 200
    endpoint = f"{rooms}/{created.json()['room_id']}"
    first = client.post(f"{endpoint}/end").json()
    assert first["status"] == "ended" and first["ended_at"]
    assert client.post(f"{endpoint}/end").json() == first
    assert client.get(endpoint).json()["ended_at"] == first["ended_at"]


def test_simultaneous_end_writes_once(tmp_path: Path) -> None:
    """Concurrent workers and a later retry must see a single version increment."""
    engine = create_engine(f"sqlite:///{tmp_path / 'rooms.db'}")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        manager = GroupRoomManager(db)
        rid = manager.create_room("host", host_display_name="Host").room_id
        assert manager.start_room(rid, "host")
        assert manager.pause_room(rid, "host") is not None
        version = select(GenericStore.version).where(
            GenericStore.entity_id == rid, GenericStore.entity_type == "room"
        )
        before = db.scalars(version).one()
    ready = Barrier(4)

    def finish(_: int) -> GroupRoom:
        """Open an independent transaction for each simultaneous request."""
        with Session(engine) as worker:
            ready.wait(timeout=120)
            result = GroupRoomManager(worker).end_room(rid)
            assert result is not None and result.status == RoomStatus.ENDED
            return result

    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(finish, range(4)))
    engine.dispose()
    with Session(engine) as reader:
        current = GroupRoomManager(reader)
        assert current.end_room(rid) == results[0]
        assert all(room == results[0] for room in results)
        assert reader.scalars(version).one() == before + 1
        assert current.history_for("host")[0]["ended_at"] == results[0].ended_at
    engine.dispose()


def test_host_leave_then_end_keeps_check_in() -> None:
    """A late end must retain a guest's post-session check-in and the original end."""
    manager = GroupRoomManager()
    rid = manager.create_room("host").room_id
    assert manager.join_room(rid, "guest", "Guest")
    left = manager.leave_room(rid, "host")
    assert left and left[1]
    saved = manager.check_in(rid, "guest", calm=4, note="after")
    assert saved
    ended = manager.end_room(rid)
    assert ended and ended.ended_at == left[0].ended_at
    assert ended == saved[0] and ended.participants[0].note == "after"


def test_real_invitation_lifecycle() -> None:
    """Enforce capacity, revocation and visibility across fresh database sessions."""
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    with Session(engine) as db:
        social = RewardsStore(db)
        manager = GroupRoomManager(db)
        rid = manager.create_room("host", max_participants=2).room_id
        other = manager.create_room("other").room_id
        public = manager.create_room("host", visibility="friends").room_id
        for account in ("a", "b", "c"):
            social.request_friend("host", account)
            social.request_friend(account, "host")
        social.request_friend("other", "a")
        social.request_friend("a", "other")
        assert not manager.invite(rid, "other", "a")
        assert manager.invite(other, "other", "a")
        assert manager.invite(rid, "host", "a")
        assert manager.invite(rid, "host", "a")
        assert manager.invite(rid, "host", "b")
        assert not manager.invite(rid, "host", "c")
    with Session(engine) as reader:
        rooms = GroupRoomManager(reader)
        assert [row["room_id"] for row in rooms.friends_rooms("a")] == [public]
        assert {row["room_id"] for row in rooms.invitations_for("a")} == {rid, other}
        assert rooms.join_by_id(rid, "c", "C") is None
        RewardsStore(reader).remove_friend("a", "host")
        assert [row["room_id"] for row in rooms.invitations_for("a")] == [other]
        assert rooms.invite(rid, "host", "c")
        joined = rooms.join_by_id(rid, "c", "C")
        assert joined and rooms.join_by_id(rid, "c", "C") == joined
        assert not rooms.invite(rid, "host", "c")
        assert rooms.invitations_for("c") == []
        assert rooms.join_by_id(public, "b", "B")
        assert rooms.end_room(rid)
        assert rooms.invitations_for("b") == []
        assert rooms.join_by_id(rid, "b", "B") is None
        assert rooms.delete_room(other, "other")
        assert rooms.invitations_for("a") == []
    engine.dispose()


def test_failed_code_limit_survives_a_valid_draw() -> None:
    """A real valid code must not bypass an account's exhausted attempt budget."""
    manager = GroupRoomManager()
    room = manager.create_room("host")
    for _ in range(JOIN_FAILURE_LIMIT):
        assert manager.join_by_code("invalid", "guest", "Guest") is None
    with pytest.raises(JoinAttemptsExceededError):
        manager.join_by_code(room.join_code, "guest", "Guest")
    assert manager.join_by_code(room.join_code, "another", "Another")


def test_resume_historical_release_and_withdrawal() -> None:
    """Resume a legacy room, release due bands and discard them on withdrawal."""
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    source = GroupRoomManager()
    rid = source.create_room("host").room_id
    for uid in ("a", "b", "c"):
        assert source.join_room(rid, uid, uid)
    snapshot = source.get_room(rid)
    assert snapshot
    data: dict[str, Any] = asdict(snapshot)
    tick = average_tick(server_now())
    for i, seat in enumerate(data["participants"]):
        seat.update(
            share="room",
            evs_score=50 + i,
            self_report_share="aggregate",
            calm=i + 2,
            evs_ring=[[tick - 8 + j, 44 + i + j] for j in range(7)],
        )
    assert advance_release(data, tick - 2)
    assert data["release"]["band"] is None
    assert advance_release(data, tick - 1)
    assert data["release"]["band"] is None
    assert export_hosted_room(data, "host")["participants"][0]["calm"] is None
    with Session(engine) as writer:
        writer.add(
            GenericStore(
                engine="group",
                entity_type="room",
                entity_id=rid,
                user_id="host",
                data_json=json.dumps(data),
            )
        )
        writer.commit()
    with Session(engine) as reader:
        rooms = GroupRoomManager(reader)
        first = rooms.refresh_room(rid)
        assert first
        assert first.shared_average_for("host") == 50
        assert first.shared_sync_for("host") == 1
        assert first.shared_feeling_for("host")["calm"] == 3
        assert rooms.get_room(rid) == first
        announced = rooms.post_evs(rid, "a", 51)
        assert announced and announced.average and announced.synchrony
        duplicate = rooms.post_evs(rid, "a", 51)
        assert duplicate and not duplicate.average and not duplicate.synchrony
        assert rooms.store_feeling(rid, "a", calm=2)
        assert rooms.set_share(rid, "c", "aggregate")
        hidden = rooms.get_room(rid)
        assert hidden and hidden.shared_average_for("host") is None
        assert hidden.shared_average_for("c") == 50
        seats = export_group_seats("c", reader)
        assert len(seats) == 1 and seats[0]["seat"]["evs_score"] == 52
        assert forget_group_evs("c", reader) == 1
        assert rooms.group_evs_avg(rid, "host") is None
        assert erase_group_seats("c", reader) == 1
        assert export_group_seats("c", reader) == []
        assert rooms.store_feeling(rid, "c", calm=4) is None
    engine.dispose()
