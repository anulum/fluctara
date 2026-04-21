# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test WebSocket Compatibility Routes

from __future__ import annotations

from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_TOKEN = None


def _token() -> str:
    global _TOKEN
    if _TOKEN is None:
        _TOKEN = create_token("compat", _AUTH_SECRET)
    return _TOKEN


def _ws_url(path: str) -> str:
    return f"{path}?token={_token()}"


def _client() -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {_token()}"
    return client


def test_ws_biometrics_alias_status() -> None:
    client = _client()
    with client.websocket_connect(_ws_url("/ws/biometrics")) as ws:
        ws.receive_json()
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "status"
        assert "biometrics" in resp


def test_ws_biometrics_param_alias_update() -> None:
    client = _client()
    with client.websocket_connect(_ws_url("/ws/biometrics/test-client")) as ws:
        ws.receive_json()
        ws.send_json({"action": "biometric_update", "data": {"heart_rate": 88}})
        resp = ws.receive_json()
        assert resp["type"] == "biometrics_update"
        assert resp["biometrics"]["heart_rate"] == 88


def test_ws_adaptation_alias_start_and_status() -> None:
    client = _client()
    with client.websocket_connect(_ws_url("/ws/adaptation")) as ws:
        ws.receive_json()
        ws.send_json({"action": "start", "preset_id": "legacy"})
        resp = ws.receive_json()
        assert resp["type"] == "session_started"
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "status"
        assert "session" in resp


def test_ws_audio_alias_status_and_params() -> None:
    client = _client()
    with client.websocket_connect(_ws_url("/ws/audio/tester")) as ws:
        ws.receive_json()
        ws.send_json({"action": "set_params", "params": {"carrier": 432, "beat": 8}})
        resp = ws.receive_json()
        assert resp["type"] == "params_updated"
        ws.send_json({"action": "get_state"})
        resp = ws.receive_json()
        assert resp["type"] == "state"
        assert resp["session"]["params"]["carrier"] == 432


def test_ws_connections_alias_status() -> None:
    client = _client()
    with client.websocket_connect(_ws_url("/ws/connections")) as ws:
        resp = ws.receive_json()
        assert resp["type"] == "status"
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "status"


def test_ws_simulate_biometrics_alias() -> None:
    client = _client()
    with client.websocket_connect(_ws_url("/ws/simulate-biometrics/sim1")) as ws:
        ws.receive_json()
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "status"
        assert "biometrics" in resp
