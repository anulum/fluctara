# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ws Orchestrator
"""WebSocket contract of the session orchestrator: authentication, actions and error frames."""

from __future__ import annotations

import base64
import logging
from collections.abc import Callable
from typing import NoReturn

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fluctara.devices.catalog import DEVICE_CATALOG, DeviceType
from fluctara.devices.errors import DeviceNotIntegratedError
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.sessions.orchestrator import SESSION_START_UNAVAILABLE, SessionOrchestrator

_token = None
_client = None


def _ws_url(path: str) -> str:
    global _token
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    return f"{path}?token={_token}"


def _fresh_client() -> TestClient:
    global _client, _token
    if _client is None:
        _client = TestClient(create_app())
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    _client.headers["Authorization"] = f"Bearer {_token}"
    with _client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        ws.send_json({"action": "status"})
        if ws.receive_json()["state"] != "idle":
            ws.send_json({"action": "abort"})
            assert ws.receive_json()["type"] == "session_aborted"
    return _client


def test_ws_status() -> None:
    """A fresh orchestrator reports idle over the socket."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "status"
        assert resp["state"] == "idle"


def test_ws_rejects_an_unauthenticated_upgrade() -> None:
    """An upgrade without a token is closed with policy violation 1008."""
    with (
        pytest.raises(WebSocketDisconnect) as rejected,
        _fresh_client().websocket_connect("/ws/orchestrator"),
    ):
        pass

    assert rejected.value.code == 1008


def test_ws_status_accepts_ed25519_token_through_real_upgrade(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An Ed25519-signed token opens the socket through the real upgrade."""
    client = _fresh_client()
    private = Ed25519PrivateKey.generate()
    encoded = base64.urlsafe_b64encode(private.private_bytes_raw()).decode().rstrip("=")
    monkeypatch.setenv("FLUCTARA_TOKEN_SIGNING_PRIVATE_KEY", encoded)
    monkeypatch.setenv("FLUCTARA_TOKEN_SIGNING_KID", "ws-integration")
    token = create_token("ws-ed-user", "not-used-for-ed25519")

    with client.websocket_connect(f"/ws/orchestrator?token={token}") as ws:
        ws.send_json({"action": "status"})
        response = ws.receive_json()

    assert response["type"] == "status"
    assert response["state"] == "idle"


def test_ws_start() -> None:
    """Starting a session answers its identifier in baseline with the client as signal source."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        ws.send_json({"action": "start", "goal": "relax"})
        resp = ws.receive_json()
        assert resp["type"] == "session_started"
        assert resp["state"] == "baseline"
        assert "session_id" in resp
        assert resp["signal_source"] == "client_supplied"
        assert resp["device_integration"] == "simulated_unqualified"


def test_ws_start_rejects_a_second_active_session() -> None:
    """A second start while a session runs answers an error frame."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        ws.send_json({"action": "start", "goal": "relax"})
        assert ws.receive_json()["type"] == "session_started"

        ws.send_json({"action": "start", "goal": "focus"})
        rejected = ws.receive_json()

    assert rejected == {"type": "error", "msg": "Cannot start from state baseline"}


def test_ws_start_fault_sends_a_fixed_frame_and_logs_the_cause(
    monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """A driver or board fault reads as a fixed sentence; the socket stays open and idle."""
    client = _fresh_client()

    def missing_driver(self: SessionOrchestrator, device_type: str) -> NoReturn:
        raise RuntimeError("brainflow not installed. Install with: pip install 'fluctara[devices]'")

    monkeypatch.setattr(SessionOrchestrator, "_connect_device", missing_driver)
    # create_app() reconfigures the root handlers, so capture on the socket's own logger.
    socket_logger = logging.getLogger("fluctara.ws.orchestrator")
    monkeypatch.setattr(socket_logger, "handlers", [*socket_logger.handlers, caplog.handler])
    with (
        caplog.at_level(logging.WARNING, logger="fluctara.ws.orchestrator"),
        client.websocket_connect(_ws_url("/ws/orchestrator")) as ws,
    ):
        ws.send_json({"action": "start", "goal": "relax"})
        rejected = ws.receive_json()
        ws.send_json({"action": "status"})
        status = ws.receive_json()

    assert rejected == {"type": "error", "msg": SESSION_START_UNAVAILABLE}
    assert "brainflow not installed" in caplog.text
    assert status["state"] == "idle"


def test_ws_start_names_an_unconnectable_device() -> None:
    """A device this server cannot reach answers the catalogue's own sentence."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        ws.send_json({"action": "start", "goal": "relax", "device_type": "oura_ring"})
        rejected = ws.receive_json()

    expected = str(DeviceNotIntegratedError(DEVICE_CATALOG[DeviceType("oura_ring")]))
    assert rejected == {"type": "error", "msg": expected}


def test_ws_abort() -> None:
    """Aborting a started session answers the aborted summary."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        ws.send_json({"action": "start", "goal": "focus"})
        ws.receive_json()
        ws.send_json({"action": "abort"})
        resp = ws.receive_json()
        assert resp["type"] == "session_aborted"


def test_ws_telemetry() -> None:
    """A fresh orchestrator has no telemetry."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        ws.send_json({"action": "telemetry"})
        resp = ws.receive_json()
        assert resp["type"] == "telemetry"
        assert resp["events"] == []


def test_ws_unknown_action() -> None:
    """An unknown action answers an error frame."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"


def test_ws_tick(grant_biometrics: Callable[[str], None]) -> None:
    """A tick during baseline answers the baseline state."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        # Keep the consent request outside the ten-second baseline window.
        ws.send_json({"action": "tick", "data": {"eeg_channels": [[0.5, 0.6]]}})
        assert ws.receive_json() == {
            "type": "error",
            "code": "privacy_choice_required",
            "purpose": "PUR-BIOMETRIC",
            "reason": "missing_grant",
        }
        grant_biometrics("test")
        ws.send_json({"action": "start", "goal": "relax", "baseline_duration_s": 10.0})
        assert ws.receive_json()["type"] == "session_started"
        ws.send_json({"action": "tick", "data": {"eeg_channels": [[0.5, 0.6]]}})
        resp = ws.receive_json()
        assert resp["type"] == "tick_result"
        assert resp["state"] == "baseline"


def test_ws_tick_while_idle_reports_the_unchanged_state() -> None:
    """A tick with no session reports idle."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        ws.send_json({"action": "tick", "data": {}})
        resp = ws.receive_json()

    assert resp == {"type": "tick_result", "state": "idle"}


def test_ws_start_invalid_goal() -> None:
    """An unknown goal answers an error frame."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        ws.send_json({"action": "start", "goal": "invalid"})
        resp = ws.receive_json()
        assert resp["type"] == "error"


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"device_type": "muse"}, "device_type: Value error, Unknown device type: muse"),
        ({"baseline_duration_s": -1}, "baseline_duration_s: Input should be greater than 0"),
        (
            {"target_duration_s": "long"},
            "target_duration_s: Input should be a valid number, unable to parse string as a number",
        ),
    ],
)
def test_ws_start_with_an_invalid_field_answers_an_error_and_keeps_the_socket(
    fields: dict[str, object], message: str
) -> None:
    """An invalid start field answers one error frame, starts nothing and keeps the socket."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        ws.send_json({"action": "start", "goal": "relax", **fields})
        rejected = ws.receive_json()
        ws.send_json({"action": "status"})
        status = ws.receive_json()

    assert rejected == {"type": "error", "msg": message}
    assert status["state"] == "idle"
    assert status["session_id"] is None


@pytest.mark.parametrize("n", ["5", None, True, 0, -1, 201, 2.5])
def test_ws_telemetry_refuses_an_n_off_1_to_200_and_stays_open(n: object) -> None:
    """A telemetry ``n`` that is not an integer from 1 to 200 answers an error frame."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        ws.send_json({"action": "telemetry", "n": n})
        assert ws.receive_json() == {
            "type": "error",
            "msg": "telemetry.n must be an integer from 1 to 200",
        }
        ws.send_json({"action": "status"})
        assert ws.receive_json()["type"] == "status"


def test_ws_telemetry_takes_both_bounds() -> None:
    """``n`` 1 and 200 answer telemetry frames with at most that many events."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        for n in (1, 200):
            ws.send_json({"action": "telemetry", "n": n})
            frame = ws.receive_json()
            assert frame["type"] == "telemetry"
            assert len(frame["events"]) <= n


@pytest.mark.parametrize("frame", [[1, 2], "telemetry", 3])
def test_ws_a_frame_that_is_not_an_object_is_refused(frame: object) -> None:
    """A frame that is not a JSON object answers an error frame and the socket stays open."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        ws.send_json(frame)
        assert ws.receive_json() == {"type": "error", "msg": "message must be an object"}
        ws.send_json({"action": "status"})
        assert ws.receive_json()["type"] == "status"


@pytest.mark.parametrize("data", [[1, 2], None, "eeg", 3])
def test_ws_tick_data_that_is_not_an_object_is_refused(data: object) -> None:
    """A tick whose ``data`` is not an object answers an error frame; the socket stays open."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/orchestrator")) as ws:
        ws.send_json({"action": "start", "goal": "relax", "baseline_duration_s": 10})
        assert ws.receive_json()["type"] == "session_started"
        ws.send_json({"action": "tick", "data": data})
        assert ws.receive_json() == {"type": "error", "msg": "tick.data must be an object"}
        ws.send_json({"action": "abort"})
        assert ws.receive_json()["type"] == "session_aborted"
