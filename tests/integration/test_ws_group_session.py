# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Group session WebSockets
"""Exercise invitations, consent, actions and delivery through the mounted group endpoint."""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import Iterator
from contextlib import ExitStack
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.db.engine import (
    default_database_url,
    get_engine,
    get_session,
    init_db,
    service_engine_cleanup,
)
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.sessions.group import GroupRoomManager
from fluctara.ws.group_session import reset_db_executor
from tests.asgi_websocket_support import json_socket
from tests.device_python import run_device_python
from tests.ws_backplane_delivery_support import worker_settings
from tests.ws_backplane_room_support import join


@pytest.fixture(autouse=True)
def _group_stores(tmp_path: Path) -> Iterator[None]:
    """Use the service's session factory and a separate consent record for each case."""
    with worker_settings(tmp_path, ""):
        release = service_engine_cleanup()
        reset_rights_store()
        try:
            get_rights_store().record_grant(
                "test",
                "PUR-BIOMETRIC",
                notice_version_for("PUR-BIOMETRIC"),
                granted=True,
                decision_code="test.granted",
            )
            yield
        finally:
            reset_db_executor()
            reset_rights_store()
            release()


def _group_url() -> str:
    """Sign in as the account that consented to biometric processing."""
    return f"/ws/group?token={create_token('test', get_auth_secret())}"


def test_ws_group_create_room(client: TestClient) -> None:
    """Room creation records the requested protocol and returns an identifier."""
    with client.websocket_connect(_group_url()) as ws:
        # Identity comes from the token subject; no client user_id is needed.
        ws.send_json({"action": "create", "protocol_id": "alpha"})
        resp = ws.receive_json()
        assert resp["type"] == "room_created"
        assert "room_id" in resp
        assert resp["protocol_id"] == "alpha"


def test_ws_group_create_binds_host_to_token_subject(client: TestClient) -> None:
    """The room host is the authenticated subject, not any client-supplied id."""
    with client.websocket_connect(_group_url()) as ws:
        ws.send_json({"action": "create", "display_name": "Host"})
        assert ws.receive_json()["type"] == "room_created"
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert [p["user_id"] for p in resp["participants"]] == ["test"]


def test_ws_group_create_rejects_spoofed_user_id(client: TestClient) -> None:
    """A create naming a different user than the token subject is forbidden."""
    with client.websocket_connect(_group_url()) as ws:
        ws.send_json({"action": "create", "user_id": "victim", "protocol_id": "alpha"})
        resp = ws.receive_json()
        assert resp == {"type": "error", "msg": "forbidden user_id"}


def test_ws_group_join_rejects_spoofed_user_id(client: TestClient) -> None:
    """A join naming a different user than the token subject is forbidden."""
    with client.websocket_connect(_group_url()) as ws:
        ws.send_json(
            {
                "action": "join",
                "user_id": "victim",
                "room_id": "missing-room",
                "display_name": "Alice",
            },
        )
        resp = ws.receive_json()
        assert resp == {"type": "error", "msg": "forbidden user_id"}


def test_ws_group_join_requires_room_id(client: TestClient) -> None:
    """A join requires a room identifier or an invitation code."""
    with client.websocket_connect(_group_url()) as ws:
        ws.send_json({"action": "join", "display_name": "Alice"})
        resp = ws.receive_json()
        assert resp == {"type": "error", "msg": "room_id or code required"}


def test_ws_group_join_nonexistent_room(client: TestClient) -> None:
    """An unknown room cannot be joined."""
    with client.websocket_connect(_group_url()) as ws:
        ws.send_json(
            {"action": "join", "room_id": "missing-room", "display_name": "Alice"},
        )
        resp = ws.receive_json()
        assert resp == {"type": "error", "msg": "cannot join room"}


def test_ws_group_guest_joins_room_under_own_identity(app: FastAPI) -> None:
    """A second user joins a host's room; the participant id is the joiner's token."""
    # A host using the legacy adapter and a guest using the current secret can share a room.
    host_token = create_token("host", _AUTH_SECRET)
    guest_token = create_token("guest", get_auth_secret())
    with (
        TestClient(app) as sockets,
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


def test_ws_group_status_before_join(client: TestClient) -> None:
    """A socket without a room cannot query a roster."""
    with client.websocket_connect(_group_url()) as ws:
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "error"


def test_ws_group_evs_update(client: TestClient) -> None:
    """The sole contributor receives their own score and no group average."""
    with client.websocket_connect(_group_url()) as ws:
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


def test_ws_group_chat(client: TestClient) -> None:
    """A room member receives the chat text they sent."""
    with client.websocket_connect(_group_url()) as ws:
        ws.send_json({"action": "create"})
        ws.receive_json()

        ws.send_json({"action": "chat", "text": "Hello group!"})
        resp = ws.receive_json()
        assert resp["type"] == "chat"
        assert resp["text"] == "Hello group!"


def test_ws_group_end_session(client: TestClient) -> None:
    """An active session accepts its host's end request."""
    with client.websocket_connect(_group_url()) as ws:
        ws.send_json({"action": "create"})
        ws.receive_json()

        ws.send_json({"action": "start"})
        ws.receive_json()

        ws.send_json({"action": "end"})
        resp = ws.receive_json()
        assert resp["type"] == "session_ended"


def test_ws_group_room_status(client: TestClient) -> None:
    """The room status includes the roster and lifecycle state."""
    with client.websocket_connect(_group_url()) as ws:
        ws.send_json({"action": "create"})
        ws.receive_json()

        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "room_status"
        assert "participants" in resp
        assert "status" in resp


def test_ws_group_unknown_action(client: TestClient) -> None:
    """Unsupported actions produce a refusal on the same connection."""
    with client.websocket_connect(_group_url()) as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"


# ---------------------------------------------------------------------------
# in-room / validation guard paths relocated from the dissolved
# test_ws_coverage.py bucket — the only cover of the not-in-a-room, text-
# required, evs_score-required and cannot-start branches
# (ws/group_session.py:126-133, 138-143, 158-163, 198-199).
# ---------------------------------------------------------------------------


def test_ws_group_chat_empty_text_error(client: TestClient) -> None:
    """Chat with empty text is rejected with 'text required'."""
    with client.websocket_connect(_group_url()) as ws:
        ws.send_json({"action": "create"})
        ws.receive_json()
        ws.send_json({"action": "chat", "text": ""})
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert "text required" in resp["msg"]


def test_ws_group_chat_missing_text_key(client: TestClient) -> None:
    """A chat with no text key hits the same 'text required' guard."""
    with client.websocket_connect(_group_url()) as ws:
        ws.send_json({"action": "create"})
        ws.receive_json()
        ws.send_json({"action": "chat"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert "text required" in resp["msg"]


def test_ws_group_pause_needs_a_room(client: TestClient) -> None:
    """Pausing or resuming outside a room is refused."""
    with client.websocket_connect(_group_url()) as ws:
        for action in ("pause", "resume"):
            ws.send_json({"action": action})
            assert ws.receive_json() == {"type": "error", "msg": "not in a room"}


def test_ws_group_share_needs_a_room(client: TestClient) -> None:
    """Choosing a sharing scope outside a room is refused."""
    with client.websocket_connect(_group_url()) as ws:
        ws.send_json({"action": "share", "share": "none"})
        assert ws.receive_json() == {"type": "error", "msg": "not in a room"}


def test_ws_group_evs_update_no_score(client: TestClient) -> None:
    """evs_update without an evs_score is rejected."""
    with client.websocket_connect(_group_url()) as ws:
        ws.send_json({"action": "create"})
        ws.receive_json()
        ws.send_json({"action": "evs_update"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert "evs_score" in resp["msg"]


def test_ws_group_evs_update_not_in_room(client: TestClient) -> None:
    """evs_update before joining a room is rejected."""
    with client.websocket_connect(_group_url()) as ws:
        ws.send_json({"action": "evs_update", "evs_score": 0.5})
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert "not in a room" in resp["msg"]


def test_ws_group_start_not_in_room(client: TestClient) -> None:
    """start before joining a room is rejected."""
    with client.websocket_connect(_group_url()) as ws:
        ws.send_json({"action": "start"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert "not in a room" in resp["msg"]


def test_ws_group_end_not_in_room(client: TestClient) -> None:
    """end before joining a room is rejected."""
    with client.websocket_connect(_group_url()) as ws:
        ws.send_json({"action": "end"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert "not in a room" in resp["msg"]


def test_ws_group_chat_not_in_room(client: TestClient) -> None:
    """chat before joining a room is rejected."""
    with client.websocket_connect(_group_url()) as ws:
        ws.send_json({"action": "chat", "text": "hello"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert "not in a room" in resp["msg"]


def test_ws_group_start_already_active(client: TestClient) -> None:
    """Starting an already-active room is rejected with 'cannot start'."""
    with client.websocket_connect(_group_url()) as ws:
        ws.send_json({"action": "create"})
        ws.receive_json()
        ws.send_json({"action": "start"})
        ws.receive_json()  # session_started
        ws.send_json({"action": "start"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert "cannot start" in resp["msg"]


def test_ws_group_rejects_missing_auth(client: TestClient) -> None:
    """An upgrade with neither cookie nor token is closed before any action."""
    with ExitStack() as opened, pytest.raises(WebSocketDisconnect) as refused:
        opened.enter_context(client.websocket_connect("/ws/group"))
    assert refused.value.code == 1008


async def test_broadcast_evicts_dead_clients(app: FastAPI) -> None:
    """A broken ASGI output leaves the other group member connected and receiving."""
    async with (
        json_socket(app, "live", "/ws/group") as live,
        json_socket(app, "dead", "/ws/group") as dead,
    ):
        await live.send({"action": "create", "protocol_id": "calm"})
        room = await live.receive()
        assert isinstance(room, dict) and room["type"] == "room_created"
        await join(dead, room["join_code"], room["room_id"])
        assert await live.receive() == {
            "type": "participant_joined",
            "user_id": "dead",
            "display_name": "",
        }
        dead.outbound.shutdown()
        for text in ("first", "second"):
            await live.send({"action": "chat", "text": text})
            assert await live.receive() == {"type": "chat", "user_id": "live", "text": text}


def test_default_session_factory_delegates_to_engine(tmp_path: Path) -> None:
    """Open an explicitly configured service without disturbing the test runner's engine."""
    run_device_python(__file__, pythonpath=os.pathsep.join(sys.path))
    assert (tmp_path / "dispatch.db").is_file()


async def _check_membership(app: FastAPI) -> None:
    """Read a socket-created membership and its first update from independent ORM sessions."""
    engine = get_engine()
    async with json_socket(app, "owner", "/ws/group") as host:
        await host.send({"action": "create"})
        result = await host.receive()
        assert isinstance(result, dict) and result["type"] == "room_created"
        room_id = result["room_id"]
        with get_session() as db:
            assert db.get_bind() is engine
            original = GroupRoomManager(db).get_room(room_id)
            assert original is not None and original.has_member("owner")
            assert not original.has_member("new-member")
        async with json_socket(app, "new-member", "/ws/group") as guest:
            await join(guest, result["join_code"], room_id)
            with get_session() as next_db:
                updated = GroupRoomManager(next_db).get_room(room_id)
                assert updated is not None and updated.has_member("new-member")


if __name__ == "__main__":
    application = create_app()
    release_engine = service_engine_cleanup()
    try:
        init_db(default_database_url())
        asyncio.run(_check_membership(application))
    finally:
        reset_db_executor()
        release_engine()
