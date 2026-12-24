# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real EVS WebSocket runtime tests
"""Exercise EVS through authenticated ASGI WebSockets and the compiled engine."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from importlib.util import find_spec

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app


@pytest.fixture(autouse=True)
def _biometric_choice_given(grant_biometrics: Callable[[str], None]) -> None:
    """Record the scorer account's choice through the authenticated consent route."""
    grant_biometrics("evs-runtime-user")


pytestmark = pytest.mark.skipif(
    find_spec("fluctara_engine") is None,
    reason="compiled Rust engine required",
)


@pytest.fixture(scope="module")
def client() -> Iterator[TestClient]:
    with TestClient(create_app()) as connected:
        yield connected


def _url() -> str:
    token = create_token("evs-runtime-user", _AUTH_SECRET)
    return f"/ws/evs?token={token}"


def _alpha_signal(samples: int, amplitude: float = 30.0) -> list[float]:
    return [amplitude * math.sin(2.0 * math.pi * 10.0 * index / 256.0) for index in range(samples)]


def _configure(ws: object, *, target_hz: float | None = 10.0) -> dict[str, object]:
    from starlette.testclient import WebSocketTestSession

    assert isinstance(ws, WebSocketTestSession)
    payload: dict[str, object] = {
        "action": "configure",
        "sample_rate": 256.0,
        "window_seconds": 1.0,
        "update_interval_ms": 100,
    }
    if target_hz is not None:
        payload["target_hz"] = target_hz
    ws.send_json(payload)
    response = ws.receive_json()
    assert isinstance(response, dict)
    return response


def test_evs_websocket_rejects_an_unauthenticated_upgrade(client: TestClient) -> None:
    with (
        pytest.raises(WebSocketDisconnect) as rejected,
        client.websocket_connect("/ws/evs") as ws,
    ):
        ws.receive_json()

    assert rejected.value.code == 1008


def test_evs_websocket_configures_default_target_as_unset(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        response = _configure(ws, target_hz=None)

    assert response == {"type": "configured", "target_hz": None, "sample_rate": 256.0}


def test_evs_websocket_rejects_baseline_data_before_configuration(
    client: TestClient,
) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "baseline_data", "voltages": [1.0]})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "not configured"}


def test_evs_websocket_rejects_baseline_finalization_before_configuration(
    client: TestClient,
) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "baseline_finalize"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "not configured"}


def test_evs_websocket_rejects_samples_before_configuration(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "samples", "voltages": [1.0]})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "not configured"}


def test_evs_websocket_rejects_stop_before_configuration(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "stop"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "not configured"}


def test_evs_websocket_finalizes_a_real_signal_baseline(client: TestClient) -> None:
    signal = _alpha_signal(256)
    with client.websocket_connect(_url()) as ws:
        assert _configure(ws)["type"] == "configured"
        ws.send_json({"action": "baseline_start"})
        assert ws.receive_json() == {"type": "baseline_started"}
        ws.send_json({"action": "baseline_data", "voltages": signal})
        assert ws.receive_json() == {
            "type": "baseline_data_received",
            "count": len(signal),
        }
        ws.send_json({"action": "baseline_finalize"})
        response = ws.receive_json()

    assert response["type"] == "baseline_finalized"
    assert response["baseline"] is not None
    assert response["baseline"]["alpha"] > response["baseline"]["delta"]


def test_evs_websocket_baseline_start_requires_explicit_sample_rate(
    client: TestClient,
) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "baseline_start"})
        response = ws.receive_json()

    assert response["type"] == "error"
    assert response["code"] == "sample_rate_required"


def test_evs_websocket_started_session_reports_elapsed_summary(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "start", "target_hz": 10.0})
        refused = ws.receive_json()
        assert refused["type"] == "error"
        assert refused["code"] == "sample_rate_required"

        assert _configure(ws)["type"] == "configured"
        ws.send_json({"action": "start", "target_hz": 10.0})
        assert ws.receive_json() == {"type": "session_started"}
        ws.send_json({"action": "stop"})
        response = ws.receive_json()

    assert response["type"] == "session_summary"
    assert response["data"]["total_duration_s"] >= 0.0


def test_evs_websocket_configured_session_starts_without_a_target_override(
    client: TestClient,
) -> None:
    with client.websocket_connect(_url()) as ws:
        assert _configure(ws, target_hz=None)["target_hz"] is None
        ws.send_json({"action": "start"})
        response = ws.receive_json()

    assert response == {"type": "session_started"}


def test_evs_websocket_configured_stop_reports_zero_elapsed_time(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        assert _configure(ws)["type"] == "configured"
        ws.send_json({"action": "stop"})
        response = ws.receive_json()

    assert response["type"] == "session_summary"
    assert response["data"]["total_duration_s"] == 0.0


def test_evs_websocket_sample_batch_emits_real_engine_snapshots(client: TestClient) -> None:
    signal = _alpha_signal(512, amplitude=50.0)
    with client.websocket_connect(_url()) as ws:
        assert _configure(ws)["type"] == "configured"
        ws.send_json({"action": "samples", "voltages": signal})
        snapshots: list[dict[str, object]] = []
        while True:
            response = ws.receive_json()
            if response["type"] == "batch_complete":
                completion = response
                break
            assert response["type"] == "evs_snapshot"
            snapshots.append(response["data"])

    assert snapshots
    assert completion["snapshots"] == len(snapshots)
    assert completion["samples"] == len(signal)
    assert all(snapshot["target_band"] == "alpha" for snapshot in snapshots)


def test_evs_websocket_reset_clears_a_configured_engine(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        assert _configure(ws)["type"] == "configured"
        ws.send_json({"action": "reset"})
        response = ws.receive_json()

    assert response == {"type": "reset"}


def test_evs_websocket_reset_succeeds_before_configuration(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "reset"})
        response = ws.receive_json()

    assert response == {"type": "reset"}


def test_evs_websocket_rejects_an_unknown_action(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "unsupported"})
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "unknown action: unsupported"}


def test_evs_websocket_refuses_another_accounts_samples(client: TestClient) -> None:
    """Even a configured scorer needs its own account's biometric grant."""
    token = create_token("evs-other", _AUTH_SECRET)
    with client.websocket_connect(f"/ws/evs?token={token}") as ws:
        assert _configure(ws)["type"] == "configured"
        ws.send_json({"action": "samples", "voltages": [1.0]})
        assert ws.receive_json() == {
            "type": "error",
            "code": "privacy_choice_required",
            "purpose": "PUR-BIOMETRIC",
            "reason": "missing_grant",
        }
