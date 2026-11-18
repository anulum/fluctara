# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real entrainment WebSocket runtime tests
"""Exercise entrainment through authentication, ASGI, and the compiled runner."""

from __future__ import annotations

import logging
import math
from collections.abc import Iterator
from importlib.util import find_spec
from typing import cast

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from fluctara.entrainment.runner import list_protocols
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
    token = create_token("entrainment-runtime-user", _AUTH_SECRET)
    return f"/ws/entrainment?token={token}"


def _start(ws: WebSocketTestSession) -> dict[str, object]:
    ws.send_json({"action": "start", "protocol_id": "instant_calm"})
    return cast("dict[str, object]", ws.receive_json())


def test_entrainment_websocket_rejects_an_unauthenticated_upgrade(client: TestClient) -> None:
    with (
        pytest.raises(WebSocketDisconnect) as rejected,
        client.websocket_connect("/ws/entrainment") as ws,
    ):
        ws.receive_json()

    assert rejected.value.code == 1008


def test_entrainment_websocket_starts_the_requested_compiled_protocol(
    client: TestClient,
) -> None:
    with client.websocket_connect(_url()) as ws:
        response = _start(ws)

    assert response["type"] == "started"
    assert response["protocol_id"] == "instant_calm"
    assert response["name"] == "Instant Calm"
    assert response["duration_s"] == 600.0
    assert response["snapshot"] is not None


def test_entrainment_websocket_starts_the_default_compiled_protocol(
    client: TestClient,
) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "start"})
        response = ws.receive_json()

    assert response["type"] == "started"
    assert response["protocol_id"] == "instant_calm"


def test_entrainment_websocket_rejects_an_unknown_protocol(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "start", "protocol_id": "unknown"})
        response = ws.receive_json()

    known = ", ".join(protocol["id"] for protocol in list_protocols())
    assert response == {"type": "error", "msg": f"Unknown protocol: unknown. Available: {known}"}
    # The ids read as words, not as the native lookup's Rust list.
    assert "[" not in response["msg"]


def test_entrainment_websocket_hides_the_engine_build_diagnostic(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Without the engine the caller reads the REST sentence; build steps stay in the log."""
    monkeypatch.setattr("fluctara.entrainment.runner._HAS_RUST", False)
    with (
        caplog.at_level(logging.WARNING, logger="fluctara.ws.entrainment"),
        client.websocket_connect(_url()) as ws,
    ):
        ws.send_json({"action": "start", "protocol_id": "instant_calm"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "Rust engine not available"}
    assert "maturin develop" in caplog.text


def test_entrainment_websocket_rejects_a_non_string_protocol(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "start", "protocol_id": 42})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "protocol_id must be a string"}


def test_entrainment_websocket_rejects_a_non_object_message(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json(["start"])
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "message must be an object"}


def test_entrainment_websocket_rejects_tick_before_start(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "tick", "dt_s": 1.0})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "no active session"}


def test_entrainment_websocket_advances_compiled_protocol_time(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        assert _start(ws)["type"] == "started"
        ws.send_json({"action": "tick", "dt_s": 5.0})
        response = ws.receive_json()

    assert response["type"] == "phase_update"
    assert response["state"] == "running"
    assert response["progress"] > 0.0
    assert response["phase_name"] is not None
    assert response["snapshot"] is not None


def test_entrainment_websocket_uses_the_default_tick_interval(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        assert _start(ws)["type"] == "started"
        ws.send_json({"action": "tick"})
        response = ws.receive_json()

    assert response["type"] == "phase_update"
    assert response["snapshot"]["session_elapsed_s"] == pytest.approx(0.5)


def test_entrainment_websocket_rejects_a_non_numeric_tick(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        assert _start(ws)["type"] == "started"
        ws.send_json({"action": "tick", "dt_s": "NaN"})
        response = ws.receive_json()

    assert response == {
        "type": "error",
        "msg": "dt_s must be finite and greater than zero",
    }


def test_entrainment_websocket_rejects_a_boolean_tick(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        assert _start(ws)["type"] == "started"
        ws.send_json({"action": "tick", "dt_s": True})
        response = ws.receive_json()

    assert response == {
        "type": "error",
        "msg": "dt_s must be finite and greater than zero",
    }


def test_entrainment_websocket_rejects_a_non_finite_tick(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        assert _start(ws)["type"] == "started"
        ws.send_json({"action": "tick", "dt_s": math.inf})
        response = ws.receive_json()

    assert response == {
        "type": "error",
        "msg": "dt_s must be finite and greater than zero",
    }


def test_entrainment_websocket_rejects_an_unrepresentable_tick(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        assert _start(ws)["type"] == "started"
        ws.send_json({"action": "tick", "dt_s": 10**1000})
        response = ws.receive_json()

    assert response == {
        "type": "error",
        "msg": "dt_s must be finite and greater than zero",
    }


def test_entrainment_websocket_rejects_a_non_positive_tick(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        assert _start(ws)["type"] == "started"
        ws.send_json({"action": "tick", "dt_s": 0.0})
        response = ws.receive_json()

    assert response == {
        "type": "error",
        "msg": "dt_s must be finite and greater than zero",
    }


def test_entrainment_websocket_rejects_pause_before_start(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "pause"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "no active session"}


def test_entrainment_websocket_pauses_a_running_protocol(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        assert _start(ws)["type"] == "started"
        ws.send_json({"action": "pause"})
        response = ws.receive_json()

    assert response == {"type": "paused"}


def test_entrainment_websocket_rejects_resume_before_start(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "resume"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "no active session"}


def test_entrainment_websocket_resumes_a_paused_protocol(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        assert _start(ws)["type"] == "started"
        ws.send_json({"action": "pause"})
        assert ws.receive_json() == {"type": "paused"}
        ws.send_json({"action": "resume"})
        response = ws.receive_json()

    assert response == {"type": "resumed"}


def test_entrainment_websocket_stops_without_an_active_protocol(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "stop"})
        response = ws.receive_json()

    assert response == {"type": "stopped", "state": "idle"}


def test_entrainment_websocket_stops_and_discards_a_running_protocol(
    client: TestClient,
) -> None:
    with client.websocket_connect(_url()) as ws:
        assert _start(ws)["type"] == "started"
        ws.send_json({"action": "stop"})
        stopped = ws.receive_json()
        ws.send_json({"action": "snapshot"})
        after_stop = ws.receive_json()

    assert stopped == {"type": "stopped", "state": "idle"}
    assert after_stop == {"type": "error", "msg": "no active session"}


def test_entrainment_websocket_rejects_snapshot_before_start(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "snapshot"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "no active session"}


def test_entrainment_websocket_returns_the_current_compiled_snapshot(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        assert _start(ws)["type"] == "started"
        ws.send_json({"action": "tick", "dt_s": 10.0})
        ws.receive_json()
        ws.send_json({"action": "snapshot"})
        response = ws.receive_json()

    assert response["type"] == "phase_update"
    assert response["state"] == "running"
    assert response["progress"] > 0.0
    assert response["phase_name"] is not None
    assert response["snapshot"]["beat_hz"] > 0.0


def test_entrainment_websocket_rejects_an_unknown_action(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "unsupported"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "unknown action: unsupported"}
