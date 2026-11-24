# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Ws Notifications

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from fluctara.platform.auth import create_token
from fluctara.server import _AUTH_SECRET, create_app

_app = None
_token = None


def _ws_url(path: str) -> str:
    global _token
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    return f"{path}?token={_token}"


def _fresh_client() -> TestClient:
    global _app, _token
    if _app is None:
        _app = create_app()
    if _token is None:
        _token = create_token("test", _AUTH_SECRET)
    c = TestClient(_app)
    c.headers["Authorization"] = f"Bearer {_token}"
    return c


def test_ws_notifications_subscribe() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/notifications")) as ws:
        ws.send_json({"action": "subscribe", "user_id": "test"})
        resp = ws.receive_json()
        assert resp["type"] == "subscribed"
        assert resp["user_id"] == "test"
        assert "unread_count" in resp


def test_ws_notifications_subscribe_requires_user_id() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/notifications")) as ws:
        ws.send_json({"action": "subscribe"})
        resp = ws.receive_json()
        assert resp["type"] == "error"


def test_ws_notifications_list_without_subscribe() -> None:
    """Auth sets user_id, so list works without explicit subscribe."""
    with _fresh_client().websocket_connect(_ws_url("/ws/notifications")) as ws:
        ws.send_json({"action": "list"})
        resp = ws.receive_json()
        assert resp["type"] == "notifications"


def test_ws_notifications_send_and_list() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/notifications")) as ws:
        ws.send_json({"action": "subscribe", "user_id": "test"})
        ws.receive_json()

        ws.send_json(
            {
                "action": "send",
                "template_id": "system_alert",
                "context": {"alert_title": "Test", "alert_body": "Hello"},
            }
        )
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


def test_ws_notifications_mark_read() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/notifications")) as ws:
        ws.send_json({"action": "subscribe", "user_id": "test"})
        ws.receive_json()

        ws.send_json(
            {
                "action": "send",
                "template_id": "system_alert",
                "context": {"alert_title": "X", "alert_body": "Y"},
            }
        )
        notif = ws.receive_json()
        nid = notif["data"]["notification_id"]
        ws.receive_json()  # sent confirmation

        ws.send_json({"action": "mark_read", "notification_id": nid})
        resp = ws.receive_json()
        assert resp["type"] == "marked_read"
        assert resp["ok"] is True


def test_ws_notifications_mark_all_read() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/notifications")) as ws:
        ws.send_json({"action": "subscribe", "user_id": "test"})
        ws.receive_json()

        ws.send_json({"action": "mark_all_read"})
        resp = ws.receive_json()
        assert resp["type"] == "all_read"
        assert isinstance(resp["count"], int)


def test_ws_notifications_dismiss() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/notifications")) as ws:
        ws.send_json({"action": "subscribe", "user_id": "test"})
        ws.receive_json()

        ws.send_json(
            {
                "action": "send",
                "template_id": "session_complete",
                "context": {"protocol": "alpha", "duration_min": 10},
            }
        )
        notif = ws.receive_json()
        nid = notif["data"]["notification_id"]
        ws.receive_json()

        ws.send_json({"action": "dismiss", "notification_id": nid})
        resp = ws.receive_json()
        assert resp["type"] == "dismissed"
        assert resp["ok"] is True


def test_ws_notifications_stats() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/notifications")) as ws:
        ws.send_json({"action": "subscribe", "user_id": "test"})
        ws.receive_json()

        ws.send_json({"action": "stats"})
        resp = ws.receive_json()
        assert resp["type"] == "stats"
        assert "total" in resp


def test_ws_notifications_unknown_action() -> None:
    with _fresh_client().websocket_connect(_ws_url("/ws/notifications")) as ws:
        ws.send_json({"action": "bogus"})
        resp = ws.receive_json()
        assert resp["type"] == "error"


# ---------------------------------------------------------------------------
# guard paths relocated from the dissolved test_ws_coverage.py bucket — the
# only cover of the forbidden-user and missing-notification_id error branches
# (ws/notifications.py:71-72, 111-112, 123-124).
# ---------------------------------------------------------------------------


def test_ws_notifications_subscribe_rejects_different_user() -> None:
    """A socket cannot subscribe to a different authenticated user ID."""
    with _fresh_client().websocket_connect(_ws_url("/ws/notifications")) as ws:
        ws.send_json({"action": "subscribe", "user_id": "first_user"})
        resp = ws.receive_json()
        assert resp == {"type": "error", "msg": "forbidden user_id"}


def test_ws_notifications_mark_read_requires_notification_id() -> None:
    """mark_read without a notification_id is a client error."""
    with _fresh_client().websocket_connect(_ws_url("/ws/notifications")) as ws:
        ws.send_json({"action": "mark_read"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert "notification_id" in resp["msg"]


def test_ws_notifications_dismiss_requires_notification_id() -> None:
    """dismiss without a notification_id is a client error."""
    with _fresh_client().websocket_connect(_ws_url("/ws/notifications")) as ws:
        ws.send_json({"action": "dismiss"})
        resp = ws.receive_json()
        assert resp["type"] == "error"
        assert "notification_id" in resp["msg"]


@pytest.mark.parametrize("limit", ["5", None, True, 0, -1, 201, 2.5])
def test_ws_notifications_list_refuses_a_limit_off_1_to_200(limit: object) -> None:
    """A ``list.limit`` that is not an integer from 1 to 200 answers an error frame."""
    with _fresh_client().websocket_connect(_ws_url("/ws/notifications")) as ws:
        ws.send_json({"action": "list", "limit": limit})
        assert ws.receive_json() == {
            "type": "error",
            "msg": "list.limit must be an integer from 1 to 200",
        }
        ws.send_json({"action": "stats"})
        assert ws.receive_json()["type"] == "stats"


@pytest.mark.parametrize("status", [["unread"], {"x": 1}, 3])
def test_ws_notifications_list_refuses_a_status_that_is_not_text(status: object) -> None:
    """A ``list.status`` that is not a string answers an error frame; the socket stays open."""
    with _fresh_client().websocket_connect(_ws_url("/ws/notifications")) as ws:
        ws.send_json({"action": "list", "status": status})
        assert ws.receive_json() == {"type": "error", "msg": "list.status must be a string"}
        ws.send_json({"action": "stats"})
        assert ws.receive_json()["type"] == "stats"


def test_ws_notifications_list_takes_both_bounds() -> None:
    """``limit`` 1 and 200 answer notification lists with at most that many items."""
    with _fresh_client().websocket_connect(_ws_url("/ws/notifications")) as ws:
        for limit in (1, 200):
            ws.send_json({"action": "list", "limit": limit})
            frame = ws.receive_json()
            assert frame["type"] == "notifications"
            assert len(frame["items"]) <= limit


@pytest.mark.parametrize("frame", [[1, 2], "list", 3])
def test_ws_notifications_a_frame_that_is_not_an_object_is_refused(frame: object) -> None:
    """A frame that is not a JSON object answers an error frame and the socket stays open."""
    with _fresh_client().websocket_connect(_ws_url("/ws/notifications")) as ws:
        ws.send_json(frame)
        assert ws.receive_json() == {"type": "error", "msg": "message must be an object"}
        ws.send_json({"action": "stats"})
        assert ws.receive_json()["type"] == "stats"
