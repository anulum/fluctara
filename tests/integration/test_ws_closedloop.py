# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ws Closedloop

from __future__ import annotations

from importlib.util import find_spec
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fluctara.closedloop.coordinator import ClosedLoopCoordinator
from fluctara.closedloop.provider import reset_coordinators, set_coordinator
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_HAS_RUST = find_spec("fluctara_engine") is not None

_token = None


def _ws_url(path: str) -> str:
    global _token
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    return f"{path}?token={_token}"


def _fresh_client() -> TestClient:
    global _token
    reset_coordinators()
    set_coordinator("test", ClosedLoopCoordinator())
    c = TestClient(create_app())
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    c.headers["Authorization"] = f"Bearer {_token}"
    return c


def test_ws_status() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "status"
        assert "running" in resp


def test_ws_rejects_an_unauthenticated_upgrade() -> None:
    client = _fresh_client()
    with (
        pytest.raises(WebSocketDisconnect) as rejected,
        client.websocket_connect("/ws/closedloop") as ws,
    ):
        ws.receive_json()

    assert rejected.value.code == 1008


def test_ws_stop() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "stop"})
        resp = ws.receive_json()
        assert resp["type"] == "stopped"


def test_ws_history() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "history"})
        resp = ws.receive_json()
        assert resp["type"] == "history"
        assert resp["events"] == []


def test_ws_unknown_action() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"


def test_ws_ingest_when_idle_returns_null_event() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "ingest", "data": {"hrv_coherence": 0.8}})
        resp = ws.receive_json()
        assert resp["type"] == "ingested"
        assert resp["event"] is None


def test_ws_ingest_rejects_non_dict_data() -> None:
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "ingest", "data": "not-a-dict"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert "object" in resp["msg"]


@pytest.mark.skipif(not _HAS_RUST, reason="requires the Rust extension")
def test_ws_start_configures_biometrics_engine() -> None:
    """`start` wires the biometrics engine so ingested HRV can drive the rules."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "start"})
        started = ws.receive_json()
        assert started["type"] == "started"
        ws.send_json({"action": "status"})
        status = ws.receive_json()
        assert status["has_bio"] is True
        assert status["has_loop"] is True


@pytest.mark.skipif(not _HAS_RUST, reason="requires the Rust extension")
def test_ws_real_biometrics_hrv_drives_a_frequency_update() -> None:
    """End-to-end over the real Rust engine: a started session fed a stream of
    RR intervals (plus EEG) computes HRV, runs the adaptation rules, and emits
    at least one typed `frequency_update` with a numeric target."""
    client = _fresh_client()
    eeg = [[0.01 * ((i % 17) - 8) for i in range(300)]]
    # A spread of RR intervals so the HRV analyser has enough beats to score.
    rr_stream = [760.0, 1080.0, 720.0, 1100.0, 690.0, 1010.0, 880.0, 940.0, 700.0, 1120.0]
    updates: list[float] = []
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "start"})
        assert ws.receive_json()["type"] == "started"
        for rr in rr_stream:
            ws.send_json({"action": "ingest", "data": {"hr_rr_ms": rr, "eeg_channels": eeg}})
            msg = ws.receive_json()
            if msg["type"] == "adaptation" and str(msg["event"]["action"]).startswith(
                "adjust_frequency:"
            ):
                freq = ws.receive_json()
                assert freq["type"] == "frequency_update"
                assert isinstance(freq["target_hz"], (int, float))
                updates.append(freq["target_hz"])
    assert updates, "HRV ingestion did not produce any frequency_update"


class _FixedEventCoordinator(ClosedLoopCoordinator):
    """A coordinator whose every ingest yields one prepared adaptation event."""

    def __init__(self, action: str) -> None:
        super().__init__()
        self._action = action

    def on_data(self, device_data: Any) -> dict[str, Any] | None:
        return {"timestamp": 1.0, "evs_score": 55.0, "outcomes": [], "action": self._action}


def _client_with(action: str) -> TestClient:
    client = _fresh_client()
    set_coordinator("test", _FixedEventCoordinator(action))
    return client


@pytest.mark.parametrize(
    "action",
    ["no_action", "switch_protocol:deep_focus", "adjust_frequency:nan", "adjust_frequency:abc"],
)
def test_ws_events_without_a_frequency_do_not_drop_the_socket(action: str) -> None:
    """Only a finite adjust_frequency yields a frequency update; the socket keeps serving."""
    client = _client_with(action)
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "ingest", "data": {"eeg_channels": [[0.1]]}})
        adaptation = ws.receive_json()
        assert adaptation["type"] == "adaptation"
        assert adaptation["event"]["action"] == action
        ws.send_json({"action": "status"})
        assert ws.receive_json()["type"] == "status"


def test_ws_adjust_frequency_event_sends_the_new_target() -> None:
    """A finite adjust_frequency action is followed by a frequency update."""
    client = _client_with("adjust_frequency:11.5")
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "ingest", "data": {}})
        assert ws.receive_json()["type"] == "adaptation"
        update = ws.receive_json()
        assert update == {
            "type": "frequency_update",
            "target_hz": 11.5,
            "timestamp": 1.0,
            "evs_score": 55.0,
        }


def test_ws_non_object_message_is_refused_and_the_socket_stays_open() -> None:
    """A JSON array or string is answered with an error, not a dropped connection."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json([1, 2])
        assert ws.receive_json() == {"type": "error", "msg": "message must be an object"}
        ws.send_json({"action": "status"})
        assert ws.receive_json()["type"] == "status"


@pytest.mark.parametrize("n", ["5", 0, True, 201, 2.5])
def test_ws_history_refuses_an_invalid_count(n: object) -> None:
    """history.n must be an integer within the stored history bound."""
    client = _fresh_client()
    with client.websocket_connect(_ws_url("/ws/closedloop")) as ws:
        ws.send_json({"action": "history", "n": n})
        assert ws.receive_json() == {
            "type": "error",
            "msg": f"history.n must be an integer from 1 to {ClosedLoopCoordinator.MAX_HISTORY}",
        }
        ws.send_json({"action": "status"})
        assert ws.receive_json()["type"] == "status"
