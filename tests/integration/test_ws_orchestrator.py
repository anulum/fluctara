# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fastapi.testclient import TestClient

import fluctara.ws.orchestrator as ws_orch_mod
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.sessions.orchestrator import SessionOrchestrator


def _fresh_client():
    ws_orch_mod._orchestrator = SessionOrchestrator()
    c = TestClient(create_app())
    _tok = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_tok}"
    return c


def test_ws_status():
    client = _fresh_client()
    with client.websocket_connect("/ws/orchestrator") as ws:
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "status"
        assert resp["state"] == "idle"


def test_ws_start():
    client = _fresh_client()
    with client.websocket_connect("/ws/orchestrator") as ws:
        ws.send_json({"action": "start", "goal": "relax"})
        resp = ws.receive_json()
        assert resp["type"] == "session_started"
        assert resp["state"] == "baseline"
        assert "session_id" in resp


def test_ws_abort():
    client = _fresh_client()
    with client.websocket_connect("/ws/orchestrator") as ws:
        ws.send_json({"action": "start", "goal": "focus"})
        ws.receive_json()
        ws.send_json({"action": "abort"})
        resp = ws.receive_json()
        assert resp["type"] == "session_aborted"


def test_ws_telemetry():
    client = _fresh_client()
    with client.websocket_connect("/ws/orchestrator") as ws:
        ws.send_json({"action": "telemetry"})
        resp = ws.receive_json()
        assert resp["type"] == "telemetry"
        assert resp["events"] == []


def test_ws_unknown_action():
    client = _fresh_client()
    with client.websocket_connect("/ws/orchestrator") as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"


def test_ws_tick():
    client = _fresh_client()
    with client.websocket_connect("/ws/orchestrator") as ws:
        ws.send_json({"action": "start", "goal": "relax", "baseline_duration_s": 10.0})
        ws.receive_json()
        ws.send_json({"action": "tick", "data": {"eeg_channels": [[0.5, 0.6]]}})
        resp = ws.receive_json()
        assert resp["type"] == "tick_result"
        assert resp["state"] == "baseline"


def test_ws_start_invalid_goal():
    client = _fresh_client()
    with client.websocket_connect("/ws/orchestrator") as ws:
        ws.send_json({"action": "start", "goal": "invalid"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
