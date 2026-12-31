# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Tests of frames that are no command
"""One wrong frame answers an error on every command socket and does not end it."""

from __future__ import annotations

import json
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.server import create_app
from fluctara.ws.command_frames import MAX_FRAME_CHARACTERS, NOT_AN_OBJECT, NOT_JSON, TOO_LONG

SOCKETS = [
    "/ws/breath-pacer/one",
    "/ws/closedloop",
    "/ws/devices",
    "/ws/entrainment",
    "/ws/evs",
    "/ws/group",
    "/ws/lazarus/one",
    "/ws/notifications",
    "/ws/orchestrator",
    "/ws/scpn",
]


@pytest.fixture(scope="module")
def client() -> TestClient:
    """The complete application for all sockets of this module."""
    return TestClient(create_app())


def _command_of(characters: int) -> str:
    """Write a command that no socket knows, filled up to a length."""
    command = '{"action": "no-such-action"'
    return command + " " * (characters - len(command) - 1) + "}"


@pytest.mark.usefixtures("pro_members")
@pytest.mark.parametrize("path", SOCKETS)
def test_a_frame_that_is_no_command_leaves_the_socket_open(client: TestClient, path: str) -> None:
    """Broken text, a binary frame, a list and a text too long each get their reason.

    The longest command that is allowed is read after them.
    """
    token = create_token(f"frames-{uuid4().hex}", get_auth_secret())
    with client.websocket_connect(f"{path}?token={token}") as socket:
        socket.send_text('{"action": ')
        assert socket.receive_json() == {"type": "error", "msg": NOT_JSON}
        socket.send_bytes(json.dumps({"action": "status"}).encode())
        assert socket.receive_json() == {"type": "error", "msg": NOT_JSON}
        socket.send_text('["status"]')
        assert socket.receive_json() == {"type": "error", "msg": NOT_AN_OBJECT}
        socket.send_text(_command_of(MAX_FRAME_CHARACTERS + 1))
        assert socket.receive_json() == {"type": "error", "msg": TOO_LONG}
        socket.send_text(_command_of(MAX_FRAME_CHARACTERS))
        answer = socket.receive_json()
        assert answer["type"] == "error"
        assert "action" in answer["msg"]


@pytest.mark.parametrize(
    "text",
    [
        pytest.param('{"action": "mark_read", "notification_id": "\\ud800"}', id="half a pair"),
        pytest.param("[" * 200_000, id="deeper than the decoder goes"),
    ],
)
def test_a_text_that_nothing_can_go_on_with_is_refused(client: TestClient, text: str) -> None:
    """The decoder accepts the first one; the database would not."""
    token = create_token("frames-beyond", get_auth_secret())
    with client.websocket_connect(f"/ws/notifications?token={token}") as socket:
        socket.send_text(text)
        assert socket.receive_json() == {"type": "error", "msg": NOT_JSON}
        socket.send_json({"action": "stats"})
        assert socket.receive_json()["type"] == "stats"


def test_a_whole_surrogate_pair_reaches_the_handler(client: TestClient) -> None:
    """An escaped character outside the basic plane is a text like any other."""
    token = create_token("frames-within", get_auth_secret())
    with client.websocket_connect(f"/ws/notifications?token={token}") as socket:
        socket.send_text('{"action": "\\ud83c\\udf19"}')
        assert socket.receive_json() == {
            "type": "error",
            "msg": "unknown action: \N{CRESCENT MOON}",
        }


@pytest.mark.parametrize(
    ("path", "command", "refusal"),
    [
        ("/ws/evs", '{"action": "configure", "sample_rate": %s}', "sample_rate must be"),
        ("/ws/lazarus/one", '{"action": "update", "dt": %s}', "dt must be"),
        (
            "/ws/lazarus/one",
            '{"action": "update", "biometric_coherence": %s}',
            "biometric_coherence must be",
        ),
    ],
)
@pytest.mark.parametrize("number", ["1" + "0" * 400, "NaN", "1e999", "-1"])
def test_a_number_that_no_float_can_hold_is_refused_by_name(
    client: TestClient, path: str, command: str, refusal: str, number: str
) -> None:
    """The socket says which field it cannot use and stays open."""
    token = create_token("frames-numbers", get_auth_secret())
    with client.websocket_connect(f"{path}?token={token}") as socket:
        socket.send_text(command % number)
        assert socket.receive_json()["msg"].startswith(refusal)
        socket.send_json({"action": "no-such-action"})
        assert socket.receive_json()["type"] == "error"


@pytest.mark.parametrize(
    ("command", "field"),
    [
        ({"action": "start", "pattern_id": "no-such-pattern"}, "pattern_id"),
        ({"action": "start", "pattern_id": ["coherence"]}, "pattern_id"),
        ({"action": "start", "duration_min": None}, "duration_min"),
        ({"action": "start", "duration_min": True}, "duration_min"),
        ({"action": "start", "duration_min": 0}, "duration_min"),
        ({"action": "start", "duration_min": 60.5}, "duration_min"),
        ({"action": "resonance_hrv", "test_id": {"a": 1}}, "test_id"),
    ],
)
def test_the_breath_pacer_names_the_field_it_refuses(
    client: TestClient, command: dict[str, object], field: str
) -> None:
    """A field that the pacer cannot use leaves the socket open for a right one."""
    token = create_token("frames-pacer", get_auth_secret())
    with client.websocket_connect(f"/ws/breath-pacer/one?token={token}") as socket:
        socket.send_json(command)
        answer = socket.receive_json()
        assert answer["type"] == "error"
        assert answer["msg"].startswith(field)
        socket.send_json({"action": "start", "pattern_id": "coherence", "duration_min": 60})
        started = socket.receive_json()
        assert (started["type"], started["duration_s"]) == ("started", 3600)


@pytest.mark.parametrize(
    ("command", "refusal"),
    [
        ({"action": "create", "visibility": ["invite"]}, "visibility must be one of"),
        ({"action": "create", "display_name": {"a": 1}}, "display_name must be a string"),
        ({"action": "join", "room_id": ["a"]}, "room_id and display_name must be strings"),
        (
            {"action": "join", "code": "ABCDEF", "display_name": 5},
            "room_id and display_name must be strings",
        ),
    ],
)
def test_the_group_socket_names_the_field_it_refuses(
    client: TestClient, command: dict[str, object], refusal: str
) -> None:
    """A field of a wrong type never reaches the database, and the member stays connected."""
    token = create_token("frames-group", get_auth_secret())
    with client.websocket_connect(f"/ws/group?token={token}") as socket:
        socket.send_json(command)
        answer = socket.receive_json()
        assert answer["type"] == "error"
        assert answer["msg"].startswith(refusal)
        socket.send_json({"action": "ping", "t0": 1})
        assert socket.receive_json()["type"] == "pong"
