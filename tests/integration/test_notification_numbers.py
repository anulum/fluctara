# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Finite values across notification transports
"""Exercise metadata in the database, both HTTP versions and a subscribed socket."""

from __future__ import annotations

import json
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from fluctara.db.engine import get_session
from fluctara.db.models import Notification
from fluctara.notifications.orm_store import ORMNotificationStore
from fluctara.platform.auth import create_token, get_auth_secret
from fluctara.ws import backplane
from fluctara.ws.client_mailbox import encode_frame
from tests.ws_backplane_delivery_support import envelope, inbox, receive_through, worker
from tests.ws_backplane_discard_support import observe, received

REFUSAL = "Notification metadata must contain only finite numbers"


def test_invalid_context_never_reaches_a_subscription_or_a_later_list(client: TestClient) -> None:
    """Use the same account across three sources of stored metadata and a fresh connection."""
    account = str(uuid4())
    token = create_token(account, get_auth_secret())
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    address = f"/ws/notifications?token={token}"
    with client.websocket_connect(address) as socket:
        socket.send_json({"action": "subscribe", "user_id": account})
        assert socket.receive_json()["unread_count"] == 0
        for number in ("NaN", "Infinity", "-Infinity", "1e999", "-1e999"):
            metadata = '{"items":[{"value":' + number + "}]}"
            socket.send_text('{"action":"send","context":' + metadata + "}")
            assert socket.receive_json() == {"type": "error", "msg": REFUSAL}
            for path, prefix in (
                ("v1", '{"template_id":"system_alert","context":'),
                ("v3", '{"title":"Test","body":"Example","metadata":'),
            ):
                reply = client.post(
                    f"/api/{path}/notifications/send",
                    content=prefix + metadata + "}",
                    headers=headers,
                )
                assert reply.status_code == 422
                assert reply.json() == {"detail": REFUSAL}

        valid = {"items": [{"value": 3.5, "label": "NaN"}, {"value": -0.0, "label": "Infinity"}]}
        socket.send_json({"action": "send", "context": valid})
        sent = socket.receive_json()
        assert sent["type"] == "notification"
        assert sent["data"]["metadata"] == valid
        assert socket.receive_json()["type"] == "sent"

    with client.websocket_connect(address) as reopened:
        reopened.send_json({"action": "list"})
        (item,) = reopened.receive_json()["items"]
        assert item["metadata"] == valid


def test_a_reading_needs_consent_before_its_value_is_checked(client: TestClient) -> None:
    """The sender must see the same missing choice on both HTTP routes and the socket."""
    token = create_token(str(uuid4()), get_auth_secret())
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    metadata = '{"vitals":[{"Pulse":1e999}]}'
    expected = {
        "code": "privacy_choice_required",
        "purpose": "PUR-BIOMETRIC",
        "reason": "missing_grant",
    }
    for path, prefix in (
        ("v1", '{"template_id":"system_alert","context":'),
        ("v3", '{"title":"Test","body":"Example","metadata":'),
    ):
        reply = client.post(
            f"/api/{path}/notifications/send",
            content=prefix + metadata + "}",
            headers=headers,
        )
        assert reply.status_code == 403
        detail = reply.json()["detail"]
        assert {key: detail[key] for key in expected} == expected
    with client.websocket_connect(f"/ws/notifications?token={token}") as socket:
        socket.send_text('{"action":"send","context":' + metadata + "}")
        assert socket.receive_json() == {"type": "error", **expected}
        socket.send_json({"action": "list"})
        assert socket.receive_json()["items"] == []


@pytest.mark.parametrize("version", ["v1", "v3"])
def test_a_finite_http_reading_survives_a_socket_round_trip(
    client: TestClient, version: str
) -> None:
    """Keep numbers at the edge of the float range and text that resembles a number."""
    token = create_token(str(uuid4()), get_auth_secret())
    metadata = {"items": [1.0e308, "Infinity", -0.125]}
    payload = (
        {"template_id": "system_alert", "context": metadata}
        if version == "v1"
        else {"title": "Example", "body": "Reading", "metadata": metadata}
    )
    reply = client.post(
        f"/api/{version}/notifications/send",
        json=payload,
        headers={"Authorization": f"Bearer {token}"},
    )
    assert reply.status_code == 200
    with client.websocket_connect(f"/ws/notifications?token={token}") as socket:
        socket.send_json({"action": "list"})
        (item,) = socket.receive_json()["items"]
        assert item["metadata"] == metadata


def test_old_metadata_keeps_its_keys_without_rewriting_the_record(client: TestClient) -> None:
    """An earlier writer could store non-finite numbers among valid readings and text."""
    account = str(uuid4())
    token = create_token(account, get_auth_secret())
    answer = client.post(
        "/api/v3/notifications/send",
        json={"title": "History", "body": "Example"},
        headers={"Authorization": f"Bearer {token}"},
    )
    assert answer.status_code == 200
    legacy = '{"items":[1.5,NaN,Infinity,-Infinity,1e999,"NaN",{"label":"kept"}]}'
    with get_session() as db:
        row = db.query(Notification).filter_by(user_id=account).one()
        row.metadata_json = legacy
        db.commit()
    with client.websocket_connect(f"/ws/notifications?token={token}") as socket:
        socket.send_json({"action": "list"})
        (item,) = socket.receive_json()["items"]
        assert item["metadata"] == {
            "items": [1.5, None, None, None, None, "NaN", {"label": "kept"}]
        }
    with get_session() as db:
        assert db.query(Notification).filter_by(user_id=account).one().metadata_json == legacy
        with pytest.raises(ValueError):
            ORMNotificationStore(db).send(account, "Invalid", metadata={"nested": [float("nan")]})
        assert len(ORMNotificationStore(db).list_for_user(account)) == 1


async def test_only_finite_envelopes_cross_redis(tmp_path: Path) -> None:
    """Observe both directions and follow each refusal with a distinct valid frame."""
    channel = backplane.CHANNEL
    valid = {"type": "notification", "value": [3.25, "NaN"]}
    invalid = {"type": "notification", "value": [float("inf")]}
    assert encode_frame(valid) == '{"type":"notification","value":[3.25,"NaN"]}'
    with pytest.raises(ValueError):
        encode_frame(invalid)
    async with worker(tmp_path) as (app, publisher), inbox(app) as user:
        async with observe(publisher, channel) as listener:
            await backplane.publish("user", "5", invalid)
            await backplane.publish("user", "5", valid)
            assert (await received(listener, channel))["payload"] == valid

        previous = json.dumps(envelope("user", "5", {"value": "replace"}))
        for number in ("NaN", "1e999"):
            await publisher.publish(channel, previous.replace('"replace"', number))
        await publisher.publish(channel, json.dumps(envelope("user", "5", valid)))
        assert await receive_through(user, valid) == [valid]
