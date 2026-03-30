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
        ws.send_json({"action": "create", "user_id": "host1", "protocol_id": "alpha"})
        resp = ws.receive_json()
        assert resp["type"] == "room_created"
        assert "room_id" in resp
        assert resp["protocol_id"] == "alpha"


def test_ws_group_create_requires_user_id():
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "create"})
        resp = ws.receive_json()
        assert resp["type"] == "error"


def test_ws_group_join_nonexistent_room():
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json(
            {"action": "join", "user_id": "u1", "room_id": "fake", "display_name": "Alice"},
        )
        resp = ws.receive_json()
        assert resp["type"] == "error"


def test_ws_group_status_before_join():
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "error"


def test_ws_group_evs_update():
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        # Create and start
        ws.send_json({"action": "create", "user_id": "host2"})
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
        ws.send_json({"action": "create", "user_id": "host3"})
        ws.receive_json()

        ws.send_json({"action": "chat", "text": "Hello group!"})
        resp = ws.receive_json()
        assert resp["type"] == "chat"
        assert resp["text"] == "Hello group!"


def test_ws_group_end_session():
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "create", "user_id": "host4"})
        ws.receive_json()

        ws.send_json({"action": "start"})
        ws.receive_json()

        ws.send_json({"action": "end"})
        resp = ws.receive_json()
        assert resp["type"] == "session_ended"


def test_ws_group_room_status():
    with _fresh_client().websocket_connect(_ws_url("/ws/group")) as ws:
        ws.send_json({"action": "create", "user_id": "host5"})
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
