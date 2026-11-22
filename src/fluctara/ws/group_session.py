# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Group Session
"""WebSocket endpoint for real-time group session synchronisation.

Room state lives in the persistent ``GroupRoomManager`` store shared with the
``/api/v1/sessions/group`` REST routes — a room created on either surface is
the same room on the other. A WebSocket handler has no request scope, so
instead of ``Depends(get_db)`` each received message opens a short-lived
database session from :data:`_session_factory`, builds a manager over it and
closes it when the action completes; tests point the factory at an isolated
in-memory database. Only :data:`_room_clients` — the live sockets themselves —
stays in process memory by design: a socket cannot survive a restart.

An ``evs_update`` carries a score computed from EEG and is broadcast with the
sender's id to every member, so it needs the ``PUR-BIOMETRIC`` choice: without
it the socket answers :data:`~fluctara.ws.auth.BIOMETRIC_CHOICE_REQUIRED` and
stores and sends nothing. Withdrawing the choice clears the account's score in
every room (:func:`fluctara.sessions.group.forget_group_evs`).
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session

from fluctara.api.v1.privacy import biometric_choice_given
from fluctara.sessions.group import GroupRoomManager
from fluctara.ws import backplane
from fluctara.ws.auth import BIOMETRIC_CHOICE_REQUIRED, authenticate_ws

router = APIRouter()

_room_clients: dict[str, dict[str, WebSocket]] = {}  # room_id -> {user_id: ws}


def _default_session_factory() -> Session:
    """Open a session on the process-wide engine (imported lazily: calling
    ``get_session`` initialises the database, importing it must not)."""
    from fluctara.db.engine import get_session

    return get_session()


# Swappable seam for tests: each message handled by the socket opens one
# session from here, does its work, and closes it.
_session_factory: Callable[[], Session] = _default_session_factory


async def _local_broadcast_room(
    room_id: str,
    payload: dict[str, Any],
    exclude: str | None = None,
) -> None:
    """Send payload to this worker's clients in a room, optionally excluding one user."""
    clients = _room_clients.get(room_id, {})
    dead: list[str] = []
    for uid, ws in clients.items():
        if uid == exclude:
            continue
        try:
            await ws.send_json(payload)
        except Exception:
            dead.append(uid)
    for uid in dead:
        clients.pop(uid, None)


async def _broadcast_room(
    room_id: str,
    payload: dict[str, Any],
    exclude: str | None = None,
) -> None:
    """Send payload to all connected clients in a room, optionally excluding one user.

    Delivers to this worker's sockets, then relays through the Redis backplane
    (a no-op unless ``FLUCTARA_REDIS_URL`` is configured) so participants whose
    sockets live on other workers receive it too.
    """
    await _local_broadcast_room(room_id, payload, exclude)
    await backplane.publish("room", room_id, payload, exclude=exclude)


@router.websocket("/ws/group")
async def group_session_stream(ws: WebSocket) -> None:
    """Stream real-time group-session events for the authenticated subject.

    The participant identity is always the token subject (``auth_user_id``), never
    a client-supplied ``user_id``: create and join derive the room member from the
    authenticated socket, and an explicit ``user_id`` that does not match the token
    subject is rejected with ``forbidden user_id``. Otherwise a socket
    authenticated as one user could host, join, chat, and post EVS scores under
    another user's identity — the same authorisation boundary the notifications
    socket enforces.
    """
    auth_user_id = await authenticate_ws(ws)
    if auth_user_id is None:
        return
    user_id: str | None = auth_user_id
    room_id: str | None = None

    try:
        while True:
            msg = await ws.receive_json()
            action = msg.get("action")
            db = _session_factory()
            try:
                mgr = GroupRoomManager(db=db)

                if action == "create":
                    requested = msg.get("user_id")
                    if requested is not None and requested != auth_user_id:
                        await ws.send_json({"type": "error", "msg": "forbidden user_id"})
                        continue
                    user_id = auth_user_id
                    protocol_id = msg.get("protocol_id")
                    max_p = msg.get("max_participants", 10)
                    room = mgr.create_room(user_id, protocol_id, max_p)
                    room_id = room.room_id
                    mgr.join_room(room_id, user_id, msg.get("display_name", "Host"))
                    _room_clients.setdefault(room_id, {})[user_id] = ws
                    await ws.send_json(
                        {
                            "type": "room_created",
                            "room_id": room_id,
                            "protocol_id": protocol_id,
                            "max_participants": max_p,
                        }
                    )

                elif action == "join":
                    requested = msg.get("user_id")
                    display_name = msg.get("display_name", "")
                    rid = msg.get("room_id")
                    if requested is not None and requested != auth_user_id:
                        await ws.send_json({"type": "error", "msg": "forbidden user_id"})
                        continue
                    if not rid:
                        await ws.send_json({"type": "error", "msg": "room_id required"})
                        continue
                    ok = mgr.join_room(rid, auth_user_id, display_name)
                    if not ok:
                        await ws.send_json({"type": "error", "msg": "cannot join room"})
                        continue
                    user_id = auth_user_id
                    room_id = rid
                    _room_clients.setdefault(room_id, {})[user_id] = ws
                    await ws.send_json({"type": "joined", "room_id": room_id})
                    await _broadcast_room(
                        room_id,
                        {
                            "type": "participant_joined",
                            "user_id": user_id,
                            "display_name": display_name,
                        },
                        exclude=user_id,
                    )

                elif action == "start":
                    if not room_id or not user_id:
                        await ws.send_json({"type": "error", "msg": "not in a room"})
                        continue
                    ok = mgr.start_room(room_id, user_id)
                    if not ok:
                        await ws.send_json(
                            {"type": "error", "msg": "cannot start (not host or not waiting)"},
                        )
                        continue
                    await _broadcast_room(room_id, {"type": "session_started", "room_id": room_id})

                elif action == "evs_update":
                    if not room_id or not user_id:
                        await ws.send_json({"type": "error", "msg": "not in a room"})
                        continue
                    if not biometric_choice_given(user_id):
                        await ws.send_json(BIOMETRIC_CHOICE_REQUIRED)
                        continue
                    score = msg.get("evs_score")
                    if score is None:
                        await ws.send_json({"type": "error", "msg": "evs_score required"})
                        continue
                    mgr.update_evs(room_id, user_id, float(score))
                    avg = mgr.group_evs_avg(room_id)
                    await _broadcast_room(
                        room_id,
                        {
                            "type": "evs_update",
                            "user_id": user_id,
                            "evs_score": score,
                            "group_avg": avg,
                        },
                    )

                elif action == "chat":
                    if not room_id or not user_id:
                        await ws.send_json({"type": "error", "msg": "not in a room"})
                        continue
                    text = msg.get("text", "")
                    if not text:
                        await ws.send_json({"type": "error", "msg": "text required"})
                        continue
                    await _broadcast_room(
                        room_id,
                        {
                            "type": "chat",
                            "user_id": user_id,
                            "text": text,
                        },
                    )

                elif action == "status":
                    if not room_id:
                        await ws.send_json({"type": "error", "msg": "not in a room"})
                        continue
                    status_room = mgr.get_room(room_id)
                    if not status_room:
                        await ws.send_json({"type": "error", "msg": "room not found"})
                        continue
                    participants = [
                        {
                            "user_id": p.user_id,
                            "display_name": p.display_name,
                            "evs_score": p.evs_score,
                        }
                        for p in status_room.participants
                    ]
                    avg = mgr.group_evs_avg(room_id)
                    await ws.send_json(
                        {
                            "type": "room_status",
                            "room_id": room_id,
                            "status": status_room.status.value,
                            "participants": participants,
                            "group_avg": avg,
                        }
                    )

                elif action == "end":
                    if not room_id or not user_id:
                        await ws.send_json({"type": "error", "msg": "not in a room"})
                        continue
                    ended_room = mgr.end_room(room_id)
                    if not ended_room:
                        await ws.send_json({"type": "error", "msg": "room not found"})
                        continue
                    avg = mgr.group_evs_avg(room_id)
                    await _broadcast_room(
                        room_id,
                        {
                            "type": "session_ended",
                            "room_id": room_id,
                            "group_avg": avg,
                        },
                    )

                else:
                    await ws.send_json({"type": "error", "msg": f"unknown action: {action}"})
            finally:
                db.close()

    except WebSocketDisconnect:
        pass
    finally:
        if room_id and user_id and room_id in _room_clients:
            _room_clients[room_id].pop(user_id, None)
            if _room_clients[room_id]:
                import asyncio

                asyncio.ensure_future(
                    _broadcast_room(
                        room_id,
                        {
                            "type": "participant_left",
                            "user_id": user_id,
                        },
                    )
                )
            else:
                del _room_clients[room_id]
