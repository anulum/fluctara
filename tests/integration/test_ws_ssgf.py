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
from fluctara.scpn.ssgf import HAS_RUST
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


def test_ws_ssgf_init():
    with _fresh_client().websocket_connect("/ws/ssgf") as ws:
        ws.send_json({"action": "init"})
        resp = ws.receive_json()
        assert resp["type"] == "initialized"
        assert "r_global" in resp


def test_ws_ssgf_step():
    with _fresh_client().websocket_connect("/ws/ssgf") as ws:
        ws.send_json({"action": "init", "seed": 42})
        ws.receive_json()

        ws.send_json({"action": "step", "n_outer": 3})
        logs = []
        while True:
            resp = ws.receive_json()
            if resp["type"] == "ssgf_step_log":
                logs.append(resp["data"])
            elif resp["type"] == "step_complete":
                assert resp["steps"] == 3
                assert "audio_mapping" in resp
                break
        assert len(logs) == 3
        assert "r_global" in logs[0]
        assert "fiedler_value" in logs[0]


def test_ws_ssgf_audio():
    with _fresh_client().websocket_connect("/ws/ssgf") as ws:
        ws.send_json({"action": "init"})
        ws.receive_json()

        ws.send_json({"action": "audio"})
        resp = ws.receive_json()
        assert resp["type"] == "audio_mapping"


def test_ws_ssgf_reset():
    with _fresh_client().websocket_connect("/ws/ssgf") as ws:
        ws.send_json({"action": "init"})
        ws.receive_json()

        ws.send_json({"action": "reset"})
        resp = ws.receive_json()
        assert resp["type"] == "reset"


def test_ws_ssgf_error_before_init():
    with _fresh_client().websocket_connect("/ws/ssgf") as ws:
        ws.send_json({"action": "step", "n_outer": 1})
        resp = ws.receive_json()
        assert resp["type"] == "error"


def test_ws_ssgf_unknown_action():
    with _fresh_client().websocket_connect("/ws/ssgf") as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
