# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test WebSocket Compatibility Routes
"""The legacy CCW sockets: scoping, biometric choice, withdrawal and malformed messages."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.ws.auth import BIOMETRIC_CHOICE_REQUIRED, biometric_choice_required_frame

_TOKEN = None


@pytest.fixture(autouse=True)
def _isolated_rights(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """A private rights store per test, with the biometric choice given for the shared users."""
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(tmp_path / "rights.db"))
    reset_rights_store()
    for subject in ("compat", "alice", "bob"):
        _grant(subject)
    yield
    reset_rights_store()


def _grant(subject: str) -> None:
    get_rights_store().record_grant(
        subject,
        "PUR-BIOMETRIC",
        notice_version_for("PUR-BIOMETRIC"),
        granted=True,
        decision_code="test.granted",
    )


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


def _socket_url(path: str, subject: str) -> str:
    return f"{path}?token={create_token(subject, _AUTH_SECRET)}"


@pytest.mark.parametrize(
    "path", ["/ws/biometrics", "/ws/adaptation/x", "/ws/audio", "/ws/connections"]
)
def test_a_socket_without_a_token_is_refused(path: str) -> None:
    """Every compatibility socket closes an unauthenticated handshake as a policy violation."""
    client = TestClient(create_app())
    with pytest.raises(WebSocketDisconnect) as refused, client.websocket_connect(path) as ws:
        ws.receive_json()
    assert refused.value.code == 1008


@pytest.mark.parametrize(
    ("path", "unknown", "status"),
    [
        ("/ws/biometrics", "Unknown action: dance", "status"),
        ("/ws/adaptation", "unknown action: dance", "status"),
        ("/ws/audio", "Unknown action: dance", "state"),
        ("/ws/audio/sessions", "Unknown action: dance", "status"),
        ("/ws/connections", "Unknown action: dance", "status"),
        ("/ws/simulate-biometrics", "Unknown action: dance", "status"),
    ],
)
def test_pings_unknown_actions_and_malformed_messages_are_answered(
    path: str, unknown: str, status: str
) -> None:
    """A ping, an unknown action, a non-object and invalid JSON are answered; the socket stays."""
    client = TestClient(create_app())
    with client.websocket_connect(_socket_url(path, "ws-messages")) as ws:
        ws.receive_json()
        ws.send_json({"action": "ping"})
        assert ws.receive_json()["type"] == "pong"
        ws.send_json({"action": "dance"})
        assert ws.receive_json() == {"type": "error", "msg": unknown}
        for raw in ("[1, 2]", "not json"):
            ws.send_text(raw)
            assert ws.receive_json() == {"type": "error", "msg": "message must be a JSON object"}
        ws.send_json({"action": "status"})
        assert ws.receive_json()["type"] == status


def _exchange(
    path: str, subject: str, message: dict[str, Any], client: TestClient | None = None
) -> dict[str, Any]:
    """Open ``path`` as ``subject``, send ``message`` and return the answer.

    ``client`` reuses one application for several exchanges; without it each
    exchange builds its own, as a single check needs nothing more.
    """
    with (client or TestClient(create_app())).websocket_connect(_socket_url(path, subject)) as ws:
        ws.receive_json()
        ws.send_json(message)
        answer: dict[str, Any] = ws.receive_json()
        return answer


def test_biometric_actions_need_the_choice_and_withdrawal_drops_them() -> None:
    """Readings need PUR-BIOMETRIC; withdrawing it drops them, and the sessions stay.

    One application serves all nine socket exchanges and the withdrawal: building
    one per exchange took most of the test's time and brought it near the 30 s
    per-test limit on a slow runner.
    """
    user = "ws-withdraw"
    client = TestClient(create_app())
    sends = (
        ("/ws/biometrics", {"action": "update", "data": {"heart_rate": 99}}),
        ("/ws/adaptation", {"action": "sample", "data": {"stress_index": 0.9}}),
        ("/ws/audio", {"action": "biofeedback_update", "biofeedback": {"hrv_rmssd": 41}}),
    )
    for path, message in sends:
        assert _exchange(path, user, message, client) == BIOMETRIC_CHOICE_REQUIRED

    _grant(user)
    assert _exchange(sends[0][0], user, sends[0][1], client)["biometrics"]["heart_rate"] == 99
    assert _exchange(sends[1][0], user, sends[1][1], client)["biometrics"]["stress_index"] == 0.9
    assert _exchange(sends[2][0], user, sends[2][1], client)["biofeedback"] == {"hrv_rmssd": 41}

    withdrawn = client.post(
        "/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC",
        headers={"Authorization": f"Bearer {create_token(user, _AUTH_SECRET)}"},
    )
    assert withdrawn.json() == {"withdrawn": True}

    status = _exchange("/ws/biometrics", user, {"action": "status"}, client)
    assert status["biometrics"]["heart_rate"] == 70
    adaptation = _exchange("/ws/adaptation", user, {"action": "status"}, client)
    assert adaptation["biometrics"]["stress_index"] == 0.3
    audio = _exchange("/ws/audio", user, {"action": "status"}, client)
    assert "last_biofeedback" not in audio["session"]
    for path, message in sends:
        refused_after = _exchange(path, user, message, client)
        assert refused_after == biometric_choice_required_frame("withdrawn")
        assert refused_after["reason"] == "withdrawn"


def test_connections_count_only_the_callers_own_sessions() -> None:
    """The connection status reports the caller's sessions, never other accounts' numbers.

    One application serves all five socket exchanges, as it does for concurrent
    users in production; rebuilding it for each exchange exhausted CI's budget.
    """
    client = TestClient(create_app())
    for path, subject in (
        ("/ws/biometrics/one", "ws-count-a"),
        ("/ws/audio/one", "ws-count-a"),
        ("/ws/biometrics/one", "ws-count-b"),
        ("/ws/biometrics/two", "ws-count-b"),
    ):
        _exchange(path, subject, {"action": "ping"}, client)
    with client.websocket_connect(_socket_url("/ws/connections", "ws-count-a")) as ws:
        assert ws.receive_json()["connections"] == {"biometrics": 1, "adaptation": 0, "audio": 1}
        ws.send_json({"action": "list"})
        assert ws.receive_json()["connections"] == {"biometrics": 1, "adaptation": 0, "audio": 1}


def test_odd_payloads_are_ignored_and_a_chakra_must_be_a_number() -> None:
    """Non-object readings and parameters change nothing; a chakra id must parse as a number.

    Reuse one real application for the five malformed and valid exchanges so
    route construction does not consume the per-test coverage timeout.
    """
    user = "ws-odd"
    _grant(user)
    client = TestClient(create_app())
    reading = _exchange("/ws/biometrics", user, {"action": "update", "data": [1, 2]}, client)
    assert reading["biometrics"]["heart_rate"] == 70
    sample = _exchange("/ws/adaptation", user, {"action": "sample", "data": "high"}, client)
    assert sample["biometrics"]["stress_index"] == 0.3
    params = _exchange("/ws/audio", user, {"action": "set_params", "params": ["loud"]}, client)
    assert params["session"]["params"]["carrier"] == 432
    assert _exchange(
        "/ws/audio", user, {"action": "play_chakra", "chakra_id": "crown"}, client
    ) == {
        "type": "error",
        "msg": "chakra_id must be an integer",
    }
    assert (
        _exchange("/ws/audio", user, {"action": "play_chakra", "chakra_id": "5"}, client)[
            "session"
        ]["scpn_target"]
        == "chakra_5"
    )


def test_the_audio_sessions_path_lists_connections_rather_than_opening_a_session() -> None:
    """``/ws/audio/sessions`` is the connection listing, not an audio session named "sessions"."""
    with TestClient(create_app()).websocket_connect(
        _socket_url("/ws/audio/sessions", "ws-sessions")
    ) as ws:
        first = ws.receive_json()
    assert first["type"] == "status"
    assert first["user_id"] == "ws-sessions"
    assert set(first["connections"]) == {"biometrics", "adaptation", "audio"}
