# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Compatibility WebSocket message integrity
"""Exercise recovery and retained state through authenticated compatibility sockets."""

import json
from collections.abc import Callable
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app
from fluctara.ws.kept_sessions import SESSION_BYTES, SESSIONS_PER_ACCOUNT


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


@pytest.mark.parametrize(
    ("path", "command", "field"),
    [
        ("biometrics", {"action": "update", "data": {"source": ""}}, "biometrics"),
        ("adaptation", {"action": "start", "preset_id": ""}, "session"),
        ("audio", {"action": "set_params", "params": {"name": ""}}, "session"),
        ("audio", {"action": "multi_carrier", "carriers": ""}, "session"),
        ("audio", {"action": "biofeedback_update", "biofeedback": ""}, "session"),
    ],
)
def test_a_session_keeps_no_more_than_its_size(
    sockets: TestClient,
    grant_biometrics: Callable[[str], None],
    path: str,
    command: dict[str, object],
    field: str,
) -> None:
    """A message at the limit fits, but not beside what the session holds; one byte more never."""
    uid = uuid4().hex[:16]
    grant_biometrics(uid)
    address = f"/ws/{path}/large?token={create_token(uid, get_auth_secret())}"
    text = json.dumps(command)
    room = SESSION_BYTES - len(text)
    with sockets.websocket_connect(address) as ws:
        before = ws.receive_json()[field]
        for filling in (room, room + 1):
            ws.send_text(text.replace('""', f'"{"x" * filling}"'))
            answer = ws.receive_json()
            assert answer["type"] == "error"
            assert str(SESSION_BYTES) in answer["msg"]
        ws.send_json({"action": "status"})
        assert ws.receive_json()[field] == before
        ws.send_text(text.replace('""', f'"{"x" * (room // 2)}"'))
        assert ws.receive_json()["type"] != "error"
    with sockets.websocket_connect(address) as ws:
        assert "x" * (room // 2) in json.dumps(ws.receive_json()[field])


def test_a_session_does_not_grow_by_small_messages(sockets: TestClient) -> None:
    """Every message names a new setting; the one that no longer fits changes nothing."""
    with sockets.websocket_connect(f"/ws/audio?token={_token()}") as ws:
        ws.receive_json()
        sizes = []
        for number in range(5):
            ws.send_json({"action": "set_params", "params": {f"note {number}": "x" * 20_000}})
            sizes.append(ws.receive_json()["type"])
        assert sizes == ["params_updated"] * 3 + ["error"] * 2
        ws.send_json({"action": "status"})
        params = ws.receive_json()["session"]["params"]
    assert [name for name in params if name.startswith("note")] == ["note 0", "note 1", "note 2"]


def test_the_session_used_longest_ago_makes_room(sockets: TestClient) -> None:
    """An account keeps a fixed number of names; other accounts are not touched."""
    token, other = _token(), _token()

    def volume(name: str, value: float | None = None, owner: str = token) -> float:
        with sockets.websocket_connect(f"/ws/audio/{name}?token={owner}") as ws:
            frame = ws.receive_json()
            if value is not None:
                ws.send_json({"action": "set_params", "params": {"volume": value}})
                frame = ws.receive_json()
            return float(frame["session"]["params"]["volume"])

    volume("first", 0.1, other)
    for number in range(SESSIONS_PER_ACCOUNT):
        volume(f"tab {number}", 0.2)
    assert volume("tab 0") == 0.2
    volume("one more", 0.3)
    with sockets.websocket_connect(f"/ws/connections?token={token}") as ws:
        assert ws.receive_json()["connections"]["audio"] == SESSIONS_PER_ACCOUNT
    assert volume("tab 0") == 0.2
    assert volume("tab 2") == 0.2
    assert volume("tab 1") == 0.5
    assert volume("first", owner=other) == 0.1


@pytest.mark.parametrize(
    ("path", "command", "field"),
    [
        ("biometrics", {"action": "update", "data": "77 bpm"}, "data"),
        ("adaptation", {"action": "sample", "biometrics": [77]}, "data"),
        ("audio", {"action": "set_params", "params": ["volume", 0.2]}, "params"),
    ],
)
def test_settings_that_are_no_object_are_refused(
    sockets: TestClient,
    grant_biometrics: Callable[[str], None],
    path: str,
    command: dict[str, object],
    field: str,
) -> None:
    """Nothing could be taken from them, so the socket does not report an update."""
    uid = uuid4().hex[:16]
    grant_biometrics(uid)
    with sockets.websocket_connect(
        f"/ws/{path}?token={create_token(uid, get_auth_secret())}"
    ) as ws:
        ws.receive_json()
        ws.send_json(command)
        assert ws.receive_json() == {"type": "error", "msg": f"{field} must be an object"}
