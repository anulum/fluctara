# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fastapi.testclient import TestClient

import fluctara.ws.closedloop as ws_closedloop_mod
from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _fresh_client():
    ws_closedloop_mod._coordinator = ClosedLoopCoordinator()
    c = TestClient(create_app())
    _tok = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_tok}"
    return c


def test_ws_status():
    client = _fresh_client()
    with client.websocket_connect("/ws/closedloop") as ws:
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "status"
        assert "running" in resp


def test_ws_stop():
    client = _fresh_client()
    with client.websocket_connect("/ws/closedloop") as ws:
        ws.send_json({"action": "stop"})
        resp = ws.receive_json()
        assert resp["type"] == "stopped"


def test_ws_history():
    client = _fresh_client()
    with client.websocket_connect("/ws/closedloop") as ws:
        ws.send_json({"action": "history"})
        resp = ws.receive_json()
        assert resp["type"] == "history"
        assert resp["events"] == []


def test_ws_unknown_action():
    client = _fresh_client()
    with client.websocket_connect("/ws/closedloop") as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
