# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Group session socket moving between rooms
"""A socket that creates or joins another room leaves its previous room's presence.

Moving releases the previous room exactly as a disconnect does: the seat stays, the
socket stops receiving that room's frames, and the others hear ``participant_left`` while
it was still counted as present. Refused moves, joins of the same room, stale
memberships and other sockets of the same account are each kept as they were.
"""

from __future__ import annotations

import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from starlette.testclient import WebSocketTestSession

import fluctara.ws.group_session as ws_group
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.sessions.group import GroupRoomManager
from fluctara.ws import backplane
from fluctara.ws.backplane import room_channel
from tests.ws_backplane_discard_support import isolated_redis

_engine = create_engine(
    "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
)
_Session = sessionmaker(bind=_engine, autoflush=False, expire_on_commit=False)
#: Seconds after which a wait can only mean that something hangs.
HANG_S = 120


@pytest.fixture(autouse=True)
def _fresh_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Point the socket's per-message sessions at an isolated, empty database."""
    from fluctara.db.models import Base

    Base.metadata.drop_all(bind=_engine)
    Base.metadata.create_all(bind=_engine)
    monkeypatch.setattr(ws_group, "_session_factory", _Session)
    yield
    ws_group._room_clients.clear()


def _socket(client: TestClient, subject: str) -> Any:
    """Open one group socket authenticated as ``subject``."""
    return client.websocket_connect(f"/ws/group?token={create_token(subject, _AUTH_SECRET)}")


def _create(ws: WebSocketTestSession) -> dict[str, Any]:
    """Create a room on ``ws`` and return the ``room_created`` frame."""
    ws.send_json({"action": "create"})
    frame: dict[str, Any] = ws.receive_json()
    assert frame["type"] == "room_created"
    return frame


def _join(ws: WebSocketTestSession, code: str, name: str) -> dict[str, Any]:
    """Join by code on ``ws`` and return the answer."""
    ws.send_json({"action": "join", "code": code, "display_name": name})
    frame: dict[str, Any] = ws.receive_json()
    return frame


def _next_is_status(ws: WebSocketTestSession) -> None:
    """Assert that the next frame on ``ws`` is its own status answer, nothing queued before it."""
    ws.send_json({"action": "status"})
    assert ws.receive_json()["type"] == "room_status"


@pytest.fixture
def client() -> Iterator[TestClient]:
    """A client of the real application."""
    with TestClient(create_app()) as test_client:
        yield test_client


def test_creating_another_room_releases_the_previous_presence(client: TestClient) -> None:
    """The host hears the mover leave; the mover hears nothing of it and is only in B."""
    with _socket(client, "host") as host, _socket(client, "mover") as mover:
        room_a = _create(host)
        assert _join(mover, room_a["join_code"], "Mover")["type"] == "joined"
        assert host.receive_json()["type"] == "participant_joined"

        room_b = _create(mover)

        assert host.receive_json() == {"type": "participant_left", "user_id": "mover"}
        _next_is_status(mover)
        assert "mover" not in ws_group._room_clients[room_a["room_id"]]
        assert "mover" in ws_group._room_clients[room_b["room_id"]]


def test_joining_another_room_releases_the_previous_presence(client: TestClient) -> None:
    """A join into a second host's room releases the first room the same way."""
    with (
        _socket(client, "host-a") as host_a,
        _socket(client, "host-b") as host_b,
        _socket(client, "mover") as mover,
    ):
        room_a = _create(host_a)
        room_b = _create(host_b)
        assert _join(mover, room_a["join_code"], "Mover")["type"] == "joined"
        assert host_a.receive_json()["type"] == "participant_joined"

        assert _join(mover, room_b["join_code"], "Mover")["room_id"] == room_b["room_id"]

        assert host_a.receive_json() == {"type": "participant_left", "user_id": "mover"}
        assert host_b.receive_json()["type"] == "participant_joined"
        _next_is_status(mover)
        assert "mover" not in ws_group._room_clients[room_a["room_id"]]


def test_a_refused_join_keeps_the_socket_in_its_room(client: TestClient) -> None:
    """A join the manager refuses changes nothing about the room the socket is in."""
    with _socket(client, "host") as host, _socket(client, "mover") as mover:
        room_a = _create(host)
        assert _join(mover, room_a["join_code"], "Mover")["type"] == "joined"
        assert host.receive_json()["type"] == "participant_joined"
        own = ws_group._room_clients[room_a["room_id"]]["mover"]

        mover.send_json({"action": "join", "room_id": "no-such-room"})
        assert mover.receive_json() == {"type": "error", "msg": "cannot join room"}

        assert ws_group._room_clients[room_a["room_id"]]["mover"] is own
        _next_is_status(host)


def test_a_refused_join_from_a_stale_membership_keeps_the_entry(client: TestClient) -> None:
    """A stale socket whose join is refused stays registered until a room action revalidates."""
    with _socket(client, "host") as host, _socket(client, "mover") as mover:
        room_a = _create(host)
        assert _join(mover, room_a["join_code"], "Mover")["type"] == "joined"
        assert host.receive_json()["type"] == "participant_joined"
        db = _Session()
        try:
            assert GroupRoomManager(db=db).leave_room(room_a["room_id"], "mover") is not None
        finally:
            db.close()

        mover.send_json({"action": "join", "room_id": "no-such-room"})
        assert mover.receive_json() == {"type": "error", "msg": "cannot join room"}

        assert "mover" in ws_group._room_clients[room_a["room_id"]]


def test_joining_the_same_room_releases_nothing(client: TestClient) -> None:
    """A second join of the room the socket is in keeps its presence and says no leave."""
    with _socket(client, "host") as host, _socket(client, "mover") as mover:
        room_a = _create(host)
        assert _join(mover, room_a["join_code"], "Mover")["type"] == "joined"
        assert host.receive_json()["type"] == "participant_joined"

        assert _join(mover, room_a["join_code"], "Mover")["room_id"] == room_a["room_id"]

        assert host.receive_json()["type"] == "participant_joined"
        _next_is_status(host)
        assert "mover" in ws_group._room_clients[room_a["room_id"]]


def test_a_stale_membership_moves_without_telling_the_room(client: TestClient) -> None:
    """A seat already gone in the database clears its entry and broadcasts nothing."""
    with _socket(client, "host") as host, _socket(client, "mover") as mover:
        room_a = _create(host)
        assert _join(mover, room_a["join_code"], "Mover")["type"] == "joined"
        assert host.receive_json()["type"] == "participant_joined"
        db = _Session()
        try:
            assert GroupRoomManager(db=db).leave_room(room_a["room_id"], "mover") is not None
        finally:
            db.close()

        _create(mover)

        _next_is_status(host)
        assert "mover" not in ws_group._room_clients[room_a["room_id"]]


def test_another_socket_of_the_account_keeps_its_presence(client: TestClient) -> None:
    """Only the moving socket's own entry is released, never a newer socket of the account."""
    with (
        _socket(client, "host") as host,
        _socket(client, "mover") as first,
        _socket(client, "mover") as second,
    ):
        room_a = _create(host)
        assert _join(first, room_a["join_code"], "Mover")["type"] == "joined"
        assert host.receive_json()["type"] == "participant_joined"
        assert _join(second, room_a["join_code"], "Mover")["type"] == "joined"
        assert host.receive_json()["type"] == "participant_joined"
        newer = ws_group._room_clients[room_a["room_id"]]["mover"]

        _create(first)

        _next_is_status(host)
        assert ws_group._room_clients[room_a["room_id"]]["mover"] is newer


def test_a_tab_that_joins_during_the_move_keeps_its_presence(client: TestClient) -> None:
    """A tab that joins while the other one moves away stays in the room.

    Both changes wait for the one database worker. The mover still holds the room when it asks
    whether its seat is there, and the answer comes after the other tab has joined.
    """
    waiting, go_on = threading.Event(), threading.Event()

    def hold_the_worker(*_call: Any) -> None:
        """Keep the first query of the move waiting until the other tab has asked to join."""
        waiting.set()
        assert go_on.wait(HANG_S)

    with (
        _socket(client, "host") as host,
        _socket(client, "mover") as first,
        _socket(client, "mover") as second,
    ):
        room_a = _create(host)
        assert _join(first, room_a["join_code"], "Mover")["type"] == "joined"
        assert host.receive_json()["type"] == "participant_joined"

        event.listen(_engine, "before_cursor_execute", hold_the_worker)
        try:
            first.send_json({"action": "create"})
            assert waiting.wait(HANG_S)
            second.send_json({"action": "join", "code": room_a["join_code"]})
            # The loop answers in the order of arrival, so the join stands in line now.
            host.send_json({"action": "ping", "t0": 1})
            assert host.receive_json()["type"] == "pong"
            go_on.set()
            assert first.receive_json()["type"] == "room_created"
            assert second.receive_json()["type"] == "joined"
            assert host.receive_json()["type"] == "participant_joined"
            _next_is_status(host)
            _next_is_status(second)
            assert "mover" in ws_group._room_clients[room_a["room_id"]]
        finally:
            go_on.set()
            event.remove(_engine, "before_cursor_execute", hold_the_worker)


def test_moving_off_the_last_local_presence_unsubscribes_the_room(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Through a real Redis backplane, the room left empty drops its channel; the new one holds."""
    with isolated_redis(tmp_path) as url:
        monkeypatch.setenv("FLUCTARA_REDIS_URL", url)
        with TestClient(create_app()) as live, _socket(live, "mover") as mover:
            active = backplane.active()
            assert active is not None
            room_a = _create(mover)
            assert room_channel(room_a["room_id"]) in active.subscribed_room_channels

            room_b = _create(mover)

            _next_is_status(mover)
            assert room_a["room_id"] not in ws_group._room_clients
            assert room_channel(room_a["room_id"]) not in active.subscribed_room_channels
            assert room_channel(room_b["room_id"]) in active.subscribed_room_channels
