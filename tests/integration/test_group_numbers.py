# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Numbers in a shared room
"""Keep a second member connected when a command carries a number outside the wire format."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession

from fluctara.api.v1.privacy import get_rights_store, reset_rights_store
from fluctara.db import field_seal
from fluctara.db.engine import get_session
from fluctara.db.models import GenericStore
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.privacy.registry import notice_version_for
from tests.ws_backplane_delivery_support import worker_settings


@pytest.fixture
def room_members(
    app: FastAPI, tmp_path: Path
) -> Iterator[tuple[WebSocketTestSession, WebSocketTestSession, str]]:
    """Give the host biometric consent and join a guest by code on the same event loop."""
    host_id, guest_id = str(uuid4()), str(uuid4())
    with worker_settings(tmp_path, ""):
        reset_rights_store()
        try:
            with TestClient(app) as client:
                get_rights_store().record_grant(
                    host_id,
                    "PUR-BIOMETRIC",
                    notice_version_for("PUR-BIOMETRIC"),
                    granted=True,
                    decision_code="test.granted",
                )
                host_token = create_token(host_id, get_auth_secret())
                guest_token = create_token(guest_id, get_auth_secret())
                with (
                    client.websocket_connect(f"/ws/group?token={host_token}") as host,
                    client.websocket_connect(f"/ws/group?token={guest_token}") as guest,
                ):
                    host.send_json({"action": "create", "protocol_id": "calm"})
                    created = host.receive_json()
                    assert created["type"] == "room_created"
                    guest.send_json({"action": "join", "code": created["join_code"]})
                    assert guest.receive_json()["type"] == "joined"
                    assert host.receive_json()["type"] == "participant_joined"
                    yield host, guest, created["room_id"]
        finally:
            reset_rights_store()


@pytest.mark.parametrize("number", ["NaN", "Infinity", "-Infinity", "1e999", "-1e999"])
def test_a_bad_field_does_not_break_the_next_broadcast(
    room_members: tuple[WebSocketTestSession, WebSocketTestSession, str], number: str
) -> None:
    """The sender gets a refusal, both sockets get the next chat and the room stays put."""
    host, guest, room_id = room_members
    commands = (
        '{"action":%s}',
        '{"action":"create","user_id":%s}',
        '{"action":"create","max_participants":%s}',
        '{"action":"create","visibility":%s}',
        '{"action":"create","display_name":%s}',
        '{"action":"join","user_id":%s}',
        '{"action":"join","display_name":%s,"room_id":"unused"}',
        '{"action":"join","room_id":%s}',
        '{"action":"join","code":%s}',
        '{"action":"start","lead_seconds":%s}',
        '{"action":"evs_update","evs_score":%s}',
        '{"action":"share","share":%s}',
        '{"action":"self_report_share","share":%s}',
        '{"action":"feeling","calm":%s}',
        '{"action":"feeling","alert":%s}',
        '{"action":"adapt","protocol_id":%s}',
        '{"action":"adapt","lead_seconds":%s,"intensity":1.2}',
        '{"action":"adapt","intensity":%s}',
        '{"action":"chat","text":%s}',
        '{"action":"chat","text":{"message":[%s]}}',
        '{"action":"create","protocol_id":%s}',
        '{"action":"create","protocol_id":[%s]}',
        '{"action":"share","share":[%s]}',
        '{"action":"ping","t0":%s}',
    )
    for index, command in enumerate(commands):
        host.send_text(command % number)
        answer = host.receive_json()
        if '"ping"' in command:
            assert answer["type"] == "pong" and answer["t0"] is None
        else:
            assert answer["type"] == "error" and answer["msg"], command
        text = f"{index} still hears {number}"
        host.send_json({"action": "chat", "text": text})
        sent = host.receive_json()
        assert sent["type"] == "chat" and sent["text"] == text
        assert guest.receive_json() == sent
    host.send_json({"action": "share", "share": "none"})
    assert host.receive_json() == {"type": "share_set", "share": "none"}
    host.send_json({"action": "ping", "t0": 10**400})
    assert host.receive_json()["t0"] is None
    host.send_json({"action": "ping", "t0": 42})
    assert host.receive_json()["t0"] == 42
    guest.send_json({"action": "status"})
    status = guest.receive_json()
    assert status["room_id"] == room_id
    assert status["protocol_id"] == "calm"
    assert len(status["participants"]) == 2


def test_a_room_with_an_old_numeric_protocol_can_still_start(
    room_members: tuple[WebSocketTestSession, WebSocketTestSession, str],
) -> None:
    """An earlier socket could save a non-text protocol and strand later readers."""
    host, guest, room_id = room_members
    with get_session() as db:
        row = (
            db.query(GenericStore)
            .filter_by(engine="group", entity_type="room", entity_id=room_id)
            .one()
        )
        saved = field_seal.unseal(row.data_json)
        legacy = json.loads(saved)
        assert legacy["protocol_id"] == "calm"
        legacy["protocol_id"] = float("inf")
        row.data_json = json.dumps(legacy)
        db.commit()
    guest.send_json({"action": "status"})
    answer = guest.receive_json()
    assert answer["room_id"] == room_id and answer["protocol_id"] is None
    host.send_json({"action": "start"})
    started = host.receive_json()
    assert started["type"] == "session_started" and started["protocol_id"] is None
    assert guest.receive_json() == started
    host.send_json({"action": "adapt", "protocol_id": "focus"})
    adapted = host.receive_json()
    assert adapted["type"] == "session_adapted" and adapted["protocol_id"] == "focus"
    assert guest.receive_json() == adapted
