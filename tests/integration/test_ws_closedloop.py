# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ws Closedloop

from __future__ import annotations

from fastapi.testclient import TestClient

import fluctara.ws.closedloop as ws_closedloop_mod
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_token = None


def _ws_url(path: str) -> str:
    global _token
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    return f"{path}?token={_token}"


def _fresh_client():
    global _token
    ws_closedloop_mod._coordinator = ClosedLoopCoordinator()
    c = TestClient(create_app())
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_token}"
    return c


def test_ws_status():
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "status"
        assert "running" in resp


def test_ws_stop():
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "stop"})
        resp = ws.receive_json()
        assert resp["type"] == "stopped"


def test_ws_history():
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "history"})
        resp = ws.receive_json()
        assert resp["type"] == "history"
        assert resp["events"] == []


def test_ws_unknown_action():
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
