# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ws Scpn

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.scpn.bridge import _HAS_RUST
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.skipif(not _HAS_RUST, reason="Rust engine not built")

_app = None
_token = None


def _fresh_client() -> TestClient:
    global _app, _token
    if _app is None:
        _app = create_app()
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {_token}"
    return c


def _ws_url(path: str) -> str:
    """Append auth token as query parameter for WS connections."""
    global _token
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    return f"{path}?token={_token}"


def test_ws_scpn_init() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/scpn")) as ws:
        ws.send_json({"action": "init"})
        resp = ws.receive_json()
        assert resp["type"] == "initialized"


def test_ws_scpn_step() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/scpn")) as ws:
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


def test_ws_scpn_run() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/scpn")) as ws:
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


def test_ws_scpn_sec() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/scpn")) as ws:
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


def test_ws_scpn_audio() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/scpn")) as ws:
        ws.send_json({"action": "init"})
        ws.receive_json()

        ws.send_json({"action": "audio"})
        resp = ws.receive_json()
        assert resp["type"] == "audio_mapping"
        assert "brainwave_band" in resp["data"]


def test_ws_scpn_reset() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/scpn")) as ws:
        ws.send_json({"action": "init"})
        ws.receive_json()

        ws.send_json({"action": "reset"})
        resp = ws.receive_json()
        assert resp["type"] == "reset"


def test_ws_scpn_error_before_init() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/scpn")) as ws:
        ws.send_json({"action": "step", "n_steps": 1})
        resp = ws.receive_json()
        assert resp["type"] == "error"


def test_ws_scpn_unknown_action() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/scpn")) as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
