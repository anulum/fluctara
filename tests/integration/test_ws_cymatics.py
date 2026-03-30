# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ws Cymatics

from __future__ import annotations

import pytest

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

try:
    import numpy  # noqa: F401

    HAS_NUMPY = True
except ImportError:
    HAS_NUMPY = False

pytestmark = pytest.mark.skipif(not HAS_NUMPY, reason="numpy not installed")

_app = None
_token = None


def _ws_url(path: str) -> str:
    global _token
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    return f"{path}?token={_token}"


def _fresh_client():
    global _app, _token
    if _app is None:
        _app = create_app()
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    from fastapi.testclient import TestClient

    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {_token}"
    return c


def test_ws_cymatics_configure():
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "configure", "resolution": 64})
        resp = ws.receive_json()
        assert resp["type"] == "configured"
        assert resp["resolution"] == 64


def test_ws_cymatics_chladni():
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "configure", "resolution": 32})
        ws.receive_json()

        ws.send_json({"action": "chladni", "m": 2, "n": 3, "frequency": 220.0})
        resp = ws.receive_json()
        assert resp["type"] == "chladni"
        assert resp["m"] == 2
        assert resp["n"] == 3
        assert "data" in resp


def test_ws_cymatics_chladni_default_engine():
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "chladni"})
        resp = ws.receive_json()
        assert resp["type"] == "chladni"


def test_ws_cymatics_unknown_action():
    with _fresh_client().websocket_connect(_ws_url("/ws/cymatics")) as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
