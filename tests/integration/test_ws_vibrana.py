# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — VIBRANA WebSocket Tests
"""Contract coverage for real-time sacred-geometry synchronization."""

from __future__ import annotations

from contextlib import ExitStack

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET


def _ws_url() -> str:
    """Sign the real WebSocket upgrade for this test account."""
    token = create_token("vibrana-test", _AUTH_SECRET)
    return f"/ws/vibrana?token={token}"


def test_vibrana_stream_rejects_an_unauthenticated_upgrade(app: FastAPI) -> None:
    """Reject a connection with no credentials."""
    with ExitStack() as connections, pytest.raises(WebSocketDisconnect) as rejected:
        connections.enter_context(TestClient(app).websocket_connect("/ws/vibrana"))

    assert rejected.value.code == 1008


def test_vibrana_stream_supports_sync_configuration_state_and_errors(app: FastAPI) -> None:
    """Round-trip a configuration and a sync message on the same socket."""
    with TestClient(app).websocket_connect(_ws_url()) as ws:
        ws.send_json({"action": "sync", "audio_freq": 40.0, "coherence": 0.8})
        synced = ws.receive_json()
        assert synced["type"] == "sync"
        assert synced["visual_frequency"] <= 15.0

        ws.send_json({"action": "configure", "mode": "focus", "pattern": "flower_of_life"})
        configured = ws.receive_json()
        assert configured["type"] == "configured"
        assert configured["mode"] == "focus"
        assert configured["pattern"] == "flower_of_life"

        ws.send_json({"action": "state"})
        state = ws.receive_json()
        assert state["type"] == "state"
        assert state["coherence"] == 0.8

        ws.send_json({"action": "unknown"})
        error = ws.receive_json()
        assert error == {"type": "error", "msg": "unknown action: unknown"}


def test_vibrana_stream_calculates_each_public_geometry_pattern(app: FastAPI) -> None:
    """Request every catalogue pattern over an authenticated connection."""
    patterns = (
        "thirteen_fold",
        "flower_of_life",
        "metatron_cube",
        "torus",
        "merkaba",
        "sri_yantra",
    )
    with TestClient(app).websocket_connect(_ws_url()) as ws:
        for pattern in patterns:
            ws.send_json({"action": "geometry", "pattern": pattern})
            geometry = ws.receive_json()
            assert geometry["type"] == "geometry"
            assert geometry["pattern"] == pattern


def test_session_peak_spans_http_and_socket_without_carryover(app: FastAPI) -> None:
    """Keep the highest in-session sample, ignoring earlier and later readings."""
    token = create_token("vibrana-peak", _AUTH_SECRET)
    client = TestClient(app, headers={"Authorization": f"Bearer {token}"})
    root = "/api/v1/vibrana"
    client.post(f"{root}/sync", json={"coherence": 0.99}).raise_for_status()
    client.post(f"{root}/session/start").raise_for_status()
    with client.websocket_connect(f"/ws/vibrana?token={token}") as ws:
        ws.send_json({"action": "sync", "coherence": 0.9})
        assert ws.receive_json()["type"] == "sync"
    client.post(f"{root}/sync", json={"coherence": 0.3}).raise_for_status()
    assert client.get(f"{root}/state").json()["coherence"] == 0.3
    assert client.post(f"{root}/session/stop").json()["peak_coherence"] == 0.9
    assert client.post(f"{root}/session/stop").json()["peak_coherence"] == 0.0
    client.post(f"{root}/session/start").raise_for_status()
    assert client.post(f"{root}/session/stop").json()["peak_coherence"] == 0.0


def test_rejected_configuration_preserves_http_state(app: FastAPI) -> None:
    """An invalid pattern must never partially apply a valid mode."""
    token = create_token("vibrana-config", _AUTH_SECRET)
    client = TestClient(
        app, headers={"Authorization": f"Bearer {token}"}, raise_server_exceptions=False
    )
    root = "/api/v1/vibrana"
    initial = client.get(f"{root}/state").raise_for_status().json()
    response = client.post(f"{root}/configure", json={"mode": "focus", "pattern": "missing"})
    assert client.get(f"{root}/state").json() == initial
    assert response.status_code == 422
    assert client.get(f"{root}/geometry?pattern=missing").status_code == 422


def test_invalid_messages_preserve_state_and_socket(app: FastAPI) -> None:
    """Recover on the same authenticated socket after malformed frames or rejected parameters."""
    with TestClient(app).websocket_connect(_ws_url()) as ws:
        ws.send_json({"action": "state"})
        initial = ws.receive_json()
        for frame in (
            '{"action":"sync","coherence":1.1}',
            '{"action":"sync","audio_freq":0}',
            '{"action":"sync","coherence":1e309}',
            '{"action":"configure","mode":"cosmic","pattern":"invalid"}',
            '{"action":"geometry","pattern":"invalid"}',
            "[]",
            "{",
        ):
            ws.send_text(frame)
            assert ws.receive_json()["type"] == "error"
            ws.send_json({"action": "state"})
            assert ws.receive_json() == initial
        ws.send_bytes(b"binary")
        assert ws.receive_json()["type"] == "error"
        ws.send_json({"action": "sync", "audio_freq": 10.0, "coherence": 0.4})
        assert ws.receive_json()["visual_frequency"] == 2.5
