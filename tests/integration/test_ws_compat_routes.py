# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test WebSocket Compatibility Routes

from __future__ import annotations

from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_TOKEN = None


def _token() -> str:
    global _TOKEN
    if _TOKEN is None:
        _TOKEN = create_token("compat", _AUTH_SECRET)
    return _TOKEN


def _ws_url(path: str) -> str:
    return f"{path}?token={_token()}"


def _client() -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {_token()}"
    return client


def _authed_client(subject: str) -> TestClient:
    client = TestClient(create_app())
    client.headers["Authorization"] = f"Bearer {create_token(subject, _AUTH_SECRET)}"
    return client


def test_ws_biometrics_client_id_is_scoped_to_the_authenticated_user() -> None:
    """A shared ``client_id`` must not expose one user's biometrics to another.

    The ``{client_id}`` path segment is client-chosen, so two different
    authenticated users can name the same value. Their biometric state must stay
    partitioned by the token subject; only the raw ``client_id`` is echoed back.
    """
    alice_token = create_token("alice", _AUTH_SECRET)
    bob_token = create_token("bob", _AUTH_SECRET)
    alice = _authed_client("alice")
    bob = _authed_client("bob")

    with alice.websocket_connect(f"/ws/biometrics/shared?token={alice_token}") as ws:
        ws.receive_json()
        ws.send_json({"action": "update", "data": {"heart_rate": 199, "coherence": 0.99}})
        assert ws.receive_json()["biometrics"]["heart_rate"] == 199

    with bob.websocket_connect(f"/ws/biometrics/shared?token={bob_token}") as ws:
        connected = ws.receive_json()
        # Bob sees his own defaults, never Alice's writes; the echoed id is raw.
        assert connected["biometrics"]["heart_rate"] == 70
        assert connected["biometrics"]["coherence"] == 0.5
        assert connected["client_id"] == "shared"


def test_ws_biometrics_alias_status() -> None:
    client = _client()
    with client.websocket_connect(_ws_url("/ws/biometrics")) as ws:
        ws.receive_json()
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "status"
        assert "biometrics" in resp


def test_ws_biometrics_param_alias_update() -> None:
    client = _client()
    with client.websocket_connect(_ws_url("/ws/biometrics/test-client")) as ws:
        ws.receive_json()
        ws.send_json({"action": "biometric_update", "data": {"heart_rate": 88}})
        resp = ws.receive_json()
        assert resp["type"] == "biometrics_update"
        assert resp["biometrics"]["heart_rate"] == 88


def test_ws_adaptation_alias_start_and_status() -> None:
    client = _client()
    with client.websocket_connect(_ws_url("/ws/adaptation")) as ws:
        ws.receive_json()
        ws.send_json({"action": "start", "preset_id": "legacy"})
        resp = ws.receive_json()
        assert resp["type"] == "session_started"
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "status"
        assert "session" in resp


def test_ws_adaptation_biometric_update_and_tick_echo_client_id() -> None:
    """The adaptation biometric-update and tick actions stay scoped to the user."""
    client = _client()
    with client.websocket_connect(_ws_url("/ws/adaptation/dev")) as ws:
        assert ws.receive_json()["client_id"] == "dev"
        ws.send_json({"action": "sample", "data": {"stress_index": 0.6}})
        resp = ws.receive_json()
        assert resp["type"] == "adaptation_update"
        assert resp["client_id"] == "dev"
        assert resp["biometrics"]["stress_index"] == 0.6
        ws.send_json({"action": "tick"})
        resp = ws.receive_json()
        assert resp["type"] == "tick_result"
        assert resp["session"]["elapsed_seconds"] == 1.0
        ws.send_json({"action": "stop"})
        resp = ws.receive_json()
        assert resp["type"] == "session_stopped"
        assert resp["client_id"] == "dev"
        assert resp["session"]["active"] is False


def test_ws_audio_alias_status_and_params() -> None:
    client = _client()
    with client.websocket_connect(_ws_url("/ws/audio/tester")) as ws:
        ws.receive_json()
        ws.send_json({"action": "set_params", "params": {"carrier": 432, "beat": 8}})
        resp = ws.receive_json()
        assert resp["type"] == "params_updated"
        ws.send_json({"action": "get_state"})
        resp = ws.receive_json()
        assert resp["type"] == "state"
        assert resp["session"]["params"]["carrier"] == 432


def test_ws_audio_multi_carrier_chakra_and_stop_echo_client_id() -> None:
    """The multi-carrier, chakra, and stop audio actions echo the raw client_id."""
    client = _client()
    with client.websocket_connect(_ws_url("/ws/audio/tester")) as ws:
        assert ws.receive_json()["client_id"] == "tester"
        ws.send_json({"action": "multi_carrier", "carriers": [111, 222], "playing": True})
        resp = ws.receive_json()
        assert resp["type"] == "multi_carrier_updated"
        assert resp["client_id"] == "tester"
        assert resp["session"]["multi_carriers"] == [111, 222]
        ws.send_json({"action": "play_chakra", "chakra_id": 3})
        resp = ws.receive_json()
        assert resp["type"] == "chakra_playing"
        assert resp["session"]["scpn_target"] == "chakra_3"
        ws.send_json({"action": "stop"})
        resp = ws.receive_json()
        assert resp["type"] == "stopped"
        assert resp["session"]["is_playing"] is False


def test_ws_connections_alias_status() -> None:
    client = _client()
    with client.websocket_connect(_ws_url("/ws/connections")) as ws:
        resp = ws.receive_json()
        assert resp["type"] == "status"
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "status"


def test_ws_simulate_biometrics_alias() -> None:
    client = _client()
    with client.websocket_connect(_ws_url("/ws/simulate-biometrics/sim1")) as ws:
        ws.receive_json()
        ws.send_json({"action": "status"})
        resp = ws.receive_json()
        assert resp["type"] == "status"
        assert "biometrics" in resp
