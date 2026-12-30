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
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.concurrency import run_in_threadpool
from starlette.websockets import WebSocketDisconnected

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
from fluctara.ws.client_mailbox import ClientMailbox, encode_frame, metrics_drop_observer
from fluctara.ws.command_frames import read_command

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

router = APIRouter()

#: Route path of the notification WebSocket; also its endpoint label in the metrics registry.
NOTIFICATIONS_PATH = "/ws/notifications"

_engine: NotificationCenter | None = None
# The mailboxes of an account's subscribed sockets.
_subscribers: dict[str, set[ClientMailbox]] = {}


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


async def _local_broadcast_to_user(
    user_id: str, payload: dict[str, Any], exclude: ClientMailbox | None = None
) -> int:
    """Queue a payload on this worker's subscriptions of a user; return how many took it."""
    subscribed = _subscribers.get(user_id, set()) - {exclude}
    if not subscribed:
        return 0
    encoded = encode_frame(payload)
    return sum(mailbox.enqueue_text(encoded) for mailbox in subscribed)


async def broadcast_to_user(
    user_id: str, payload: dict[str, Any], exclude: ClientMailbox | None = None
) -> int:
    """Queue a payload on every subscription of a user, except ``exclude``.

    Each subscription is written by itself, so a tab that does not read holds up no other
    one. Returns how many subscriptions of *this* worker took the payload; the Redis
    backplane relay (a no-op unless ``FLUCTARA_REDIS_URL`` is configured) additionally
    delivers to the user's connections on the other workers.
    """
    taken = await _local_broadcast_to_user(user_id, payload, exclude)
    await backplane.publish("user", user_id, payload)
    return taken


def _forget_subscription(user_id: str, mailbox: ClientMailbox) -> None:
    """Remove one subscription, and the entry of the account with its last one."""
    subscribed = _subscribers.get(user_id)
    if subscribed is not None:
        subscribed.discard(mailbox)
        if not subscribed:
            del _subscribers[user_id]


def _refused(message: str) -> dict[str, Any]:
    """Return the error frame with an authored message."""
    return {"type": "error", "msg": message}


async def _announce(user_id: str, mailbox: ClientMailbox, notification: dict[str, Any]) -> None:
    """Deliver a notification to this subscription before its reply, and to the others."""
    payload = {"type": "notification", "data": notification}
    if mailbox in _subscribers.get(user_id, ()):
        mailbox.send_direct(payload)
    await broadcast_to_user(user_id, payload, exclude=mailbox)


async def _choice_refusal(user_id: str, fields: dict[str, Any]) -> dict[str, Any] | None:
    """Ask for the biometric choice when a field names a body reading at any depth."""
    if not any(is_biometric_name(key) for key in nested_keys(fields)):
        return None
    reason = await run_in_threadpool(biometric_choice_refusal_reason, user_id)
    return None if reason is None else biometric_choice_required_frame(reason)


async def _on_subscribe(
    user_id: str, mailbox: ClientMailbox, msg: dict[str, Any]
) -> dict[str, Any]:
    """Register this socket for the account's notifications."""
    uid = msg.get("user_id")
    if not uid:
        return _refused("user_id required")
    if uid != user_id:
        return _refused("forbidden user_id")
    _subscribers.setdefault(user_id, set()).add(mailbox)
    unread = await run_in_threadpool(_unread_count, user_id)
    return {"type": "subscribed", "user_id": user_id, "unread_count": unread}


async def _on_list(user_id: str, _mailbox: ClientMailbox, msg: dict[str, Any]) -> dict[str, Any]:
    """Return the newest notifications, with a checked limit and status."""
    limit = msg.get("limit", 50)
    status = msg.get("status")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= MAX_LIST_LIMIT:
        return _refused(f"list.limit must be an integer from 1 to {MAX_LIST_LIMIT}")
    if status is not None and not isinstance(status, str):
        return _refused("list.status must be a string")
    items = await run_in_threadpool(_list_notifications, user_id, limit=limit, status=status)
    return {"type": "notifications", "items": items}


async def _on_send(user_id: str, mailbox: ClientMailbox, msg: dict[str, Any]) -> dict[str, Any]:
    """Render, store and deliver one notification to the account itself."""
    if msg.get("target_user_id", user_id) != user_id:
        return _refused("forbidden target_user_id")
    context = msg.get("context", {})
    context = context if isinstance(context, dict) else {}
    refusal = await _choice_refusal(user_id, context)
    if refusal is not None:
        return refusal
    template_id = str(msg.get("template_id", "system_alert"))
    notification = await run_in_threadpool(_send_notification, user_id, template_id, context)
    await _announce(user_id, mailbox, notification)
    return {"type": "sent", "notification_id": notification["notification_id"]}


async def _on_mark_read(
    user_id: str, _mailbox: ClientMailbox, msg: dict[str, Any]
) -> dict[str, Any]:
    """Mark one notification read."""
    nid = msg.get("notification_id")
    if not nid:
        return _refused("notification_id required")
    return {"type": "marked_read", "ok": await run_in_threadpool(_mark_read, str(nid), user_id)}


async def _on_mark_all_read(
    user_id: str, _mailbox: ClientMailbox, _msg: dict[str, Any]
) -> dict[str, Any]:
    """Mark every notification read."""
    return {"type": "all_read", "count": await run_in_threadpool(_mark_all_read, user_id)}


async def _on_dismiss(user_id: str, _mailbox: ClientMailbox, msg: dict[str, Any]) -> dict[str, Any]:
    """Dismiss one notification."""
    nid = msg.get("notification_id")
    if not nid:
        return _refused("notification_id required")
    return {"type": "dismissed", "ok": await run_in_threadpool(_dismiss, str(nid), user_id)}


async def _on_stats(user_id: str, _mailbox: ClientMailbox, _msg: dict[str, Any]) -> dict[str, Any]:
    """Return the counts of the account's notifications."""
    return {"type": "stats", **await run_in_threadpool(_stats, user_id)}


async def _on_evaluate_rules(
    user_id: str, mailbox: ClientMailbox, msg: dict[str, Any]
) -> dict[str, Any]:
    """Evaluate the account's rules over the metrics and deliver what they fire."""
    metrics = msg.get("metrics", {})
    metrics = metrics if isinstance(metrics, dict) else {}
    refusal = await _choice_refusal(user_id, metrics)
    if refusal is not None:
        return refusal
    fired = await run_in_threadpool(_evaluate_rules, user_id, metrics)
    for notification in fired:
        await _announce(user_id, mailbox, notification)
    return {"type": "rules_evaluated", "fired_count": len(fired)}


_ACTIONS: dict[str, Callable[[str, ClientMailbox, dict[str, Any]], Awaitable[dict[str, Any]]]] = {
    "subscribe": _on_subscribe,
    "list": _on_list,
    "send": _on_send,
    "mark_read": _on_mark_read,
    "mark_all_read": _on_mark_all_read,
    "dismiss": _on_dismiss,
    "stats": _on_stats,
    "evaluate_rules": _on_evaluate_rules,
}


@router.websocket(NOTIFICATIONS_PATH)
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

    The socket is written through its :class:`~fluctara.ws.client_mailbox.ClientMailbox`, and
    the database is asked outside the event loop, so neither a tab that does not read nor a
    database that is busy holds up anybody else.
    """
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return

    def _forget() -> None:
        """Remove this subscription when its writer fails."""
        _forget_subscription(user_id, mailbox)

    mailbox = ClientMailbox(
        ws, on_dead=_forget, on_drop=metrics_drop_observer(ws, NOTIFICATIONS_PATH)
    )
    mailbox.start()
    try:
        while True:
            msg = await read_command(ws)
            if isinstance(msg, str):
                mailbox.send_direct(_refused(msg))
                continue
            action = msg.get("action")
            handler = _ACTIONS.get(action) if isinstance(action, str) else None
            if handler is None:
                mailbox.send_direct(_refused(f"unknown action: {action}"))
                continue
            mailbox.send_direct(await handler(user_id, mailbox, msg))
    except WebSocketDisconnect, WebSocketDisconnected:
        pass
    finally:
        _forget_subscription(user_id, mailbox)
        await mailbox.close()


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
