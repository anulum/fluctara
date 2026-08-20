# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — VIBRANA WebSocket Tests
"""Contract coverage for real-time sacred-geometry synchronization."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


def _ws_url() -> str:
    token = create_token("vibrana-test", _AUTH_SECRET)
    return f"/ws/vibrana?token={token}"


def test_vibrana_stream_rejects_an_unauthenticated_upgrade() -> None:
    with (
        pytest.raises(WebSocketDisconnect) as rejected,
        TestClient(create_app()).websocket_connect("/ws/vibrana"),
    ):
        pass

    assert rejected.value.code == 1008


def test_vibrana_stream_supports_sync_configuration_state_and_errors() -> None:
    with TestClient(create_app()).websocket_connect(_ws_url()) as ws:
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


def test_vibrana_stream_calculates_each_public_geometry_pattern() -> None:
    patterns = (
        "thirteen_fold",
        "flower_of_life",
        "metatron_cube",
        "torus",
        "merkaba",
        "sri_yantra",
    )
    with TestClient(create_app()).websocket_connect(_ws_url()) as ws:
        for pattern in patterns:
            ws.send_json({"action": "geometry", "pattern": pattern})
            geometry = ws.receive_json()
            assert geometry["type"] == "geometry"
            assert geometry["pattern"] == pattern
