# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ws Ssgf

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.scpn.ssgf import _HAS_RUST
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


def test_ws_ssgf_init() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/ssgf")) as ws:
        ws.send_json({"action": "init"})
        resp = ws.receive_json()
        assert resp["type"] == "initialized"
        assert "r_global" in resp


def test_ws_ssgf_step() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/ssgf")) as ws:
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


def test_ws_ssgf_audio() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/ssgf")) as ws:
        ws.send_json({"action": "init"})
        ws.receive_json()

        ws.send_json({"action": "audio"})
        resp = ws.receive_json()
        assert resp["type"] == "audio_mapping"


def test_ws_ssgf_reset() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/ssgf")) as ws:
        ws.send_json({"action": "init"})
        ws.receive_json()

        ws.send_json({"action": "reset"})
        resp = ws.receive_json()
        assert resp["type"] == "reset"


def test_ws_ssgf_error_before_init() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/ssgf")) as ws:
        ws.send_json({"action": "step", "n_outer": 1})
        resp = ws.receive_json()
        assert resp["type"] == "error"


def test_ws_ssgf_unknown_action() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/ssgf")) as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
