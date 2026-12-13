# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Compatibility WebSocket message integrity
"""Exercise recovery and retained state through authenticated compatibility sockets."""

from collections.abc import Callable
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app


@pytest.fixture(scope="module")
def sockets() -> TestClient:
    """Connect to the application's registered socket handlers."""
    return TestClient(create_app())


def _token() -> str:
    """Sign a fresh account to isolate retained state."""
    return create_token(uuid4().hex[:16], get_auth_secret())


@pytest.mark.parametrize(
    "path",
    ["biometrics", "adaptation", "audio", "connections", "simulate-biometrics/a", "audio/sessions"],
)
def test_invalid_envelopes(sockets: TestClient, path: str) -> None:
    """Malformed actions, binary frames and invalid numbers leave the socket usable."""
    with sockets.websocket_connect(f"/ws/{path}?token={_token()}") as ws:
        ws.receive_json()
        ws.send_bytes(b"binary")
        assert ws.receive_json()["type"] == "error"
        for text in (
            '{"action":["ping"]}',
            '{"type":{"command":"ping"}}',
            '{"action":false,"type":"ping"}',
            '{"action":"ping","nested":[{"value":1e999}]}',
            '{"action":"ping","value":NaN}',
            r'{"action":"ping","value":"\ud800"}',
        ):
            ws.send_text(text)
            assert ws.receive_json()["type"] == "error"
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["type"] == "pong"


@pytest.mark.parametrize(
    ("path", "action", "field"),
    [
        ("biometrics", "update", "data"),
        ("adaptation", "sample", "biometrics"),
        ("simulate-biometrics", "biometric_update", "data"),
    ],
)
def test_rejected_readings_are_atomic(
    sockets: TestClient, grant_biometrics: Callable[[str], None], path: str, action: str, field: str
) -> None:
    """Invalid samples cannot overwrite accepted fields or break adaptation on reconnect."""
    uid = uuid4().hex[:16]
    grant_biometrics(uid)
    token = create_token(uid, get_auth_secret())
    values = {"stress_index": 0, "coherence": 1, "heart_rate": 77, "source": "strap"}
    with sockets.websocket_connect(f"/ws/{path}/desk?token={token}") as ws:
        ws.receive_json()
        ws.send_json({"action": action, field: values})
        before = ws.receive_json()["biometrics"]
        assert {name: before[name] for name in values} == values
        for key, bad in [
            ("coherence", "high"),
            ("coherence", False),
            ("coherence", 1.01),
            ("stress_index", -0.01),
            ("stress_index", None),
            ("stress_index", 10**350),
        ]:
            ws.send_json({"action": action, field: {"heart_rate": 100, key: bad}})
            assert ws.receive_json()["type"] == "error"
        ws.send_json({"action": "get_state"})
        assert ws.receive_json()["biometrics"] == before
    with sockets.websocket_connect(f"/ws/adaptation/desk?token={token}") as ws:
        frame = ws.receive_json()
        assert frame["biometrics"] == before
        assert frame["session"]["adaptation"]["recommended_beat_hz"] == 12.0
        ws.send_json({"action": "sample", "data": {"coherence": 0, "stress_index": 1}})
        assert ws.receive_json()["session"]["adaptation"]["recommended_beat_hz"] == 7.0


def test_audio_rejects_invalid_settings(sockets: TestClient) -> None:
    """Unserializable settings and fractional chakra IDs leave playback intact."""
    path = f"/ws/audio/headphones?token={_token()}"
    with sockets.websocket_connect(path) as ws:
        before = ws.receive_json()["session"]
        for text in (
            '{"action":"set_params","params":{"volume":0.2,"beat":Infinity}}',
            '{"action":"multi_carrier","carriers":[{"beat":1e999}]}',
            '{"action":"play_chakra","chakra_id":true}',
            '{"action":"play_chakra","chakra_id":3.5}',
        ):
            ws.send_text(text)
            assert ws.receive_json()["type"] == "error"
        ws.send_json({"action": "status"})
        assert ws.receive_json()["session"] == before
    with sockets.websocket_connect(path) as ws:
        assert ws.receive_json()["session"] == before
