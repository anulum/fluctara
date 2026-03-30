# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Notifications
"""WebSocket endpoint for real-time notification delivery."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from fluctara.notifications.engine import NotificationEngine
from fluctara.ws.auth import authenticate_ws

router = APIRouter()

_engine: NotificationEngine | None = None
_subscribers: dict[str, set[WebSocket]] = {}


def _lazy_engine() -> NotificationEngine:
    global _engine
    if _engine is None:
        _engine = NotificationEngine()
    return _engine


async def broadcast_to_user(user_id: str, payload: dict[str, Any]) -> int:
    """Push a payload to all WebSocket connections for a user. Returns send count."""
    sockets = _subscribers.get(user_id, set())
    dead: list[WebSocket] = []
    sent = 0
    for ws in sockets:
        try:
            await ws.send_json(payload)
            sent += 1
        except Exception:
            dead.append(ws)
    for ws in dead:
        sockets.discard(ws)
    return sent


@router.websocket("/ws/notifications")
async def notifications_stream(ws: WebSocket) -> None:
    auth_user_id = await authenticate_ws(ws)
    if auth_user_id is None:
        return
    engine = _lazy_engine()
    user_id: str | None = auth_user_id

    try:
        while True:
            msg = await ws.receive_json()
            action = msg.get("action")

            if action == "subscribe":
                uid = msg.get("user_id")
                if not uid:
                    await ws.send_json({"type": "error", "msg": "user_id required"})
                    continue
                if user_id and user_id in _subscribers:
                    _subscribers[user_id].discard(ws)
                user_id = uid
                _subscribers.setdefault(user_id, set()).add(ws)
                unread = engine.unread_count(user_id)
                await ws.send_json(
                    {
                        "type": "subscribed",
                        "user_id": user_id,
                        "unread_count": unread,
                    }
                )

            elif action == "list":
                if not user_id:
                    await ws.send_json({"type": "error", "msg": "not subscribed"})
                    continue
                limit = msg.get("limit", 50)
                status = msg.get("status")
                items = engine.list_notifications(user_id, limit=limit, status=status)
                await ws.send_json({"type": "notifications", "items": items})

            elif action == "send":
                if not user_id:
                    await ws.send_json({"type": "error", "msg": "not subscribed"})
                    continue
                target = msg.get("target_user_id", user_id)
                template_id = msg.get("template_id", "system_alert")
                context = msg.get("context", {})
                notif = engine.send(target, template_id, context)
                payload = {"type": "notification", "data": asdict(notif)}
                await broadcast_to_user(target, payload)
                await ws.send_json({"type": "sent", "notification_id": notif.notification_id})

            elif action == "mark_read":
                nid = msg.get("notification_id")
                if not nid:
                    await ws.send_json({"type": "error", "msg": "notification_id required"})
                    continue
                ok = engine.mark_read(nid)
                await ws.send_json({"type": "marked_read", "ok": ok})

            elif action == "mark_all_read":
                if not user_id:
                    await ws.send_json({"type": "error", "msg": "not subscribed"})
                    continue
                count = engine.mark_all_read(user_id)
                await ws.send_json({"type": "all_read", "count": count})

            elif action == "dismiss":
                nid = msg.get("notification_id")
                if not nid:
                    await ws.send_json({"type": "error", "msg": "notification_id required"})
                    continue
                ok = engine.dismiss(nid)
                await ws.send_json({"type": "dismissed", "ok": ok})

            elif action == "stats":
                if not user_id:
                    await ws.send_json({"type": "error", "msg": "not subscribed"})
                    continue
                stats = engine.user_stats(user_id)
                await ws.send_json({"type": "stats", **stats})

            elif action == "evaluate_rules":
                if not user_id:
                    await ws.send_json({"type": "error", "msg": "not subscribed"})
                    continue
                metrics = msg.get("metrics", {})
                fired = engine.evaluate_rules(user_id, metrics)
                for notif in fired:
                    await broadcast_to_user(
                        user_id,
                        {
                            "type": "notification",
                            "data": asdict(notif),
                        },
                    )
                await ws.send_json(
                    {
                        "type": "rules_evaluated",
                        "fired_count": len(fired),
                    }
                )

            else:
                await ws.send_json({"type": "error", "msg": f"unknown action: {action}"})

    except WebSocketDisconnect:
        pass
    finally:
        if user_id and user_id in _subscribers:
            _subscribers[user_id].discard(ws)
            if not _subscribers[user_id]:
                del _subscribers[user_id]
