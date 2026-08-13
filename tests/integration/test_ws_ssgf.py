# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real SSGF WebSocket runtime tests
"""Exercise SSGF through authenticated ASGI WebSockets and the compiled engine."""

from __future__ import annotations

from collections.abc import Iterator
from importlib.util import find_spec

import pytest
from fastapi.testclient import TestClient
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
    token = create_token("ssgf-runtime-user", _AUTH_SECRET)
    return f"/ws/ssgf?token={token}"


def test_ssgf_websocket_rejects_an_unauthenticated_upgrade(client: TestClient) -> None:
    with (
        pytest.raises(WebSocketDisconnect) as rejected,
        client.websocket_connect("/ws/ssgf") as ws,
    ):
        ws.receive_json()

    assert rejected.value.code == 1008


def test_ssgf_websocket_initializes_the_requested_geometry(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json(
            {
                "action": "init",
                "n": 16,
                "lr_z": 0.02,
                "n_micro": 4,
                "noise_amp": 0.0,
                "pgbo_enabled": False,
                "seed": 7,
            }
        )
        response = ws.receive_json()

    assert response["type"] == "initialized"
    assert response["step_count"] == 0
    assert 0.0 <= response["r_global"] <= 1.0


def test_ssgf_websocket_rejects_a_noncanonical_geometry_dimension(
    client: TestClient,
) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "init", "n": 8})
        response = ws.receive_json()

    assert response == {
        "type": "error",
        "msg": "SSGFBridge requires n=16; received n=8",
    }


def test_ssgf_websocket_rejects_step_before_initialization(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "step"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "not initialized"}


def test_ssgf_websocket_streams_each_real_geometry_step(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "init", "seed": 42, "noise_amp": 0.0})
        assert ws.receive_json()["type"] == "initialized"
        ws.send_json({"action": "step", "n_outer": 2})
        logs: list[dict[str, object]] = []
        while True:
            response = ws.receive_json()
            if response["type"] == "step_complete":
                completion = response
                break
            assert response["type"] == "ssgf_step_log"
            logs.append(response["data"])

    assert len(logs) == 2
    assert completion["steps"] == len(logs)
    assert logs[0]["step"] == 0
    assert logs[1]["step"] == 1
    assert all("fiedler_value" in log and "spectral_gap" in log for log in logs)
    assert completion["audio_mapping"]["beat_hz"] > 0.0


def test_ssgf_websocket_rejects_audio_before_initialization(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "audio"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "not initialized"}


def test_ssgf_websocket_returns_real_audio_mapping(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "init", "seed": 42})
        assert ws.receive_json()["type"] == "initialized"
        ws.send_json({"action": "audio"})
        response = ws.receive_json()

    assert response["type"] == "audio_mapping"
    assert response["data"]["beat_hz"] > 0.0
    assert 0.0 <= response["data"]["entrainment_intensity"] <= 1.0


def test_ssgf_websocket_reset_discards_initialized_geometry(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "init"})
        assert ws.receive_json()["type"] == "initialized"
        ws.send_json({"action": "reset"})
        assert ws.receive_json() == {"type": "reset"}
        ws.send_json({"action": "audio"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "not initialized"}


def test_ssgf_websocket_reset_succeeds_before_initialization(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "reset"})
        response = ws.receive_json()

    assert response == {"type": "reset"}


def test_ssgf_websocket_rejects_an_unknown_action(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "unsupported"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "unknown action: unsupported"}
