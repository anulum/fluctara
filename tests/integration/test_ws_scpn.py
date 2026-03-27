# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.scpn.bridge import HAS_RUST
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


def test_ws_scpn_init():
    with _fresh_client().websocket_connect("/ws/scpn") as ws:
        ws.send_json({"action": "init"})
        resp = ws.receive_json()
        assert resp["type"] == "initialized"


def test_ws_scpn_step():
    with _fresh_client().websocket_connect("/ws/scpn") as ws:
        ws.send_json({"action": "init"})
        ws.receive_json()

        ws.send_json({"action": "step", "n_steps": 5})
        snap = ws.receive_json()
        assert snap["type"] == "upde_snapshot"
        assert len(snap["data"]["theta"]) == 16
        assert snap["data"]["step_count"] == 5

        audio = ws.receive_json()
        assert audio["type"] == "audio_mapping"
        assert "beat_hz" in audio["data"]
        assert "entrainment_intensity" in audio["data"]


def test_ws_scpn_run():
    with _fresh_client().websocket_connect("/ws/scpn") as ws:
        ws.send_json({"action": "init"})
        ws.receive_json()

        ws.send_json({"action": "run", "n_steps": 30, "emit_every": 10})
        snapshots = []
        while True:
            resp = ws.receive_json()
            if resp["type"] == "upde_snapshot":
                snapshots.append(resp["data"])
            elif resp["type"] == "run_complete":
                assert resp["total_steps"] == 30
                assert "audio_mapping" in resp
                break
        assert len(snapshots) == 3


def test_ws_scpn_sec():
    with _fresh_client().websocket_connect("/ws/scpn") as ws:
        ws.send_json({"action": "init"})
        ws.receive_json()

        # Need at least one step for prev_theta
        ws.send_json({"action": "step", "n_steps": 1})
        ws.receive_json()
        ws.receive_json()

        ws.send_json({"action": "sec"})
        resp = ws.receive_json()
        assert resp["type"] == "sec_snapshot"
        assert "v" in resp["data"]
        assert "coherence_score" in resp["data"]


def test_ws_scpn_audio():
    with _fresh_client().websocket_connect("/ws/scpn") as ws:
        ws.send_json({"action": "init"})
        ws.receive_json()

        ws.send_json({"action": "audio"})
        resp = ws.receive_json()
        assert resp["type"] == "audio_mapping"
        assert "brainwave_band" in resp["data"]


def test_ws_scpn_reset():
    with _fresh_client().websocket_connect("/ws/scpn") as ws:
        ws.send_json({"action": "init"})
        ws.receive_json()

        ws.send_json({"action": "reset"})
        resp = ws.receive_json()
        assert resp["type"] == "reset"


def test_ws_scpn_error_before_init():
    with _fresh_client().websocket_connect("/ws/scpn") as ws:
        ws.send_json({"action": "step", "n_steps": 1})
        resp = ws.receive_json()
        assert resp["type"] == "error"


def test_ws_scpn_unknown_action():
    with _fresh_client().websocket_connect("/ws/scpn") as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
