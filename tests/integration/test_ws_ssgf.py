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
from tests.integration.ssgf_runtime_support import SSGFRuntime
from tests.integration.ssgf_runtime_support import runtime as runtime

pytestmark = pytest.mark.skipif(
    find_spec("fluctara_engine") is None,
    reason="compiled Rust engine required",
)


@pytest.fixture(autouse=True, scope="module")
def _paying_account(pro_members: None) -> None:
    """Every test of this module uses a tool of the Pro plan."""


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
        "code": "invalid_request",
        "msg": "Invalid SSGF command; use documented bounds.",
    }


def test_ssgf_websocket_rejects_step_before_initialization(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "step"})
        response = ws.receive_json()

    assert response == {"type": "error", "code": "not_initialized", "msg": "not initialized"}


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

    assert response == {"type": "error", "code": "not_initialized", "msg": "not initialized"}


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

    assert response == {"type": "error", "code": "not_initialized", "msg": "not initialized"}


def test_ssgf_websocket_reset_succeeds_before_initialization(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "reset"})
        response = ws.receive_json()

    assert response == {"type": "reset"}


def test_ssgf_websocket_rejects_an_unknown_action(client: TestClient) -> None:
    with client.websocket_connect(_url()) as ws:
        ws.send_json({"action": "unsupported"})
        response = ws.receive_json()

    assert response == {
        "type": "error",
        "code": "invalid_request",
        "msg": "Invalid SSGF command; use documented bounds.",
    }


@pytest.mark.parametrize(
    "message",
    [
        None,
        [],
        {"action": "init", "n": 8},
        {"action": "step", "n_outer": "2"},
        {"action": "init", "n_micro": True},
        {"action": "init", "pgbo_enabled": 1},
    ],
)
def test_ordinary_protocol_mistakes_preserve_valid_connection_state(
    runtime: SSGFRuntime, message: object
) -> None:
    """Wrong object/parameter types produce fixed refusal and keep prior geometry."""
    with runtime.client.websocket_connect(runtime.websocket_url()) as ws:
        ws.send_json({"action": "init"})
        assert ws.receive_json()["type"] == "initialized"
        ws.send_json({"action": "step"})
        assert ws.receive_json()["data"]["step"] == 0
        completion = ws.receive_json()
        ws.send_json(message)
        assert ws.receive_json() == {
            "type": "error",
            "code": "invalid_request",
            "msg": "Invalid SSGF command; use documented bounds.",
        }
        ws.send_json({"action": "audio"})
        assert ws.receive_json()["data"] == completion["audio_mapping"]
        ws.send_json({"action": "step"})
        assert ws.receive_json()["data"]["step"] == 1
        assert ws.receive_json()["type"] == "step_complete"


def test_cumulative_socket_limit_and_reinitialization(runtime: SSGFRuntime) -> None:
    """Full work refusals preserve all prior steps; reinit starts a fresh native engine."""
    with runtime.client.websocket_connect(runtime.websocket_url()) as ws:
        ws.send_json({"action": "init"})
        assert ws.receive_json()["type"] == "initialized"
        for _ in range(2):
            ws.send_json({"action": "step", "n_outer": 100})
            for _ in range(100):
                assert ws.receive_json()["type"] == "ssgf_step_log"
            assert ws.receive_json()["steps"] == 100
        ws.send_json({"action": "step"})
        assert ws.receive_json()["code"] == "session_limit"
        ws.send_json({"action": "init"})
        assert ws.receive_json()["step_count"] == 0
        ws.send_json({"action": "step"})
        assert ws.receive_json()["data"]["step"] == 0
        assert ws.receive_json()["type"] == "step_complete"


def test_independent_connections_and_rest_state(runtime: SSGFRuntime) -> None:
    """Two sockets of the same real account do not share each other or its REST state."""
    client, headers = runtime.client, runtime.headers()
    assert client.post("/api/v1/ssgf/init", headers=headers).is_success
    assert client.post("/api/v1/ssgf/step", params={"n_outer": 3}, headers=headers).is_success
    with client.websocket_connect(runtime.websocket_url()) as first:
        first.send_json({"action": "init"})
        assert first.receive_json()["step_count"] == 0
        first.send_json({"action": "step"})
        assert first.receive_json()["data"]["step"] == 0
        assert first.receive_json()["type"] == "step_complete"
        with client.websocket_connect(runtime.websocket_url()) as second:
            second.send_json({"action": "audio"})
            assert second.receive_json()["code"] == "not_initialized"
            second.send_json({"action": "init"})
            assert second.receive_json()["step_count"] == 0
            second.send_json({"action": "reset"})
            assert second.receive_json()["type"] == "reset"
        first.send_json({"action": "step"})
        assert first.receive_json()["data"]["step"] == 1
        assert first.receive_json()["type"] == "step_complete"
    assert client.get("/api/v1/ssgf/state", headers=headers).json()["step_count"] == 3
    with client.websocket_connect(runtime.websocket_url()) as reconnected:
        reconnected.send_json({"action": "audio"})
        assert reconnected.receive_json()["code"] == "not_initialized"


def test_expired_registered_session_is_refused_at_upgrade(runtime: SSGFRuntime) -> None:
    """A real registered account's expired access token cannot open geometry."""
    from fluctara.platform.auth import get_auth_secret

    expired = create_token(runtime.users[0], get_auth_secret(), ttl_s=-1)
    with (
        pytest.raises(WebSocketDisconnect) as refused,
        runtime.client.websocket_connect(f"/ws/ssgf?token={expired}") as ws,
    ):
        ws.receive_json()
    assert refused.value.code == 1008


def test_confirmed_identity_change_ends_the_existing_geometry_connection(
    runtime: SSGFRuntime,
) -> None:
    """A real confirmed email transition ends geometry and refuses the old session."""
    from fluctara.platform.user_store_provider import get_user_store

    store = get_user_store()
    previous_epoch = store.session_epoch(runtime.users[1])
    with runtime.client.websocket_connect(runtime.websocket_url(1)) as ws:
        ws.send_json({"action": "init"})
        assert ws.receive_json()["type"] == "initialized"
        issued = store.request_email_change(runtime.users[1], "ssgf-bob-new@fluctara.test")
        assert issued is not None
        confirmed = store.confirm_email_change(runtime.users[1], issued.new_email, issued.token)
        assert confirmed is not None
        assert store.session_epoch(runtime.users[1]) > previous_epoch
        assert store.session_identity_snapshot(runtime.users[1]) == (
            issued.new_email,
            confirmed.security_epoch,
        )
        ws.send_json({"action": "step"})
        with pytest.raises(WebSocketDisconnect) as ended:
            ws.receive_json()
        assert ended.value.code == 1008
    with (
        pytest.raises(WebSocketDisconnect) as refused,
        runtime.client.websocket_connect(runtime.websocket_url(1)) as obsolete,
    ):
        obsolete.receive_json()
    assert refused.value.code == 1008
