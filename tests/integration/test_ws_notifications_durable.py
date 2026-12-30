# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test durable WS notifications
"""Real WebSocket/database tests for durable notification state."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import ExitStack
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from fluctara.api.v1.privacy import reset_rights_store
from fluctara.db import engine as engine_mod
from fluctara.db.engine import sqlite_url_for_path
from fluctara.platform import user_store_provider as provider
from fluctara.platform.auth import create_token
from fluctara.privacy.registry import notice_version_for
from fluctara.server import _AUTH_SECRET, create_app
from fluctara.ws import notifications as ws_notifications
from fluctara.ws.auth import BIOMETRIC_CHOICE_REQUIRED, biometric_choice_required_frame


@pytest.fixture
def durable_ws_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """Create a WebSocket-capable client backed by isolated ORM, auth, and rights stores."""
    saved_engine = engine_mod._engine
    saved_factory = engine_mod._SessionLocal
    app_db = tmp_path / "app.db"
    auth_db = tmp_path / "auth.db"
    rights_db = tmp_path / "rights.db"
    monkeypatch.setenv("FLUCTARA_DB_PATH", str(app_db))
    monkeypatch.setenv("FLUCTARA_AUTH_DB_PATH", str(auth_db))
    monkeypatch.setenv("FLUCTARA_RIGHTS_DB_PATH", str(rights_db))
    provider.reset_user_store()
    reset_rights_store()
    ws_notifications._engine = None
    ws_notifications._subscribers.clear()
    engine_mod.init_db(sqlite_url_for_path(app_db))
    try:
        yield TestClient(create_app())
    finally:
        engine_mod._engine = saved_engine
        engine_mod._SessionLocal = saved_factory
        provider.reset_user_store()
        reset_rights_store()
        ws_notifications._engine = None
        ws_notifications._subscribers.clear()


def _ws_url(user_id: str) -> str:
    token = create_token(user_id, _AUTH_SECRET)
    return f"/ws/notifications?token={token}"


def test_ws_notifications_reject_missing_auth(durable_ws_client: TestClient) -> None:
    """The notification WebSocket closes unauthenticated upgrades."""
    with ExitStack() as stack, pytest.raises(WebSocketDisconnect) as rejected:
        stack.enter_context(durable_ws_client.websocket_connect("/ws/notifications"))
    assert rejected.value.code == 1008


def test_outbound_notification_closes_socket_after_verified_email_change(
    durable_ws_client: TestClient,
) -> None:
    """A push cannot deliver private data after an account identity transition."""
    store = provider.get_user_store()
    password = "valid-password"
    user = store.create_user("old@example.test", "Owner", password)
    with durable_ws_client.websocket_connect(_ws_url(user.id)) as stale:
        stale.send_json({"action": "subscribe", "user_id": user.id})
        assert stale.receive_json()["type"] == "subscribed"
        proof = store.request_email_change(user.id, "new@example.test")
        assert proof is not None
        assert store.confirm_email_change(user.id, proof.new_email, proof.token)

        login = durable_ws_client.post(
            "/api/v1/auth/login", json={"email": proof.new_email, "password": password}
        )
        assert login.status_code == 200, login.text
        fresh_token = login.json()["token"]
        with durable_ws_client.websocket_connect(f"/ws/notifications?token={fresh_token}") as fresh:
            fresh.send_json({"action": "subscribe", "user_id": user.id})
            assert fresh.receive_json()["type"] == "subscribed"
            fresh.send_json(
                {
                    "action": "send",
                    "template_id": "system_alert",
                    "context": {"alert_title": "Account notice", "alert_body": "For this session"},
                }
            )
            notification = fresh.receive_json()
            sent = fresh.receive_json()
            assert notification["type"] == "notification"
            assert sent["type"] == "sent"
            assert notification["data"]["notification_id"] == sent["notification_id"]
            with pytest.raises(WebSocketDisconnect) as closed:
                stale.receive_json()
            assert closed.value.code == 1008


@pytest.mark.parametrize("render_before_erasure", [False, True], ids=["cold", "populated"])
def test_ws_account_erasure_reports_removed_socket_notifications(
    durable_ws_client: TestClient, render_before_erasure: bool
) -> None:
    """The erasure receipt counts no socket copies, on a cold or a busy connection."""
    user = provider.get_user_store().create_user("ws-erase@example.test", "Owner", "valid-password")
    token = create_token(user.id, _AUTH_SECRET)
    if render_before_erasure:
        with durable_ws_client.websocket_connect(_ws_url(user.id)) as socket:
            socket.send_json({"action": "subscribe", "user_id": user.id})
            assert socket.receive_json()["type"] == "subscribed"
            received: set[str] = set()
            for index in range(24):
                socket.send_json(
                    {
                        "action": "send",
                        "template_id": "device_disconnect",
                        "context": {"device_name": f"Pad {index}"},
                    }
                )
                pushed = socket.receive_json()
                sent = socket.receive_json()
                assert pushed["type"] == "notification"
                assert sent["type"] == "sent"
                assert pushed["data"]["notification_id"] == sent["notification_id"]
                received.add(sent["notification_id"])
            assert len(received) == 24
            socket.send_json({"action": "list"})
            inbox = socket.receive_json()["items"]
            assert len(inbox) == 24
            assert {item["notification_id"] for item in inbox} == received
            assert _socket_engine_metadata(user.id) == []

    erased = durable_ws_client.delete(
        "/api/v1/privacy/data?idempotency_key=erase-ws-notification-account",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert erased.status_code == 200, erased.text
    receipt = erased.json()["receipt"]
    assert receipt["status"] == "completed"
    memory = next(
        component
        for component in receipt["components"]
        if component["component_id"] == "CMP-COMPAT-MEMORY"
    )
    assert memory["record_count"] == 0

    with ExitStack() as stack, pytest.raises(WebSocketDisconnect) as rejected:
        stack.enter_context(durable_ws_client.websocket_connect(f"/ws/notifications?token={token}"))
    assert rejected.value.code == 1008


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


def _socket_engine_metadata(user_id: str) -> list[dict[str, Any]]:
    """Return the metadata of ``user_id``'s notifications held in the socket's memory."""
    engine = ws_notifications._engine
    assert engine is not None
    return [item["metadata"] for item in engine.list_notifications(user_id)]


def _grant_biometric_via_http(client: TestClient, user_id: str) -> None:
    """Grant ``PUR-BIOMETRIC`` through the public consent route."""
    token = create_token(user_id, _AUTH_SECRET)
    resp = client.post(
        "/api/v1/privacy/consent",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "purpose": "PUR-BIOMETRIC",
            "granted": True,
            "notice_version": notice_version_for("PUR-BIOMETRIC"),
        },
    )
    assert resp.status_code == 200, resp.text


def test_ws_send_with_biometric_context_needs_choice_and_leaves_with_it(
    durable_ws_client: TestClient,
) -> None:
    """Biometric ``send.context`` keys need ``PUR-BIOMETRIC`` and leave on withdrawal."""
    user_id = "ws_bio_send"
    token = create_token(user_id, _AUTH_SECRET)
    headers = {"Authorization": f"Bearer {token}"}
    nested_context = {"alert_title": "Check-in", "vitals": [{"Pulse": 61}]}
    plain_context = {"alert_title": "Plain", "alert_body": "Calm"}

    with durable_ws_client.websocket_connect(_ws_url(user_id)) as ws:
        ws.send_json({"action": "subscribe", "user_id": user_id})
        assert ws.receive_json()["type"] == "subscribed"

        ws.send_json({"action": "send", "template_id": "system_alert", "context": nested_context})
        assert ws.receive_json() == BIOMETRIC_CHOICE_REQUIRED

        ws.send_json({"action": "send", "template_id": "system_alert", "context": plain_context})
        assert ws.receive_json()["type"] == "notification"
        assert ws.receive_json()["type"] == "sent"

        ws.send_json({"action": "list"})
        listed = ws.receive_json()
        assert [item["metadata"] for item in listed["items"]] == [plain_context]

        _grant_biometric_via_http(durable_ws_client, user_id)
        ws.send_json({"action": "send", "template_id": "system_alert", "context": nested_context})
        broadcast = ws.receive_json()
        sent = ws.receive_json()
        assert broadcast["type"] == "notification"
        assert sent["type"] == "sent"

    withdrawn = durable_ws_client.post(
        "/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC",
        headers=headers,
    )
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json() == {"withdrawn": True}

    kept = durable_ws_client.get("/api/v1/notifications", headers=headers).json()["notifications"]
    assert [item["metadata"] for item in kept] == [plain_context]
    assert _socket_engine_metadata(user_id) == []

    with durable_ws_client.websocket_connect(_ws_url(user_id)) as ws:
        ws.send_json({"action": "send", "template_id": "system_alert", "context": nested_context})
        refused_send = ws.receive_json()
        assert refused_send == biometric_choice_required_frame("withdrawn")
        assert refused_send["reason"] == "withdrawn"


@pytest.mark.parametrize("metric", ["hrv_rmssd", "HRV_RMSSD", "Heart_Rate"])
def test_ws_evaluate_rules_with_biometric_metric_needs_choice_and_leaves_with_it(
    durable_ws_client: TestClient, metric: str
) -> None:
    """Biometric ``evaluate_rules`` metrics need ``PUR-BIOMETRIC`` and leave on withdrawal."""
    user_id = f"ws_bio_rule_{metric.lower()}"
    token = create_token(user_id, _AUTH_SECRET)
    headers = {"Authorization": f"Bearer {token}"}

    for name, field in (("Bio rule", metric), ("Plain rule", "streak_days")):
        created = durable_ws_client.post(
            "/api/v1/notifications/rules",
            headers=headers,
            json={
                "name": name,
                "conditions": [{"metric": field, "operator": "gt", "threshold": 0}],
                "template_id": "evs_milestone",
                "channels": ["in_app"],
                "cooldown_seconds": 0,
            },
        )
        assert created.status_code == 200, created.text

    with durable_ws_client.websocket_connect(_ws_url(user_id)) as ws:
        ws.send_json({"action": "subscribe", "user_id": user_id})
        assert ws.receive_json()["type"] == "subscribed"

        ws.send_json({"action": "evaluate_rules", "metrics": {metric: 20}})
        assert ws.receive_json() == BIOMETRIC_CHOICE_REQUIRED

        ws.send_json({"action": "evaluate_rules", "metrics": {"streak_days": 3}})
        assert ws.receive_json()["type"] == "notification"
        assert ws.receive_json() == {"type": "rules_evaluated", "fired_count": 1}

        _grant_biometric_via_http(durable_ws_client, user_id)
        ws.send_json({"action": "evaluate_rules", "metrics": {metric: 20}})
        assert ws.receive_json()["type"] == "notification"
        assert ws.receive_json() == {"type": "rules_evaluated", "fired_count": 1}

    assert _socket_engine_metadata(user_id) == []
    withdrawn = durable_ws_client.post(
        "/api/v1/privacy/consent/withdraw/PUR-BIOMETRIC",
        headers=headers,
    )
    assert withdrawn.status_code == 200, withdrawn.text
    assert withdrawn.json() == {"withdrawn": True}

    kept = durable_ws_client.get("/api/v1/notifications", headers=headers).json()["notifications"]
    assert [item["metadata"] for item in kept] == [{"streak_days": 3.0}]
    assert _socket_engine_metadata(user_id) == []

    with durable_ws_client.websocket_connect(_ws_url(user_id)) as ws:
        ws.send_json({"action": "evaluate_rules", "metrics": {metric: 20}})
        refused_eval = ws.receive_json()
        assert refused_eval == biometric_choice_required_frame("withdrawn")
        assert refused_eval["reason"] == "withdrawn"


def test_ws_evaluate_rules_ignores_boolean_and_non_finite_metric_values(
    durable_ws_client: TestClient,
) -> None:
    """Booleans and non-finite numbers do not trigger alert rules over ``/ws/notifications``."""
    user_id = "ws_strict_metrics"
    token = create_token(user_id, _AUTH_SECRET)
    headers = {"Authorization": f"Bearer {token}"}
    created = durable_ws_client.post(
        "/api/v1/notifications/rules",
        headers=headers,
        json={
            "name": "Score positive",
            "conditions": [{"metric": "score", "operator": "gt", "threshold": 0}],
            "template_id": "evs_milestone",
            "channels": ["in_app"],
            "cooldown_seconds": 0,
        },
    )
    assert created.status_code == 200, created.text

    with durable_ws_client.websocket_connect(_ws_url(user_id)) as ws:
        ws.send_json({"action": "evaluate_rules", "metrics": {"score": True}})
        assert ws.receive_json() == {"type": "rules_evaluated", "fired_count": 0}
        ws.send_text('{"action": "evaluate_rules", "metrics": {"score": Infinity}}')
        assert ws.receive_json() == {"type": "rules_evaluated", "fired_count": 0}
        ws.send_json({"action": "evaluate_rules", "metrics": ["not-a-dict"]})
        assert ws.receive_json() == {"type": "rules_evaluated", "fired_count": 0}
