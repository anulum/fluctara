# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Notifications
"""WebSocket endpoint for real-time notification delivery."""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from fluctara.api.v1.deps import MAX_LIST_LIMIT
from fluctara.api.v1.privacy import biometric_choice_refusal_reason
from fluctara.db.engine import get_session
from fluctara.first_use import made_once
from fluctara.notifications.center import NotificationCenter
from fluctara.notifications.metadata_keys import nested_keys
from fluctara.notifications.orm_preferences import ORMNotificationPreferenceStore, apply_preferences
from fluctara.notifications.orm_rules import ORMNotificationRuleStore
from fluctara.notifications.orm_store import ORMNotificationStore
from fluctara.platform.orm_identity import ensure_orm_user
from fluctara.privacy.biometric_routes import is_biometric_name
from fluctara.ws import backplane
from fluctara.ws.auth import authenticate_ws, biometric_choice_required_frame

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

router = APIRouter()

_engine: NotificationCenter | None = None
_subscribers: dict[str, set[WebSocket]] = {}


@made_once
def _lazy_engine() -> NotificationCenter:
    """Return the process-wide notification center, creating it on first use."""
    global _engine
    if _engine is None:
        _engine = NotificationCenter()
    return _engine


def forget_socket_biometric_notifications(user_id: str, db: Session) -> int:
    """Drop ``user_id``'s in-memory socket notifications that carry body-reading context.

    The socket keeps every notification it renders, with the ``send`` context or the
    ``evaluate_rules`` metrics as metadata, in its process-wide :class:`NotificationCenter`.
    The database copies are deleted by
    :func:`fluctara.api.v1.notifications.forget_biometric_notifications`. This clears the copy in
    memory, matching keys at any depth with
    :func:`fluctara.privacy.biometric_routes.is_biometric_name`. Registered in
    :data:`fluctara.privacy.biometric_retention.BIOMETRIC_FORGETTERS`, so withdrawing
    ``PUR-BIOMETRIC`` or erasing an account calls it. Returns how many were dropped.
    """
    del db
    if _engine is None:
        return 0
    return _engine.forget_with_metadata_keys(user_id, is_biometric_name)


def erase_user_data(user_id: str) -> int:
    """Forget ``user_id``'s notifications, rules and preferences held in the socket's memory.

    Account erasure calls this through
    :data:`fluctara.privacy.compat_memory_erasure.COMPAT_MEMORY_ERASERS`, after
    :func:`forget_socket_biometric_notifications` has removed the biometric ones, so ordinary
    notifications the socket rendered do not outlive the account. Returns how many records went.
    """
    if _engine is None:
        return 0
    return _engine.erase_user(user_id)


async def _local_broadcast_to_user(user_id: str, payload: dict[str, Any]) -> int:
    """Push a payload to this worker's connections for a user; return send count."""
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


async def broadcast_to_user(user_id: str, payload: dict[str, Any]) -> int:
    """Push a payload to all WebSocket connections for a user.

    Returns the count sent from *this* worker's sockets; the Redis backplane
    relay (a no-op unless ``FLUCTARA_REDIS_URL`` is configured) additionally
    delivers to the user's connections on the other workers.
    """
    sent = await _local_broadcast_to_user(user_id, payload)
    await backplane.publish("user", user_id, payload)
    return sent


@router.websocket("/ws/notifications")
async def notifications_stream(ws: WebSocket) -> None:
    """Serve the caller's notification subscription, messages, statistics and rules.

    A frame that is not a JSON object, a ``list.limit`` that is not an integer from 1 to 200
    and a ``list.status`` that is not a string answer an error frame and keep the socket
    open (since 2026-11-24; before, they ended the socket, and ``limit: -1`` read every row).
    ``send`` (``context``) and ``evaluate_rules`` (``metrics``) inspect keys at any depth via
    :func:`fluctara.privacy.biometric_routes.is_biometric_name` and require the explicit
    ``PUR-BIOMETRIC`` choice; without it they answer
    :func:`~fluctara.ws.auth.biometric_choice_required_frame` with the gate's coded denial
    reason, store
    nothing, and keep the socket open (since 2026-11-24).
    """
    auth_user_id = await authenticate_ws(ws)
    if auth_user_id is None:
        return
    user_id = auth_user_id

    try:
        while True:
            msg = await ws.receive_json()
            if not isinstance(msg, dict):
                await ws.send_json({"type": "error", "msg": "message must be an object"})
                continue
            action = msg.get("action")

            if action == "subscribe":
                uid = msg.get("user_id")
                if not uid:
                    await ws.send_json({"type": "error", "msg": "user_id required"})
                    continue
                if uid != auth_user_id:
                    await ws.send_json({"type": "error", "msg": "forbidden user_id"})
                    continue
                if user_id and user_id in _subscribers:
                    _subscribers[user_id].discard(ws)
                user_id = uid
                _subscribers.setdefault(user_id, set()).add(ws)
                unread = _unread_count(user_id)
                await ws.send_json(
                    {
                        "type": "subscribed",
                        "user_id": user_id,
                        "unread_count": unread,
                    }
                )

            elif action == "list":
                limit = msg.get("limit", 50)
                status = msg.get("status")
                if (
                    isinstance(limit, bool)
                    or not isinstance(limit, int)
                    or not 1 <= limit <= MAX_LIST_LIMIT
                ):
                    await ws.send_json(
                        {
                            "type": "error",
                            "msg": f"list.limit must be an integer from 1 to {MAX_LIST_LIMIT}",
                        }
                    )
                    continue
                if status is not None and not isinstance(status, str):
                    await ws.send_json({"type": "error", "msg": "list.status must be a string"})
                    continue
                items = _list_notifications(user_id, limit=limit, status=status)
                await ws.send_json({"type": "notifications", "items": items})

            elif action == "send":
                target = msg.get("target_user_id", user_id)
                if target != auth_user_id:
                    await ws.send_json({"type": "error", "msg": "forbidden target_user_id"})
                    continue
                template_id = msg.get("template_id", "system_alert")
                context = msg.get("context", {})
                context_dict = context if isinstance(context, dict) else {}
                if any(is_biometric_name(key) for key in nested_keys(context_dict)):
                    send_refusal = biometric_choice_refusal_reason(auth_user_id)
                    if send_refusal is not None:
                        await ws.send_json(biometric_choice_required_frame(send_refusal))
                        continue
                notif = _send_notification(target, str(template_id), context_dict)
                payload = {"type": "notification", "data": notif}
                await broadcast_to_user(target, payload)
                await ws.send_json({"type": "sent", "notification_id": notif["notification_id"]})

            elif action == "mark_read":
                nid = msg.get("notification_id")
                if not nid:
                    await ws.send_json({"type": "error", "msg": "notification_id required"})
                    continue
                ok = _mark_read(str(nid), auth_user_id)
                await ws.send_json({"type": "marked_read", "ok": ok})

            elif action == "mark_all_read":
                count = _mark_all_read(user_id)
                await ws.send_json({"type": "all_read", "count": count})

            elif action == "dismiss":
                nid = msg.get("notification_id")
                if not nid:
                    await ws.send_json({"type": "error", "msg": "notification_id required"})
                    continue
                ok = _dismiss(str(nid), auth_user_id)
                await ws.send_json({"type": "dismissed", "ok": ok})

            elif action == "stats":
                stats = _stats(user_id)
                await ws.send_json({"type": "stats", **stats})

            elif action == "evaluate_rules":
                metrics = msg.get("metrics", {})
                metrics_dict = metrics if isinstance(metrics, dict) else {}
                if any(is_biometric_name(key) for key in nested_keys(metrics_dict)):
                    eval_refusal = biometric_choice_refusal_reason(auth_user_id)
                    if eval_refusal is not None:
                        await ws.send_json(biometric_choice_required_frame(eval_refusal))
                        continue
                fired = _evaluate_rules(user_id, metrics_dict)
                for notif in fired:
                    await broadcast_to_user(
                        user_id,
                        {
                            "type": "notification",
                            "data": notif,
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


def _send_notification(user_id: str, template_id: str, context: dict[str, Any]) -> dict[str, Any]:
    """Render and persist a WebSocket notification for one authenticated user."""
    rendered = _lazy_engine().send(user_id, template_id, context)
    with get_session() as db:
        ensure_orm_user(db, user_id)
        preferences = ORMNotificationPreferenceStore(db).get_configured_preferences(user_id)
        channels = rendered.channels
        if preferences is not None:
            channels = apply_preferences(
                channels=channels,
                category=rendered.category,
                preferences=preferences,
            )
        return ORMNotificationStore(db).send(
            user_id,
            rendered.title,
            rendered.body,
            channels[0] if channels else "in_app",
            template_id=rendered.template_id,
            channels=channels,
            priority=rendered.priority,
            category=rendered.category,
            metadata=rendered.metadata,
        )


def _list_notifications(
    user_id: str, *, limit: int = 50, status: str | None = None
) -> list[dict[str, Any]]:
    """Return durable WebSocket notification rows for one user."""
    with get_session() as db:
        return ORMNotificationStore(db).list_for_user(user_id, limit=limit, status=status)


def _unread_count(user_id: str) -> int:
    """Return the durable unread notification count for one user."""
    with get_session() as db:
        return ORMNotificationStore(db).unread_count(user_id)


def _mark_read(notification_id: str, user_id: str) -> bool:
    """Mark one durable notification read when it belongs to ``user_id``."""
    with get_session() as db:
        return ORMNotificationStore(db).mark_read(notification_id, user_id=user_id)


def _mark_all_read(user_id: str) -> int:
    """Mark all durable delivered notifications read for one user."""
    with get_session() as db:
        return ORMNotificationStore(db).mark_all_read(user_id)


def _dismiss(notification_id: str, user_id: str) -> bool:
    """Dismiss one durable notification when it belongs to ``user_id``."""
    with get_session() as db:
        return ORMNotificationStore(db).dismiss(notification_id, user_id=user_id)


def _stats(user_id: str) -> dict[str, int]:
    """Return durable notification lifecycle counts for one user."""
    with get_session() as db:
        return ORMNotificationStore(db).user_stats(user_id)


def _evaluate_rules(user_id: str, metrics: dict[str, Any]) -> list[dict[str, Any]]:
    """Evaluate durable alert rules over finite numeric metrics and persist fired alerts."""
    numeric_metrics = {
        key: float(value)
        for key, value in metrics.items()
        if isinstance(key, str)
        and not isinstance(value, bool)
        and isinstance(value, int | float)
        and math.isfinite(value)
    }
    with get_session() as db:
        ensure_orm_user(db, user_id)
        rules = ORMNotificationRuleStore(db).evaluate_rules(user_id, numeric_metrics)
        preferences = ORMNotificationPreferenceStore(db).get_configured_preferences(user_id)
        fired: list[dict[str, Any]] = []
        for rule in rules:
            rendered = _lazy_engine().send(
                user_id,
                rule.template_id,
                numeric_metrics,
                rule.channels,
                rule.priority,
                "alert",
            )
            channels = rendered.channels
            if preferences is not None:
                channels = apply_preferences(
                    channels=channels,
                    category=rendered.category,
                    preferences=preferences,
                )
            fired.append(
                ORMNotificationStore(db).send(
                    user_id,
                    rendered.title,
                    rendered.body,
                    channels[0] if channels else "in_app",
                    template_id=rendered.template_id,
                    channels=channels,
                    priority=rendered.priority,
                    category=rendered.category,
                    metadata=rendered.metadata,
                )
            )
        return fired
