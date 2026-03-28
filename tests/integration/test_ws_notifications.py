# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available

from __future__ import annotations

from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_app = None


def _fresh_client():
    global _app
    if _app is None:
        _app = create_app()
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {create_token('test', _AUTH_SECRET)}"
    return c


def test_ws_notifications_subscribe():
    with _fresh_client().websocket_connect("/ws/notifications") as ws:
        ws.send_json({"action": "subscribe", "user_id": "u1"})
        resp = ws.receive_json()
        assert resp["type"] == "subscribed"
        assert resp["user_id"] == "u1"
        assert "unread_count" in resp


def test_ws_notifications_subscribe_requires_user_id():
    with _fresh_client().websocket_connect("/ws/notifications") as ws:
        ws.send_json({"action": "subscribe"})
        resp = ws.receive_json()
        assert resp["type"] == "error"


def test_ws_notifications_list_before_subscribe():
    with _fresh_client().websocket_connect("/ws/notifications") as ws:
        ws.send_json({"action": "list"})
        resp = ws.receive_json()
        assert resp["type"] == "error"


def test_ws_notifications_send_and_list():
    with _fresh_client().websocket_connect("/ws/notifications") as ws:
        ws.send_json({"action": "subscribe", "user_id": "u2"})
        ws.receive_json()

        ws.send_json({
            "action": "send",
            "template_id": "system_alert",
            "context": {"alert_title": "Test", "alert_body": "Hello"},
        })
        # Receive broadcast notification
        notif = ws.receive_json()
        assert notif["type"] == "notification"
        assert notif["data"]["title"] == "Test"
        # Receive sent confirmation
        sent = ws.receive_json()
        assert sent["type"] == "sent"
        assert "notification_id" in sent

        ws.send_json({"action": "list"})
        resp = ws.receive_json()
        assert resp["type"] == "notifications"
        assert len(resp["items"]) >= 1


def test_ws_notifications_mark_read():
    with _fresh_client().websocket_connect("/ws/notifications") as ws:
        ws.send_json({"action": "subscribe", "user_id": "u3"})
        ws.receive_json()

        ws.send_json({
            "action": "send",
            "template_id": "system_alert",
            "context": {"alert_title": "X", "alert_body": "Y"},
        })
        notif = ws.receive_json()
        nid = notif["data"]["notification_id"]
        ws.receive_json()  # sent confirmation

        ws.send_json({"action": "mark_read", "notification_id": nid})
        resp = ws.receive_json()
        assert resp["type"] == "marked_read"
        assert resp["ok"] is True


def test_ws_notifications_mark_all_read():
    with _fresh_client().websocket_connect("/ws/notifications") as ws:
        ws.send_json({"action": "subscribe", "user_id": "u4"})
        ws.receive_json()

        ws.send_json({"action": "mark_all_read"})
        resp = ws.receive_json()
        assert resp["type"] == "all_read"
        assert isinstance(resp["count"], int)


def test_ws_notifications_dismiss():
    with _fresh_client().websocket_connect("/ws/notifications") as ws:
        ws.send_json({"action": "subscribe", "user_id": "u5"})
        ws.receive_json()

        ws.send_json({
            "action": "send",
            "template_id": "session_complete",
            "context": {"protocol": "alpha", "duration_min": 10},
        })
        notif = ws.receive_json()
        nid = notif["data"]["notification_id"]
        ws.receive_json()

        ws.send_json({"action": "dismiss", "notification_id": nid})
        resp = ws.receive_json()
        assert resp["type"] == "dismissed"
        assert resp["ok"] is True


def test_ws_notifications_stats():
    with _fresh_client().websocket_connect("/ws/notifications") as ws:
        ws.send_json({"action": "subscribe", "user_id": "u6"})
        ws.receive_json()

        ws.send_json({"action": "stats"})
        resp = ws.receive_json()
        assert resp["type"] == "stats"
        assert "total" in resp


def test_ws_notifications_unknown_action():
    with _fresh_client().websocket_connect("/ws/notifications") as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
