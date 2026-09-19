# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test durable WS notifications
"""Real WebSocket/database tests for durable notification state."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pytest
from fastapi import WebSocket
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fluctara.db import engine as engine_mod
from fluctara.platform import user_store_provider as provider
from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.ws import notifications as ws_notifications


@pytest.fixture
def durable_ws_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Create a WebSocket-capable client backed by isolated ORM and auth stores."""
    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    app_db = tmp_path / "app.db"
    auth_db = tmp_path / "auth.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(app_db))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    provider.reset_user_store()
    ws_notifications._engine = None
    ws_notifications._subscribers.clear()
    engine_mod.init_db(f"sqlite:///{app_db}")
    try:
        yield TestClient(create_app())
    finally:
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_factory
        provider.reset_user_store()
        ws_notifications._engine = None
        ws_notifications._subscribers.clear()


def _ws_url(user_id: str) -> str:
    token = create_token(user_id, _AUTH_SECRET)
    return f"/ws/notifications?token={token}"


class _DeadSocket:
    async def send_json(self, payload: dict[str, Any]) -> None:
        """Raise like a disconnected WebSocket send."""
        raise RuntimeError(f"dead socket: {payload['type']}")


def test_ws_notifications_reject_missing_auth(durable_ws_client: TestClient) -> None:
    """The notification WebSocket closes unauthenticated upgrades."""
    with (
        pytest.raises(WebSocketDisconnect),
        durable_ws_client.websocket_connect("/ws/notifications"),
    ):
        pass


def test_broadcast_to_user_removes_dead_subscribers() -> None:
    """Broadcast cleanup removes sockets that fail during send."""
    ws_notifications._subscribers["dead_user"] = {cast(WebSocket, _DeadSocket())}

    sent = asyncio.run(ws_notifications.broadcast_to_user("dead_user", {"type": "notification"}))

    assert sent == 0
    assert ws_notifications._subscribers["dead_user"] == set()


def test_outbound_notification_closes_socket_after_verified_email_change(
    durable_ws_client: TestClient,
) -> None:
    """A push cannot deliver private data after an account identity transition."""
    user = provider.get_user_store().create_user("old@example.test", "Owner", "valid-password")
    with durable_ws_client.websocket_connect(_ws_url(user.id)) as ws:
        ws.send_json({"action": "subscribe", "user_id": user.id})
        assert ws.receive_json()["type"] == "subscribed"
        proof = provider.get_user_store().request_email_change(user.id, "new@example.test")
        assert proof is not None
        assert provider.get_user_store().confirm_email_change(user.id, proof.new_email, proof.token)
        sent = asyncio.run(
            ws_notifications._local_broadcast_to_user(user.id, {"type": "private-event"})
        )
        assert sent == 0
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
        assert closed.value.code == 1008


def test_ws_notification_send_list_and_mark_read_are_durable(
    durable_ws_client: TestClient,
) -> None:
    """WebSocket-created notifications persist outside in-memory WS state."""
    with durable_ws_client.websocket_connect(_ws_url("ws_user")) as ws:
        ws.send_json({"action": "subscribe", "user_id": "ws_user"})
        assert ws.receive_json()["type"] == "subscribed"
        ws.send_json(
            {
                "action": "send",
                "template_id": "system_alert",
                "context": {"alert_title": "Durable WS", "alert_body": "Persist me"},
            }
        )
        broadcast = ws.receive_json()
        confirmation = ws.receive_json()

    assert broadcast["type"] == "notification"
    notification_id = confirmation["notification_id"]
    assert broadcast["data"]["notification_id"] == notification_id
    assert broadcast["data"]["title"] == "Durable WS"

    ws_notifications._engine = None
    with durable_ws_client.websocket_connect(_ws_url("ws_user")) as ws:
        ws.send_json({"action": "list"})
        listed = ws.receive_json()
        ws.send_json({"action": "mark_read", "notification_id": notification_id})
        marked = ws.receive_json()
        ws.send_json({"action": "stats"})
        stats = ws.receive_json()

    assert listed["type"] == "notifications"
    assert [item["notification_id"] for item in listed["items"]] == [notification_id]
    assert marked == {"type": "marked_read", "ok": True}
    assert stats["read"] == 1
    assert stats["unread"] == 0


def test_ws_subscribe_same_user_refreshes_subscription(
    durable_ws_client: TestClient,
) -> None:
    """Re-subscribing the same authenticated user refreshes the subscriber set."""
    with durable_ws_client.websocket_connect(_ws_url("ws_user")) as ws:
        ws.send_json({"action": "subscribe", "user_id": "ws_user"})
        first = ws.receive_json()
        ws.send_json({"action": "subscribe", "user_id": "ws_user"})
        second = ws.receive_json()

    assert first["type"] == "subscribed"
    assert second["type"] == "subscribed"


def test_ws_disconnect_keeps_other_user_subscription(
    durable_ws_client: TestClient,
) -> None:
    """Disconnect cleanup preserves another socket for the same user."""
    with durable_ws_client.websocket_connect(_ws_url("shared_user")) as first:
        first.send_json({"action": "subscribe", "user_id": "shared_user"})
        assert first.receive_json()["type"] == "subscribed"
        with durable_ws_client.websocket_connect(_ws_url("shared_user")) as second:
            second.send_json({"action": "subscribe", "user_id": "shared_user"})
            assert second.receive_json()["type"] == "subscribed"

        first.send_json({"action": "stats"})
        assert first.receive_json()["type"] == "stats"


def test_ws_send_rejects_cross_user_target(durable_ws_client: TestClient) -> None:
    """A client cannot create notifications for a different target user."""
    with durable_ws_client.websocket_connect(_ws_url("owner")) as ws:
        ws.send_json(
            {
                "action": "send",
                "target_user_id": "other",
                "template_id": "system_alert",
            }
        )
        response = ws.receive_json()

    assert response == {"type": "error", "msg": "forbidden target_user_id"}


def test_ws_send_applies_durable_preferences(durable_ws_client: TestClient) -> None:
    """WebSocket sends honor durable notification preferences."""
    token = create_token("pref_user", _AUTH_SECRET)
    durable_ws_client.headers["Authorization"] = f"Bearer {token}"
    response = durable_ws_client.put(
        "/api/v1/notifications/preferences",
        json={"enabled_channels": ["in_app"], "muted_categories": ["system"]},
    )
    assert response.status_code == 200, response.text

    with durable_ws_client.websocket_connect(_ws_url("pref_user")) as ws:
        ws.send_json({"action": "subscribe", "user_id": "pref_user"})
        ws.receive_json()
        ws.send_json(
            {
                "action": "send",
                "template_id": "system_alert",
                "context": {"alert_title": "Muted", "alert_body": "No channel"},
            }
        )
        notification = ws.receive_json()
        ws.receive_json()

    assert notification["data"]["channels"] == []


def test_ws_evaluate_rules_persists_and_broadcasts_fired_alert(
    durable_ws_client: TestClient,
) -> None:
    """WebSocket rule evaluation uses durable rules and notification storage."""
    token = create_token("rule_user", _AUTH_SECRET)
    durable_ws_client.headers["Authorization"] = f"Bearer {token}"
    prefs = durable_ws_client.put(
        "/api/v1/notifications/preferences",
        json={"enabled_channels": ["in_app"], "muted_categories": ["digest"]},
    )
    assert prefs.status_code == 200, prefs.text
    created = durable_ws_client.post(
        "/api/v1/notifications/rules",
        json={
            "name": "Score high",
            "conditions": [{"metric": "score", "operator": "gt", "threshold": 10}],
            "template_id": "evs_milestone",
            "channels": ["in_app"],
        },
    )
    assert created.status_code == 200, created.text

    with durable_ws_client.websocket_connect(_ws_url("rule_user")) as ws:
        ws.send_json({"action": "subscribe", "user_id": "rule_user"})
        ws.receive_json()
        ws.send_json({"action": "evaluate_rules", "metrics": {"score": 11, "skip": "bad"}})
        notification = ws.receive_json()
        evaluated = ws.receive_json()

    assert notification["type"] == "notification"
    assert notification["data"]["template_id"] == "evs_milestone"
    assert evaluated == {"type": "rules_evaluated", "fired_count": 1}


def test_ws_evaluate_rules_without_preferences_keeps_rule_channels(
    durable_ws_client: TestClient,
) -> None:
    """Rule evaluation also works when no durable preferences row exists."""
    token = create_token("plain_rule_user", _AUTH_SECRET)
    durable_ws_client.headers["Authorization"] = f"Bearer {token}"
    created = durable_ws_client.post(
        "/api/v1/notifications/rules",
        json={
            "name": "Plain score",
            "conditions": [{"metric": "score", "operator": "gt", "threshold": 3}],
            "template_id": "evs_milestone",
            "channels": ["in_app"],
        },
    )
    assert created.status_code == 200, created.text

    with durable_ws_client.websocket_connect(_ws_url("plain_rule_user")) as ws:
        ws.send_json({"action": "subscribe", "user_id": "plain_rule_user"})
        ws.receive_json()
        ws.send_json({"action": "evaluate_rules", "metrics": {"score": 4}})
        notification = ws.receive_json()
        evaluated = ws.receive_json()

    assert notification["data"]["channels"] == ["in_app"]
    assert evaluated == {"type": "rules_evaluated", "fired_count": 1}


def test_ws_notification_mutations_are_owner_scoped(
    durable_ws_client: TestClient,
) -> None:
    """A WebSocket user cannot mutate another user's durable notification."""
    with durable_ws_client.websocket_connect(_ws_url("owner")) as ws:
        ws.send_json({"action": "subscribe", "user_id": "owner"})
        assert ws.receive_json()["type"] == "subscribed"
        ws.send_json(
            {
                "action": "send",
                "template_id": "system_alert",
                "context": {"alert_title": "Private", "alert_body": "Owner only"},
            }
        )
        notification_id = ws.receive_json()["data"]["notification_id"]
        ws.receive_json()

    with durable_ws_client.websocket_connect(_ws_url("other")) as ws:
        ws.send_json({"action": "mark_read", "notification_id": notification_id})
        marked = ws.receive_json()
        ws.send_json({"action": "dismiss", "notification_id": notification_id})
        dismissed = ws.receive_json()

    assert marked == {"type": "marked_read", "ok": False}
    assert dismissed == {"type": "dismissed", "ok": False}

    with durable_ws_client.websocket_connect(_ws_url("owner")) as ws:
        ws.send_json({"action": "stats"})
        owner_stats = ws.receive_json()

    assert owner_stats["unread"] == 1
