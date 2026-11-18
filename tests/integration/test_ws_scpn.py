# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real SCPN WebSocket runtime tests
"""Exercise SCPN through authenticated ASGI WebSockets and the compiled engine."""

from __future__ import annotations

from collections.abc import Iterator
from importlib.util import find_spec

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

pytestmark = pytest.mark.skipif(
    find_spec("fluctara_engine") is None,
    reason="compiled Rust engine required",
)


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(create_app()) as connected:
        yield connected


def _url() -> str:
    token = create_token("scpn-runtime-user", _AUTH_SECRET)
    return f"/ws/scpn?token={token}"


def _initialise(ws: WebSocketTestSession) -> None:
    ws.send_json(
        {
            "action": "init",
            "dt": 0.01,
            "field_pressure": 0.0,
            "noise_amplitude": 0.0,
            "initial_theta": [0.0] * 16,
        }
    )
    assert ws.receive_json() == {"type": "initialized"}


def test_scpn_websocket_rejects_an_unauthenticated_upgrade(client: TestClient) -> None:
    with (
        pytest.raises(WebSocketDisconnect) as rejected,
        client.websocket_connect("/ws/scpn") as ws,
    ):
        ws.receive_json()

    assert rejected.value.code == 1008


def test_scpn_websocket_initialises_a_reproducible_phase_state(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        _initialise(ws)
        ws.send_json({"action": "audio"})
        response = ws.receive_json()

    assert response["type"] == "audio_mapping"
    assert response["data"]["entrainment_intensity"] == pytest.approx(1.0)
    assert response["data"]["spatial_angle_deg"] == 0.0


def test_scpn_websocket_rejects_an_invalid_initial_phase_state(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "init", "initial_theta": [0.0] * 15})
        response = ws.receive_json()

    assert response == {
        "type": "error",
        "msg": "initial_theta must contain 16 finite phase values",
    }


_THETA = "initial_theta must contain 16 finite phase values"


@pytest.mark.parametrize(
    ("fields", "msg"),
    [
        ({"dt": "abc"}, "dt must be a number"),
        ({"dt": True}, "dt must be a number"),
        ({"dt": 10**400}, "dt must be finite and greater than zero"),
        ({"field_pressure": "x"}, "field_pressure must be a number"),
        ({"field_pressure": 10**400}, "field_pressure must be finite"),
        ({"noise_amplitude": []}, "noise_amplitude must be a number"),
        ({"initial_theta": 5}, _THETA),
        ({"initial_theta": ["a"] * 16}, _THETA),
        ({"initial_theta": [True] * 16}, _THETA),
        ({"initial_theta": [10**400] * 16}, _THETA),
        ({"initial_theta": [float("nan")] * 16}, _THETA),
    ],
)
def test_scpn_websocket_refuses_raw_json_of_the_wrong_kind(
    client: TestClient, fields: dict[str, object], msg: str
) -> None:
    """A string, boolean, list or oversized number gets the field's sentence, not Python's."""
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "init", **fields})
        response = ws.receive_json()
        # The socket stays usable after a refusal.
        _initialise(ws)

    assert response == {"type": "error", "msg": msg}


def test_scpn_websocket_refuses_a_non_number_sec_interval(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        _initialise(ws)
        ws.send_json({"action": "sec", "dt": "fast"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "dt must be a number"}


def test_scpn_websocket_rejects_step_before_initialisation(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "step"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "not initialized"}


def test_scpn_websocket_preserves_cumulative_state_across_steps(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        _initialise(ws)
        ws.send_json({"action": "step", "n_steps": 2})
        first = ws.receive_json()
        first_audio = ws.receive_json()
        ws.send_json({"action": "step", "n_steps": 3})
        second = ws.receive_json()
        second_audio = ws.receive_json()

    assert first["data"]["step_count"] == 2
    assert first["data"]["t"] == pytest.approx(0.02)
    assert first_audio["type"] == "audio_mapping"
    assert second["data"]["step_count"] == 5
    assert second["data"]["t"] == pytest.approx(0.05)
    assert second_audio["type"] == "audio_mapping"


def test_scpn_websocket_rejects_a_non_positive_step_count(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        _initialise(ws)
        ws.send_json({"action": "step", "n_steps": 0})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "n_steps must be a positive integer"}


def test_scpn_websocket_rejects_run_before_initialisation(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "run"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "not initialized"}


def test_scpn_websocket_streams_each_requested_run_chunk(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        _initialise(ws)
        ws.send_json({"action": "run", "n_steps": 25, "emit_every": 10})
        snapshots = [ws.receive_json(), ws.receive_json(), ws.receive_json()]
        completion = ws.receive_json()

    assert [snapshot["data"]["step_count"] for snapshot in snapshots] == [10, 20, 25]
    assert completion["type"] == "run_complete"
    assert completion["total_steps"] == 25
    assert completion["audio_mapping"]["beat_hz"] >= 0.5


def test_scpn_websocket_rejects_a_non_positive_run_length(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        _initialise(ws)
        ws.send_json({"action": "run", "n_steps": 0})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "n_steps must be a positive integer"}


def test_scpn_websocket_rejects_a_non_positive_emit_interval(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        _initialise(ws)
        ws.send_json({"action": "run", "n_steps": 5, "emit_every": 0})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "emit_every must be a positive integer"}


def test_scpn_websocket_rejects_sec_before_initialisation(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "sec"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "not initialized"}


def test_scpn_websocket_returns_the_compiled_sec_functional(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        _initialise(ws)
        ws.send_json({"action": "step"})
        ws.receive_json()
        ws.receive_json()
        ws.send_json({"action": "sec", "dt": 0.01})
        response = ws.receive_json()

    assert response["type"] == "sec_snapshot"
    assert response["data"]["v"] >= 0.0
    assert 0.0 <= response["data"]["coherence_score"] <= 1.0


def test_scpn_websocket_rejects_a_non_positive_sec_interval(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        _initialise(ws)
        ws.send_json({"action": "sec", "dt": 0.0})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "dt must be finite and greater than zero"}


def test_scpn_websocket_rejects_audio_before_initialisation(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "audio"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "not initialized"}


def test_scpn_websocket_reset_restarts_the_compiled_state(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        _initialise(ws)
        ws.send_json({"action": "step", "n_steps": 4})
        ws.receive_json()
        ws.receive_json()
        ws.send_json({"action": "reset"})
        assert ws.receive_json() == {"type": "reset"}
        ws.send_json({"action": "step"})
        response = ws.receive_json()
        ws.receive_json()

    assert response["data"]["step_count"] == 1
    assert response["data"]["t"] == pytest.approx(0.01)


def test_scpn_websocket_reset_succeeds_before_initialisation(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "reset"})
        response = ws.receive_json()

    assert response == {"type": "reset"}


def test_scpn_websocket_rejects_an_unknown_action(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "unsupported"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "unknown action: unsupported"}
