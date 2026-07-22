# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ws Entrainment

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.entrainment.runner import _HAS_RUST
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")

_app = None
_token = None


def _ws_url(path: str) -> str:
    global _token
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    return f"{path}?token={_token}"


def _fresh_client() -> TestClient:
    global _app, _token
    if _app is None:
        _app = create_app()
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {_token}"
    return c


def test_ws_entrainment_start() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/entrainment")) as ws:
        ws.send_json({"action": "start", "protocol_id": "instant_calm"})
        resp = ws.receive_json()
        assert resp["type"] == "started"
        assert resp["protocol_id"] == "instant_calm"
        assert resp["snapshot"] is not None


def test_ws_entrainment_tick() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/entrainment")) as ws:
        ws.send_json({"action": "start", "protocol_id": "instant_calm"})
        ws.receive_json()

        ws.send_json({"action": "tick", "dt_s": 5.0})
        resp = ws.receive_json()
        assert resp["type"] == "phase_update"
        assert resp["state"] == "running"
        assert resp["progress"] > 0.0
        assert resp["snapshot"] is not None


def test_ws_entrainment_pause_resume() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/entrainment")) as ws:
        ws.send_json({"action": "start", "protocol_id": "instant_calm"})
        ws.receive_json()

        ws.send_json({"action": "pause"})
        resp = ws.receive_json()
        assert resp["type"] == "paused"

        ws.send_json({"action": "resume"})
        resp = ws.receive_json()
        assert resp["type"] == "resumed"


def test_ws_entrainment_stop() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/entrainment")) as ws:
        ws.send_json({"action": "start", "protocol_id": "instant_calm"})
        ws.receive_json()

        ws.send_json({"action": "stop"})
        resp = ws.receive_json()
        assert resp["type"] == "stopped"


def test_ws_entrainment_snapshot() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/entrainment")) as ws:
        ws.send_json({"action": "start", "protocol_id": "instant_calm"})
        ws.receive_json()

        ws.send_json({"action": "tick", "dt_s": 10.0})
        ws.receive_json()

        ws.send_json({"action": "snapshot"})
        resp = ws.receive_json()
        assert resp["type"] == "phase_update"
        assert "beat_hz" in resp["snapshot"]


def test_ws_entrainment_error_before_start() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/entrainment")) as ws:
        ws.send_json({"action": "tick", "dt_s": 1.0})
        resp = ws.receive_json()
        assert resp["type"] == "error"


def test_ws_entrainment_unknown_action() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/entrainment")) as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
