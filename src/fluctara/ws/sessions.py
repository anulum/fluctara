# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Sessions WebSocket
"""Session event broadcast WebSocket — notifies connected clients of session events."""

from __future__ import annotations

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from fluctara.ws import backplane
from fluctara.ws.auth import authenticate_ws

router = APIRouter()

_subscribers: list[WebSocket] = []


async def _local_broadcast(event: dict[str, object]) -> None:
    """Send an event to this worker's subscribers only (no backplane relay)."""
    disconnected = []
    for ws in _subscribers:
        try:
            await ws.send_json(event)
        except Exception:
            disconnected.append(ws)
    for ws in disconnected:
        _subscribers.remove(ws)


async def broadcast_session_event(event: dict[str, object]) -> None:
    """Broadcast a session event to all connected subscribers.

    Delivers to this worker's sockets, then relays through the Redis
    backplane (a no-op unless ``FLUCTARA_REDIS_URL`` is configured) so the
    other workers' subscribers receive it too.
    """
    await _local_broadcast(event)
    await backplane.publish("sessions", None, dict(event))


@router.websocket("/ws/sessions")
async def sessions_stream(ws: WebSocket) -> None:
    user_id = await authenticate_ws(ws)
    if user_id is None:
        return

    _subscribers.append(ws)

    try:
        while True:
            msg = await ws.receive_json()
            action = msg.get("action")

            if action == "ping":
                await ws.send_json({"type": "pong"})
            else:
                await ws.send_json({"type": "error", "msg": f"unknown action: {action}"})

    except WebSocketDisconnect:
        if ws in _subscribers:
            _subscribers.remove(ws)
