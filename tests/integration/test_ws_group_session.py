# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ws Group Session
"""Contract tests for the ``/ws/group`` socket over the persistent room store.

The socket has no request scope, so ``fluctara.ws.group_session`` opens one
short-lived database session per received message from its module-level
``_session_factory``; the autouse fixture points that factory at an isolated
StaticPool database and resets it per test.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any, cast

import pytest
from fastapi import WebSocket
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool
from starlette.websockets import WebSocketDisconnect

import fluctara.ws.group_session as ws_group
from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.db.models import Base
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app

_test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
_TestSession = sessionmaker(bind=_test_engine, autoflush=False, expire_on_commit=False)

_app = None
_token = None


@pytest.fixture(autouse=True)
def _fresh_db(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Route the socket's per-message sessions at an isolated, empty database."""
    Base.metadata.drop_all(bind=_test_engine)
    Base.metadata.create_all(bind=_test_engine)
    monkeypatch.setattr(ws_group, "_session_factory", _TestSession)
    yield


@pytest.fixture(autouse=True)
def _biometric_choice_given(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A private rights store per test in which the socket's user gave the biometric choice."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    get_rights_store().record_grant(
        "test",
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )
    yield
    reset_rights_store()


def _ws_url(path: str) -> str:
    global _token
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    return f"{path}?token={_token}"


def _fresh_client() -> TestClient:
    global _app, _token
    if _app is None:
        _app = create_app()
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {_token}"
    return c


def test_ws_group_create_room() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        # Identity comes from the token subject; no client user_id is needed.
        ws.send_json({"action": "create", "protocol_id": "alpha"})
        resp = ws.receive_json()
        assert resp["type"] == "room_created"
        assert "room_id" in resp
        assert resp["protocol_id"] == "alpha"


def test_ws_group_create_binds_host_to_token_subject() -> None:
    """The room host is the authenticated subject, not any client-supplied id."""
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "create", "display_name": "Host"})
        assert ws.receive_json()["type"] == "room_created"
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert [p["user_id"] for p in resp["participants"]] == ["test"]


def test_ws_group_create_rejects_spoofed_user_id() -> None:
    """A create naming a different user than the token subject is forbidden."""
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "create", "user_id": "victim", "protocol_id": "alpha"})
        resp = ws.receive_json()
        assert resp == {"type": "error", "msg": "forbidden user_id"}


def test_ws_group_join_rejects_spoofed_user_id() -> None:
    """A join naming a different user than the token subject is forbidden."""
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json(
            {"action": "join", "user_id": "victim", "room_id": "fake", "display_name": "Alice"},
        )
        resp = ws.receive_json()
        assert resp == {"type": "error", "msg": "forbidden user_id"}


def test_ws_group_join_requires_room_id() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "join", "display_name": "Alice"})
        resp = ws.receive_json()
        assert resp == {"type": "error", "msg": "room_id or code required"}


def test_ws_group_join_nonexistent_room() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json(
            {"action": "join", "room_id": "fake", "display_name": "Alice"},
        )
        resp = ws.receive_json()
        assert resp == {"type": "error", "msg": "cannot join room"}


def _client_for(subject: str) -> tuple[TestClient, str]:
    """Return an authenticated client and its query token for one subject."""
    token = create_token(subject, _AUTH_SECRET)
    client = TestClient(_app if _app is not None else create_app())
    client.headers["Authorization"] = f"Bearer {token}"
    return client, token


def test_ws_group_guest_joins_room_under_own_identity() -> None:
    """A second user joins a host's room; the participant id is the joiner's token."""
    _fresh_client()  # ensure the shared app exists
    assert _app is not None
    host_token = create_token("host", _AUTH_SECRET)
    guest_token = create_token("guest", _AUTH_SECRET)
    with (
        TestClient(_app) as sockets,
        sockets.websocket_connect(f"/ws/group?token={host_token}") as host,
    ):
        host.send_json({"action": "create"})
        created = host.receive_json()
        room_id = created["room_id"]
        with sockets.websocket_connect(f"/ws/group?token={guest_token}") as guest:
            # A room id alone admits only the invited; the host's join code admits the guest.
            guest.send_json(
                {"action": "join", "code": created["join_code"], "display_name": "Guest"}
            )
            joined = guest.receive_json()
            assert (joined["type"], joined["room_id"]) == ("joined", room_id)
            # The host is told the joiner is "guest" — the joiner's own token subject.
            assert host.receive_json() == {
                "type": "participant_joined",
                "user_id": "guest",
                "display_name": "Guest",
            }


def test_ws_group_status_before_join() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "error"


def test_ws_group_evs_update() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        # Create and start
        ws.send_json({"action": "create"})
        resp = ws.receive_json()
        _ = resp["room_id"]

        ws.send_json({"action": "start"})
        resp = ws.receive_json()
        assert resp["type"] == "session_started"

        ws.send_json({"action": "evs_update", "evs_score": 0.75})
        resp = ws.receive_json()
        assert resp["type"] == "evs_update"
        assert resp["evs_score"] == 0.75
        # One score, shared with nobody: the sender sees it, and there is no group average.
        assert resp["group_avg"] is None


def test_ws_group_chat() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "create"})
        ws.receive_json()

        ws.send_json({"action": "chat", "text": "Hello group!"})
        resp = ws.receive_json()
        assert resp["type"] == "chat"
        assert resp["text"] == "Hello group!"


def test_ws_group_end_session() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "create"})
        ws.receive_json()

        ws.send_json({"action": "start"})
        ws.receive_json()

        ws.send_json({"action": "end"})
        resp = ws.receive_json()
        assert resp["type"] == "session_ended"


def test_ws_group_room_status() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "create"})
        ws.receive_json()

        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "room_status"
        assert "participants" in resp
        assert "status" in resp


def test_ws_group_unknown_action() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"


# ---------------------------------------------------------------------------
# in-room / validation guard paths relocated from the dissolved
# test_ws_coverage.py bucket — the only cover of the not-in-a-room, text-
# required, evs_score-required and cannot-start branches
# (ws/group_session.py:126-133, 138-143, 158-163, 198-199).
# ---------------------------------------------------------------------------


def test_ws_group_chat_empty_text_error() -> None:
    """Chat with empty text is rejected with 'text required'."""
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "create"})
        ws.receive_json()
        ws.send_json({"action": "chat", "text": ""})
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert "text required" in resp["msg"]


def test_ws_group_chat_missing_text_key() -> None:
    """A chat with no text key hits the same 'text required' guard."""
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "create"})
        ws.receive_json()
        ws.send_json({"action": "chat"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert "text required" in resp["msg"]


def test_ws_group_pause_needs_a_room() -> None:
    """Pausing or resuming outside a room is refused."""
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        for action in ("pause", "resume"):
            ws.send_json({"action": action})
            assert ws.receive_json() == {"type": "error", "msg": "not in a room"}


def test_ws_group_share_needs_a_room() -> None:
    """Choosing a sharing scope outside a room is refused."""
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "share", "share": "none"})
        assert ws.receive_json() == {"type": "error", "msg": "not in a room"}


def test_ws_group_evs_update_no_score() -> None:
    """evs_update without an evs_score is rejected."""
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "create"})
        ws.receive_json()
        ws.send_json({"action": "evs_update"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert "evs_score" in resp["msg"]


def test_ws_group_evs_update_not_in_room() -> None:
    """evs_update before joining a room is rejected."""
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "evs_update", "evs_score": 0.5})
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert "not in a room" in resp["msg"]


def test_ws_group_start_not_in_room() -> None:
    """start before joining a room is rejected."""
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "start"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert "not in a room" in resp["msg"]


def test_ws_group_end_not_in_room() -> None:
    """end before joining a room is rejected."""
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "end"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert "not in a room" in resp["msg"]


def test_ws_group_chat_not_in_room() -> None:
    """chat before joining a room is rejected."""
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "chat", "text": "hello"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert "not in a room" in resp["msg"]


def test_ws_group_start_already_active() -> None:
    """Starting an already-active room is rejected with 'cannot start'."""
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "create"})
        ws.receive_json()
        ws.send_json({"action": "start"})
        ws.receive_json()  # session_started
        ws.send_json({"action": "start"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert "cannot start" in resp["msg"]


# ---------------------------------------------------------------------------
# socket plumbing: unauthenticated upgrade, dead-client eviction, and the
# production session factory the tests otherwise monkeypatch away
# ---------------------------------------------------------------------------


def test_ws_group_rejects_missing_auth() -> None:
    """An upgrade with neither cookie nor token is closed before any action."""
    with (
        pytest.raises(WebSocketDisconnect),
        _fresh_client().websocket_connect("/ws/group"),
    ):
        pass


class _DeadSocket:
    async def send_json(self, payload: dict[str, Any]) -> None:
        raise RuntimeError(f"dead socket: {payload['type']}")


class _LiveSocket:
    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []

    async def send_json(self, payload: dict[str, Any]) -> None:
        self.sent.append(payload)


def test_broadcast_evicts_dead_clients() -> None:
    """A socket that fails during send is dropped; live peers still receive."""
    live = _LiveSocket()
    ws_group._room_clients["evict_room"] = {
        "dead": cast(WebSocket, _DeadSocket()),
        "live": cast(WebSocket, live),
    }
    try:
        asyncio.run(ws_group._broadcast_room("evict_room", {"type": "chat"}))
        assert set(ws_group._room_clients["evict_room"]) == {"live"}
        assert live.sent == [{"type": "chat"}]
    finally:
        ws_group._room_clients.pop("evict_room", None)


def test_default_session_factory_delegates_to_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    """The production factory opens its session via `fluctara.db.engine.get_session`."""
    sentinel = object()
    monkeypatch.setattr("fluctara.db.engine.get_session", lambda: sentinel)
    assert ws_group._default_session_factory() is sentinel
