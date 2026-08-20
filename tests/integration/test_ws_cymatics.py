# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ws Cymatics

from __future__ import annotations

from importlib.util import find_spec

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

HAS_NUMPY = find_spec("numpy") is not None

pytestmark = pytest.mark.skipif(not HAS_NUMPY, reason="numpy not installed")

_app = None
_client = None
_token = None


def _ws_url(path: str) -> str:
    global _token
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    return f"{path}?token={_token}"


def _fresh_client() -> TestClient:
    global _app, _client, _token
    if _app is None:
        _app = create_app()
    if _client is None:
        _client = TestClient(_app)
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    _client.headers["Authorization"] = f"Bearer {_token}"
    return _client


def test_ws_cymatics_configure() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "configure", "resolution": 64})
        resp = ws.receive_json()
        assert resp["type"] == "configured"
        assert resp["resolution"] == 64


def test_ws_cymatics_rejects_an_unauthenticated_upgrade() -> None:
    with (
        pytest.raises(WebSocketDisconnect) as rejected,
        _fresh_client().websocket_connect("/ws/cymatics"),
    ):
        pass

    assert rejected.value.code == 1008


def test_ws_cymatics_chladni() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "configure", "resolution": 32})
        ws.receive_json()

        ws.send_json({"action": "chladni", "m": 2, "n": 3, "frequency": 220.0})
        resp = ws.receive_json()
        assert resp["type"] == "chladni"
        assert resp["m"] == 2
        assert resp["n"] == 3
        assert "data" in resp


def test_ws_cymatics_chladni_default_engine() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "chladni"})
        resp = ws.receive_json()
        assert resp["type"] == "chladni"


def test_ws_cymatics_unknown_action() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"


# ---------------------------------------------------------------------------
# faraday / lissajous / oscilloscope / spectrum visualisation modes
# Relocated from the dissolved test_ws_coverage.py bucket — the only cover of
# these four cymatics_stream action branches (ws/cymatics.py:47-94).
# ---------------------------------------------------------------------------


def test_ws_cymatics_faraday() -> None:
    """Engine auto-created when not pre-configured."""
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "faraday"})
        resp = ws.receive_json()
        assert resp["type"] == "faraday"
        assert "data" in resp


def test_ws_cymatics_faraday_with_params() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "configure", "resolution": 32})
        ws.receive_json()
        ws.send_json(
            {
                "action": "faraday",
                "frequency": 60.0,
                "amplitude": 0.5,
                "viscosity": 0.2,
            }
        )
        resp = ws.receive_json()
        assert resp["type"] == "faraday"


def test_ws_cymatics_lissajous() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "lissajous"})
        resp = ws.receive_json()
        assert resp["type"] == "lissajous"


def test_ws_cymatics_lissajous_with_params() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "configure", "resolution": 32})
        ws.receive_json()
        ws.send_json(
            {
                "action": "lissajous",
                "freq_x": 5.0,
                "freq_y": 7.0,
                "phase": 1.57,
            }
        )
        resp = ws.receive_json()
        assert resp["type"] == "lissajous"


def test_ws_cymatics_oscilloscope() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "oscilloscope"})
        resp = ws.receive_json()
        assert resp["type"] == "oscilloscope"


def test_ws_cymatics_oscilloscope_with_params() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "configure", "resolution": 32})
        ws.receive_json()
        ws.send_json(
            {
                "action": "oscilloscope",
                "frequencies": [20.0, 40.0],
                "duration_ms": 50.0,
                "sample_rate": 8000,
            }
        )
        resp = ws.receive_json()
        assert resp["type"] == "oscilloscope"


def test_ws_cymatics_spectrum() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "spectrum"})
        resp = ws.receive_json()
        assert resp["type"] == "spectrum"


def test_ws_cymatics_spectrum_with_frequencies() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "configure", "resolution": 32})
        ws.receive_json()
        ws.send_json(
            {
                "action": "spectrum",
                "frequencies": [10.0, 20.0, 30.0],
                "sample_rate": 8000,
            }
        )
        resp = ws.receive_json()
        assert resp["type"] == "spectrum"
