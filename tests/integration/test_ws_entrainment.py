# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.entrainment.engine import HAS_RUST
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.skipif(not HAS_RUST, reason="Rust engine not built")

_app = None


def _fresh_client():
    global _app
    if _app is None:
        _app = create_app()
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token('test', _AUTH_SECRET)}"
    return c


def test_ws_entrainment_start():
    with _fresh_client().websocket_connect("/ws/entrainment") as ws:
        ws.send_json({"action": "start", "protocol_id": "instant_calm"})
        resp = ws.receive_json()
        assert resp["type"] == "started"
        assert resp["protocol_id"] == "instant_calm"
        assert resp["snapshot"] is not None


def test_ws_entrainment_tick():
    with _fresh_client().websocket_connect("/ws/entrainment") as ws:
        ws.send_json({"action": "start", "protocol_id": "instant_calm"})
        ws.receive_json()

        ws.send_json({"action": "tick", "dt_s": 5.0})
        resp = ws.receive_json()
        assert resp["type"] == "phase_update"
        assert resp["state"] == "running"
        assert resp["progress"] > 0.0
        assert resp["snapshot"] is not None


def test_ws_entrainment_pause_resume():
    with _fresh_client().websocket_connect("/ws/entrainment") as ws:
        ws.send_json({"action": "start", "protocol_id": "instant_calm"})
        ws.receive_json()

        ws.send_json({"action": "pause"})
        resp = ws.receive_json()
        assert resp["type"] == "paused"

        ws.send_json({"action": "resume"})
        resp = ws.receive_json()
        assert resp["type"] == "resumed"


def test_ws_entrainment_stop():
    with _fresh_client().websocket_connect("/ws/entrainment") as ws:
        ws.send_json({"action": "start", "protocol_id": "instant_calm"})
        ws.receive_json()

        ws.send_json({"action": "stop"})
        resp = ws.receive_json()
        assert resp["type"] == "stopped"


def test_ws_entrainment_snapshot():
    with _fresh_client().websocket_connect("/ws/entrainment") as ws:
        ws.send_json({"action": "start", "protocol_id": "instant_calm"})
        ws.receive_json()

        ws.send_json({"action": "tick", "dt_s": 10.0})
        ws.receive_json()

        ws.send_json({"action": "snapshot"})
        resp = ws.receive_json()
        assert resp["type"] == "phase_update"
        assert "beat_hz" in resp["snapshot"]


def test_ws_entrainment_error_before_start():
    with _fresh_client().websocket_connect("/ws/entrainment") as ws:
        ws.send_json({"action": "tick", "dt_s": 1.0})
        resp = ws.receive_json()
        assert resp["type"] == "error"


def test_ws_entrainment_unknown_action():
    with _fresh_client().websocket_connect("/ws/entrainment") as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
