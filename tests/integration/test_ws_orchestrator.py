# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ws Orchestrator

from __future__ import annotations

import base64

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient

import fluctara.ws.orchestrator as ws_orch_mod
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.sessions.orchestrator import SessionOrchestrator

_token = None


def _ws_url(path: str) -> str:
    global _token
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    return f"{path}?token={_token}"


def _fresh_client() -> TestClient:
    global _token
    ws_orch_mod._orchestrator = SessionOrchestrator()
    c = TestClient(create_app())
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_token}"
    return c


def test_ws_status() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "status"
        assert resp["state"] == "idle"


def test_ws_status_accepts_ed25519_token_through_real_upgrade(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    private = Ed25519PrivateKey.generate()
    encoded = base64.urlsafe_b64encode(private.private_bytes_raw()).decode().rstrip("=")
    monkeypatch.setenv("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY", encoded)
    monkeypatch.setenv("FLUCTARA_TOKEN_SIGNING_KID", "ws-integration")
    token = create_token("ws-ed-user", "not-used-for-ed25519")

    with _fresh_client().websocket_connect(f"/ws/orchestrator?token={token}") as ws:
        ws.send_json({"action": "status"})
        response = ws.receive_json()

    assert response["type"] == "status"
    assert response["state"] == "idle"


def test_ws_start() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        ws.send_json({"action": "start", "goal": "relax"})
        resp = ws.receive_json()
        assert resp["type"] == "session_started"
        assert resp["state"] == "baseline"
        assert "session_id" in resp


def test_ws_abort() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        ws.send_json({"action": "start", "goal": "focus"})
        ws.receive_json()
        ws.send_json({"action": "abort"})
        resp = ws.receive_json()
        assert resp["type"] == "session_aborted"


def test_ws_telemetry() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        ws.send_json({"action": "telemetry"})
        resp = ws.receive_json()
        assert resp["type"] == "telemetry"
        assert resp["events"] == []


def test_ws_unknown_action() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"


def test_ws_tick() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        ws.send_json({"action": "start", "goal": "relax", "baseline_duration_s": 10.0})
        ws.receive_json()
        ws.send_json({"action": "tick", "data": {"eeg_channels": [[0.5, 0.6]]}})
        resp = ws.receive_json()
        assert resp["type"] == "tick_result"
        assert resp["state"] == "baseline"


def test_ws_start_invalid_goal() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        ws.send_json({"action": "start", "goal": "invalid"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
