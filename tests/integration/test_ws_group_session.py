# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ws Group Session

from __future__ import annotations

from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_app = None
_token = None


def _ws_url(path: str) -> str:
    global _token
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    return f"{path}?token={_token}"


def _fresh_client():
    global _app, _token
    if _app is None:
        _app = create_app()
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {_token}"
    return c


def test_ws_group_create_room():
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        # Identity comes from the token subject; no client user_id is needed.
        ws.send_json({"action": "create", "protocol_id": "alpha"})
        resp = ws.receive_json()
        assert resp["type"] == "room_created"
        assert "room_id" in resp
        assert resp["protocol_id"] == "alpha"


def test_ws_group_create_binds_host_to_token_subject():
    """The room host is the authenticated subject, not any client-supplied id."""
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "create", "display_name": "Host"})
        assert ws.receive_json()["type"] == "room_created"
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert [p["user_id"] for p in resp["participants"]] == ["test"]


def test_ws_group_create_rejects_spoofed_user_id():
    """A create naming a different user than the token subject is forbidden."""
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "create", "user_id": "victim", "protocol_id": "alpha"})
        resp = ws.receive_json()
        assert resp == {"type": "error", "msg": "forbidden user_id"}


def test_ws_group_join_rejects_spoofed_user_id():
    """A join naming a different user than the token subject is forbidden."""
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json(
            {"action": "join", "user_id": "victim", "room_id": "fake", "display_name": "Alice"},
        )
        resp = ws.receive_json()
        assert resp == {"type": "error", "msg": "forbidden user_id"}


def test_ws_group_join_requires_room_id():
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "join", "display_name": "Alice"})
        resp = ws.receive_json()
        assert resp == {"type": "error", "msg": "room_id required"}


def test_ws_group_join_nonexistent_room():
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


def test_ws_group_guest_joins_room_under_own_identity():
    """A second user joins a host's room; the participant id is the joiner's token."""
    _fresh_client()  # ensure the shared app exists
    host_client, host_token = _client_for("host")
    guest_client, guest_token = _client_for("guest")
    with host_client.websocket_connect(f"/ws/group?token={host_token}") as host:
        host.send_json({"action": "create"})
        room_id = host.receive_json()["room_id"]
        with guest_client.websocket_connect(f"/ws/group?token={guest_token}") as guest:
            guest.send_json({"action": "join", "room_id": room_id, "display_name": "Guest"})
            assert guest.receive_json() == {"type": "joined", "room_id": room_id}
            # The host is told the joiner is "guest" — the joiner's own token subject.
            assert host.receive_json() == {
                "type": "participant_joined",
                "user_id": "guest",
                "display_name": "Guest",
            }


def test_ws_group_status_before_join():
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "error"


def test_ws_group_evs_update():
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
        assert resp["group_avg"] is not None


def test_ws_group_chat():
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "create"})
        ws.receive_json()

        ws.send_json({"action": "chat", "text": "Hello group!"})
        resp = ws.receive_json()
        assert resp["type"] == "chat"
        assert resp["text"] == "Hello group!"


def test_ws_group_end_session():
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "create"})
        ws.receive_json()

        ws.send_json({"action": "start"})
        ws.receive_json()

        ws.send_json({"action": "end"})
        resp = ws.receive_json()
        assert resp["type"] == "session_ended"


def test_ws_group_room_status():
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "create"})
        ws.receive_json()

        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "room_status"
        assert "participants" in resp
        assert "status" in resp


def test_ws_group_unknown_action():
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
