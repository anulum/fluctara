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

An ``evs_update`` carries a score computed from EEG, so it needs the
``PUR-BIOMETRIC`` choice: without it the socket answers
:data:`~fluctara.ws.auth.BIOMETRIC_CHOICE_REQUIRED` and stores and sends
nothing. The score then goes only to whom its sender shares it with (``share``
action: ``none`` by default, ``aggregate``, ``host``, ``room``; anything but
``none`` also needs the choice). A score is a number from 0 to 100; anything
else is refused and stores nothing. The average is never exact: it is released
at most once per 30-second tick, rounded to 5 points, and after any change in
who shares (or with whom) one whole tick passes before the new set's first
band; it exists only from three sharing participants, is withheld from a viewer
who could subtract it down to one hidden score
(:meth:`~fluctara.sessions.group.GroupRoom.shared_average_for`), and is dropped
at once when a score it covered is no longer shared. The other members get a
``group_update`` when a sharer's score meets a band the room was not told of
yet (whoever released it: a read, a share change, a private score); ``status`` always
carries the current one. No score crosses the Redis backplane: score and end
events publish a ``room_view`` signal and every worker projects each member's
view from the stored room. Withdrawing the choice clears the account's score
and choice in every room (:func:`fluctara.sessions.group.forget_group_evs`).

The host may ``adapt`` a running or paused room: a new ``protocol_id`` restarts
playback from its beginning after ``lead_seconds`` (a paused room stays paused),
an ``intensity`` from 0.5 to 1.5 alone keeps it going; every member gets
``session_adapted`` with both and fresh timing, and ``joined`` and ``status``
carry them for late joiners.

The host's ``start`` takes ``lead_seconds`` (2 to 30, default 5): playback
begins that long after, at ``starts_at_ms`` on the server's clock, which every
member receives in ``session_started``, ``joined``, ``status`` and the pause
frames together with ``server_ms``, ``countdown_ms`` and ``position_ms``; a
``ping`` with the client's ``t0`` answers ``pong`` with ``server_ms`` so a
client can measure its offset. A late joiner starts at ``position_ms``.

A room's ``visibility`` (``create``) is ``invite`` (default) or ``friends``: then
the host's friends also find it in ``GET /api/v1/sessions/group/rooms/friends``.
A room id alone is not a key: ``join`` by id admits only members, invited
current friends of the host and, for a ``friends`` room, any current friend of
the host; the code is the way in for anyone the host gives it to. Taking the
seat uses the invitation up. A member already seated in a room that has not
ended attaches again by id after a dropped socket and gets ``joined`` with the
room's status and timing.

A room has a join code, shown to its host only, that joins it in any letter case
(``join`` with ``code``); unknown, ended and full codes answer alike, and ten failed
codes in ten minutes lock an account out of joining by code. The host may ``pause``
and ``resume`` a running room; members are told with the position.

A participant may say how they feel (``feeling``: ``calm`` and ``alert``, 1 to 5)
under its own scope (``self_report_share``), which needs no biometric choice;
the report reaches whom that scope says (``feeling_update``), the others only an
announced band (``group_feeling``), and ``status`` carries ``group_calm`` and
``group_alert``. A check-in with a note is a REST route.

How together the room is — the synchrony index, the mean correlation of the
EVS sharers' scores over their last ten ticks — is released like the average,
in tenths from −1 to 1 (``group_sync`` in ``status``; ``group_sync`` frames when
a sharer's score meets a band the room was not told of yet); it appears after
about three to four minutes of shared scores.

Only the host ends a room (``end``); a participant ``leave``-s instead, giving up
the seat with its score and choice. A host who leaves ends the room for everyone
(``session_ended`` with ``reason: "host_left"``); a dropped socket does not.
Rooms hold 2 to 10 participants.
"""

from __future__ import annotations

import asyncio
import math
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any, ParamSpec, TypeVar

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session

from fluctara.api.v1.privacy import biometric_choice_given
from fluctara.sessions.group import (
    DEFAULT_LEAD_SECONDS,
    MAX_LEAD_SECONDS,
    MAX_PARTICIPANTS,
    MIN_LEAD_SECONDS,
    MIN_PARTICIPANTS,
    ROOM_VISIBILITIES,
    SHARE_SCOPES,
    GroupRoom,
    GroupRoomManager,
    JoinAttemptsExceededError,
    Participant,
    RoomStatus,
    RoomVisibility,
    ShareScope,
    epoch_ms,
    valid_evs_score,
)
from fluctara.ws import backplane
from fluctara.ws.auth import BIOMETRIC_CHOICE_REQUIRED, authenticate_ws

router = APIRouter()

_room_clients: dict[str, dict[str, WebSocket]] = {}  # room_id -> {user_id: ws}


_P = ParamSpec("_P")
_T = TypeVar("_T")


async def _run_group_db(
    fn: Callable[..., _T],
    *args: Any,
) -> _T:
    """Execute a synchronous ``GroupRoomManager`` unit of work in a worker thread."""

    def _worker() -> _T:
        db = _session_factory()
        try:
            return fn(GroupRoomManager(db=db), *args)
        finally:
            db.close()

    return await asyncio.to_thread(_worker)


def _db_is_still_member(mgr: GroupRoomManager, room_id: str, user_id: str) -> bool:
    current = mgr.get_room(room_id)
    return current is None or current.has_member(user_id)


def _db_create_and_join(
    mgr: GroupRoomManager,
    host_uid: str,
    protocol_id: Any,
    max_p: int,
    visibility: str,
    display_name: str,
) -> GroupRoom:
    created = mgr.create_room(host_uid, protocol_id, max_p, visibility)
    mgr.join_room(created.room_id, host_uid, display_name)
    return created


def _db_start_room(
    mgr: GroupRoomManager,
    room_id: str,
    user_id: str,
    lead: int,
) -> GroupRoom | None:
    return mgr.get_room(room_id) if mgr.start_room(room_id, user_id, lead) else None


def _db_pause_or_resume(
    mgr: GroupRoomManager,
    action: str,
    room_id: str,
    user_id: str,
) -> GroupRoom | None:
    return (
        mgr.pause_room(room_id, user_id) if action == "pause" else mgr.resume_room(room_id, user_id)
    )


def _db_end_room(mgr: GroupRoomManager, room_id: str, user_id: str) -> str:
    current = mgr.get_room(room_id)
    if current is None:
        return "not_found"
    if current.host_user_id != user_id:
        return "not_host"
    mgr.end_room(room_id)
    return "ended"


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
    if payload.get("type") == "participant_left" and payload.get("left") is True:
        # An explicit leave: stop delivering to that account on this worker too.
        clients.pop(str(payload.get("user_id")), None)
    for uid, ws in tuple(clients.items()):
        if uid == exclude or clients.get(uid) is not ws:
            continue
        try:
            await ws.send_json(payload)
        except Exception:
            if clients.get(uid) is ws:
                clients.pop(uid, None)
    if payload.get("type") == "room_deleted":
        # Deleted: no socket on this worker stays in the room.
        _room_clients.pop(room_id, None)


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


def _projection(room: GroupRoom, viewer: str, signal: dict[str, Any]) -> dict[str, Any] | None:
    """Build what ``viewer`` receives for a room event from the stored room; ``None`` for nothing.

    ``evs``: the sender's stored score where :meth:`GroupRoom.score_visible_to` allows, with
    the viewer's average band; otherwise a ``group_update`` only when the room is to be
    told of a band (``band_changed``, see ``store_evs``), the sender's score counts towards
    an average (``share`` other than ``none``) and the viewer has a band — so a private
    sender's updates reach nobody else, not even as a moment, and nobody learns of each
    update. Nothing when the sender has no stored score (left, or withdrew before this
    worker projected). ``ended``: ``session_ended`` with the viewer's average band.
    """
    avg = room.shared_average_for(viewer)
    if signal.get("event") == "ended":
        ended: dict[str, Any] = {"type": "session_ended", "room_id": room.room_id, "group_avg": avg}
        if isinstance(signal.get("reason"), str):
            ended["reason"] = signal["reason"]
        return ended
    sender = next((p for p in room.participants if p.user_id == signal.get("sender_id")), None)
    if signal.get("event") == "feeling":
        return _feeling_projection(room, viewer, sender, bool(signal.get("band_changed")))
    if signal.get("event") == "sync":
        sync = room.shared_sync_for(viewer)
        shares = sender is not None and sender.share != ShareScope.NONE.value
        if not signal.get("band_changed") or not shares or sync is None:
            return None
        return {"type": "group_sync", "group_sync": sync}
    if sender is None or sender.evs_score is None:
        return None
    if room.score_visible_to(sender, viewer):
        return {
            "type": "evs_update",
            "user_id": sender.user_id,
            "evs_score": sender.evs_score,
            "group_avg": avg,
        }
    if not signal.get("band_changed") or sender.share == ShareScope.NONE.value or avg is None:
        return None
    return {"type": "group_update", "group_avg": avg}


def _feeling_projection(
    room: GroupRoom, viewer: str, sender: Participant | None, band_changed: bool
) -> dict[str, Any] | None:
    """Build what ``viewer`` receives when ``sender`` reported calm / alert.

    The sender's values where :meth:`GroupRoom.feeling_visible_to` allows, with the viewer's
    bands (``feeling_update``); otherwise ``group_feeling`` only when the report released a
    new band, the sender shares self-report at all, and the viewer has a band. Nothing for
    a sender without a report. The note is never pushed.
    """
    if sender is None or (sender.calm is None and sender.alert is None):
        return None
    bands = room.shared_feeling_for(viewer)
    if room.feeling_visible_to(sender, viewer):
        return {
            "type": "feeling_update",
            "user_id": sender.user_id,
            "calm": sender.calm,
            "alert": sender.alert,
            "group_calm": bands["calm"],
            "group_alert": bands["alert"],
        }
    shares = sender.self_report_share != ShareScope.NONE.value
    if not band_changed or not shares or (bands["calm"] is None and bands["alert"] is None):
        return None
    return {"type": "group_feeling", "group_calm": bands["calm"], "group_alert": bands["alert"]}


async def announce_feeling(room_id: str, user_id: str, band_changed: bool) -> None:
    """Project ``user_id``'s new calm / alert report to the room (socket and REST check-in)."""
    await _signal_room(
        room_id, {"event": "feeling", "sender_id": user_id, "band_changed": band_changed}
    )


async def _project_room(room_id: str, signal: dict[str, Any]) -> None:
    """Send each of this worker's members in the room their own view of ``signal``.

    The room is read fresh from the database through
    :meth:`~fluctara.sessions.group.GroupRoomManager.refresh_room` (a release due now
    happens first), so a share lowered or a choice withdrawn before this worker projects
    is honoured, and a socket whose account is no longer a member receives nothing.
    """
    clients = _room_clients.get(room_id, {})
    if not clients:
        return
    room = await _run_group_db(GroupRoomManager.refresh_room, room_id)
    if room is None:
        return
    dead: list[str] = []
    for uid, ws in list(clients.items()):
        payload = _projection(room, uid, signal) if room.has_member(uid) else None
        if payload is None:
            continue
        try:
            await ws.send_json(payload)
        except Exception:
            dead.append(uid)
    for uid in dead:
        clients.pop(uid, None)


async def _signal_room(room_id: str, signal: dict[str, Any]) -> None:
    """Project ``signal`` on this worker and publish it, score-free, for the others."""
    await _project_room(room_id, signal)
    await backplane.publish("room_view", room_id, signal)


async def announce_pause(room: GroupRoom) -> None:
    """Tell every member that the host paused or resumed the room, with the position."""
    paused = room.status is RoomStatus.PAUSED
    await _broadcast_room(
        room.room_id,
        {
            "type": "session_paused" if paused else "session_resumed",
            "room_id": room.room_id,
            **room.timing(datetime.now(UTC)),
        },
    )


async def announce_deleted(room_id: str) -> None:
    """Tell the room's connected members that its host deleted it; no socket stays in it.

    Every worker drops the room's sockets once it has delivered the frame
    (:func:`_local_broadcast_room`), the one the deletion ran on and the backplane's others.
    """
    await _broadcast_room(room_id, {"type": "room_deleted", "room_id": room_id})


async def announce_adapted(room: GroupRoom) -> None:
    """Tell every member the host changed the protocol or intensity, with fresh timing."""
    await _broadcast_room(
        room.room_id,
        {
            "type": "session_adapted",
            "room_id": room.room_id,
            "status": room.status.value,
            "protocol_id": room.protocol_id,
            "intensity": room.intensity,
            **room.timing(datetime.now(UTC)),
        },
    )


async def announce_started(room: GroupRoom) -> None:
    """Tell every member when playback begins, with the server clock to align to."""
    await _broadcast_room(
        room.room_id,
        {
            "type": "session_started",
            "room_id": room.room_id,
            "protocol_id": room.protocol_id,
            **room.timing(datetime.now(UTC)),
        },
    )


async def announce_ended(room_id: str, reason: str | None = None) -> None:
    """Tell every connected member that the room ended, each with their own average.

    Used by the socket and by the REST routes, so a room ended over REST reaches the
    sockets too. ``reason`` (e.g. ``"host_left"``) is passed on when given.
    """
    signal: dict[str, Any] = {"event": "ended"}
    if reason is not None:
        signal["reason"] = reason
    await _signal_room(room_id, signal)


async def announce_left(room_id: str, user_id: str) -> None:
    """Tell the others ``user_id`` left; every worker stops delivering to that account.

    The ``"left": true`` marks an explicit leave; a dropped socket's ``participant_left``
    has none and only reports presence (the seat stays).
    """
    _room_clients.get(room_id, {}).pop(user_id, None)
    await _broadcast_room(room_id, {"type": "participant_left", "user_id": user_id, "left": True})


async def announce_leave(room: GroupRoom, user_id: str, ended_now: bool) -> None:
    """Announce the outcome of :meth:`GroupRoomManager.leave_room` for ``user_id``.

    The leaver's socket stops receiving; a leave that ended the room is a
    ``session_ended`` with ``reason: "host_left"``, any other a ``participant_left``.
    """
    _room_clients.get(room.room_id, {}).pop(user_id, None)
    if ended_now:
        await announce_ended(room.room_id, "host_left")
    else:
        await announce_left(room.room_id, user_id)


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
            if action == "ping":
                t0 = msg.get("t0")
                await ws.send_json(
                    {
                        "type": "pong",
                        "t0": t0
                        if isinstance(t0, (int, float))
                        and not isinstance(t0, bool)
                        and math.isfinite(t0)
                        else None,
                        "server_ms": epoch_ms(datetime.now(UTC)),
                    }
                )
                continue
            if (
                room_id
                and user_id
                and action not in ("create", "join")
                and not await _run_group_db(_db_is_still_member, room_id, user_id)
            ):
                # Left over REST (or on another worker): this socket is no longer in it.
                _room_clients.get(room_id, {}).pop(user_id, None)
                room_id = None

            if action == "create":
                requested = msg.get("user_id")
                if requested is not None and requested != auth_user_id:
                    await ws.send_json({"type": "error", "msg": "forbidden user_id"})
                    continue
                user_id = auth_user_id
                protocol_id = msg.get("protocol_id")
                max_p = msg.get("max_participants", MAX_PARTICIPANTS)
                if (
                    not isinstance(max_p, int)
                    or isinstance(max_p, bool)
                    or not MIN_PARTICIPANTS <= max_p <= MAX_PARTICIPANTS
                ):
                    bounds = f"{MIN_PARTICIPANTS} to {MAX_PARTICIPANTS}"
                    await ws.send_json(
                        {"type": "error", "msg": f"max_participants must be {bounds}"}
                    )
                    continue
                visibility = msg.get("visibility", RoomVisibility.INVITE.value)
                if visibility not in ROOM_VISIBILITIES:
                    allowed = ", ".join(sorted(ROOM_VISIBILITIES))
                    await ws.send_json(
                        {"type": "error", "msg": f"visibility must be one of: {allowed}"}
                    )
                    continue
                room = await _run_group_db(
                    _db_create_and_join,
                    user_id,
                    protocol_id,
                    max_p,
                    visibility,
                    msg.get("display_name", "Host"),
                )
                room_id = room.room_id
                _room_clients.setdefault(room_id, {})[user_id] = ws
                await ws.send_json(
                    {
                        "type": "room_created",
                        "room_id": room_id,
                        "protocol_id": protocol_id,
                        "max_participants": max_p,
                        "join_code": room.join_code,
                    }
                )

            elif action == "join":
                requested = msg.get("user_id")
                display_name = msg.get("display_name", "")
                rid = msg.get("room_id")
                if requested is not None and requested != auth_user_id:
                    await ws.send_json({"type": "error", "msg": "forbidden user_id"})
                    continue
                code = msg.get("code")
                snapshot: GroupRoom | None = None
                if rid:
                    snapshot = await _run_group_db(
                        GroupRoomManager.join_by_id, rid, auth_user_id, display_name
                    )
                    ok = snapshot is not None
                elif isinstance(code, str) and code:
                    try:
                        by_code = await _run_group_db(
                            GroupRoomManager.join_by_code, code, auth_user_id, display_name
                        )
                    except JoinAttemptsExceededError:
                        await ws.send_json({"type": "error", "msg": "too many attempts; try later"})
                        continue
                    ok = by_code is not None
                    rid = by_code.room_id if by_code is not None else None
                    snapshot = by_code
                else:
                    await ws.send_json({"type": "error", "msg": "room_id or code required"})
                    continue
                if not ok or snapshot is None:
                    await ws.send_json({"type": "error", "msg": "cannot join room"})
                    continue
                user_id = auth_user_id
                room_id = snapshot.room_id
                _room_clients.setdefault(room_id, {})[user_id] = ws
                await ws.send_json(
                    {
                        "type": "joined",
                        "room_id": room_id,
                        "status": snapshot.status.value,
                        "protocol_id": snapshot.protocol_id,
                        "intensity": snapshot.intensity,
                        **snapshot.timing(datetime.now(UTC)),
                    }
                )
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
                lead = msg.get("lead_seconds", DEFAULT_LEAD_SECONDS)
                if (
                    not isinstance(lead, int)
                    or isinstance(lead, bool)
                    or not MIN_LEAD_SECONDS <= lead <= MAX_LEAD_SECONDS
                ):
                    bounds = f"{MIN_LEAD_SECONDS} to {MAX_LEAD_SECONDS}"
                    await ws.send_json({"type": "error", "msg": f"lead_seconds must be {bounds}"})
                    continue
                started = await _run_group_db(_db_start_room, room_id, user_id, lead)
                if started is None:
                    await ws.send_json(
                        {"type": "error", "msg": "cannot start (not host or not waiting)"},
                    )
                    continue
                await announce_started(started)

            elif action == "evs_update":
                if not room_id or not user_id:
                    await ws.send_json({"type": "error", "msg": "not in a room"})
                    continue
                if not await asyncio.to_thread(biometric_choice_given, user_id):
                    await ws.send_json(BIOMETRIC_CHOICE_REQUIRED)
                    continue
                raw_score = msg.get("evs_score")
                if raw_score is None:
                    await ws.send_json({"type": "error", "msg": "evs_score required"})
                    continue
                score = valid_evs_score(raw_score)
                if score is None:
                    await ws.send_json(
                        {"type": "error", "msg": "evs_score must be a number from 0 to 100"}
                    )
                    continue
                posted = await _run_group_db(GroupRoomManager.post_evs, room_id, user_id, score)
                if posted is not None:
                    await _signal_room(
                        room_id,
                        {"event": "evs", "sender_id": user_id, "band_changed": posted.average},
                    )
                    if posted.synchrony:
                        await _signal_room(
                            room_id,
                            {"event": "sync", "sender_id": user_id, "band_changed": True},
                        )

            elif action == "share":
                if not room_id or not user_id:
                    await ws.send_json({"type": "error", "msg": "not in a room"})
                    continue
                scope = msg.get("share")
                if scope not in SHARE_SCOPES:
                    allowed = ", ".join(sorted(SHARE_SCOPES))
                    await ws.send_json({"type": "error", "msg": f"share must be one of: {allowed}"})
                    continue
                if scope != ShareScope.NONE.value and not await asyncio.to_thread(
                    biometric_choice_given, user_id
                ):
                    await ws.send_json(BIOMETRIC_CHOICE_REQUIRED)
                    continue
                if not await _run_group_db(GroupRoomManager.set_share, room_id, user_id, scope):
                    await ws.send_json({"type": "error", "msg": "not in a room"})
                    continue
                await ws.send_json({"type": "share_set", "share": scope})

            elif action == "self_report_share":
                if not room_id or not user_id:
                    await ws.send_json({"type": "error", "msg": "not in a room"})
                    continue
                scope = msg.get("share")
                if scope not in SHARE_SCOPES:
                    allowed = ", ".join(sorted(SHARE_SCOPES))
                    await ws.send_json({"type": "error", "msg": f"share must be one of: {allowed}"})
                    continue
                if not await _run_group_db(
                    GroupRoomManager.set_self_report_share, room_id, user_id, scope
                ):
                    await ws.send_json({"type": "error", "msg": "not in a room"})
                    continue
                await ws.send_json({"type": "self_report_share_set", "share": scope})

            elif action == "feeling":
                if not room_id or not user_id:
                    await ws.send_json({"type": "error", "msg": "not in a room"})
                    continue
                try:
                    feeling_changed = await _run_group_db(
                        GroupRoomManager.store_feeling,
                        room_id,
                        user_id,
                        msg.get("calm"),
                        msg.get("alert"),
                    )
                except ValueError as exc:
                    await ws.send_json({"type": "error", "msg": str(exc)})
                    continue
                if feeling_changed is None:
                    await ws.send_json({"type": "error", "msg": "the room has ended"})
                    continue
                await announce_feeling(room_id, user_id, feeling_changed)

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
                status_room = await _run_group_db(GroupRoomManager.refresh_room, room_id)
                if not status_room:
                    await ws.send_json({"type": "error", "msg": "room not found"})
                    continue
                await ws.send_json(
                    {
                        "type": "room_status",
                        "room_id": room_id,
                        "status": status_room.status.value,
                        "protocol_id": status_room.protocol_id,
                        "intensity": status_room.intensity,
                        "participants": status_room.roster_for(user_id or ""),
                        "group_avg": status_room.shared_average_for(user_id or ""),
                        "group_sync": status_room.shared_sync_for(user_id or ""),
                        **{
                            f"group_{name}": band
                            for name, band in status_room.shared_feeling_for(user_id or "").items()
                        },
                        **status_room.timing(datetime.now(UTC)),
                    }
                )

            elif action == "delete":
                if not room_id or not user_id:
                    await ws.send_json({"type": "error", "msg": "not in a room"})
                    continue
                if not await _run_group_db(GroupRoomManager.delete_room, room_id, user_id):
                    await ws.send_json(
                        {
                            "type": "error",
                            "msg": "only the host can delete a waiting or ended room",
                        }
                    )
                    continue
                await announce_deleted(room_id)
                room_id = None

            elif action == "adapt":
                if not room_id or not user_id:
                    await ws.send_json({"type": "error", "msg": "not in a room"})
                    continue
                lead = msg.get("lead_seconds", DEFAULT_LEAD_SECONDS)
                if isinstance(lead, bool) or not isinstance(lead, int):
                    await ws.send_json(
                        {"type": "error", "msg": "lead_seconds must be a whole number"}
                    )
                    continue
                try:
                    adapted = await _run_group_db(
                        GroupRoomManager.adapt_room,
                        room_id,
                        user_id,
                        msg.get("protocol_id"),
                        msg.get("intensity"),
                        lead,
                    )
                except ValueError as exc:
                    await ws.send_json({"type": "error", "msg": str(exc)})
                    continue
                if adapted is None:
                    await ws.send_json(
                        {"type": "error", "msg": "only the host can adapt a running room"}
                    )
                    continue
                await announce_adapted(adapted)

            elif action in ("pause", "resume"):
                if not room_id or not user_id:
                    await ws.send_json({"type": "error", "msg": "not in a room"})
                    continue
                changed = await _run_group_db(_db_pause_or_resume, action, room_id, user_id)
                if changed is None:
                    state = "running" if action == "pause" else "paused"
                    await ws.send_json(
                        {"type": "error", "msg": f"only the host can {action} a {state} room"}
                    )
                    continue
                await announce_pause(changed)

            elif action == "end":
                if not room_id or not user_id:
                    await ws.send_json({"type": "error", "msg": "not in a room"})
                    continue
                end_status = await _run_group_db(_db_end_room, room_id, user_id)
                if end_status == "not_found":
                    await ws.send_json({"type": "error", "msg": "room not found"})
                    continue
                if end_status == "not_host":
                    await ws.send_json(
                        {
                            "type": "error",
                            "msg": "only the host can end the room; leave instead",
                        }
                    )
                    continue
                await announce_ended(room_id)

            elif action == "leave":
                if not room_id or not user_id:
                    await ws.send_json({"type": "error", "msg": "not in a room"})
                    continue
                outcome = await _run_group_db(GroupRoomManager.leave_room, room_id, user_id)
                left_id, room_id = room_id, None
                if outcome is None:
                    _room_clients.get(left_id, {}).pop(user_id, None)
                    await ws.send_json({"type": "error", "msg": "room not found"})
                    continue
                await ws.send_json({"type": "left", "room_id": left_id})
                await announce_leave(outcome[0], user_id, outcome[1])

            else:
                await ws.send_json({"type": "error", "msg": f"unknown action: {action}"})

    except WebSocketDisconnect:
        pass
    finally:
        if room_id and user_id and room_id in _room_clients:
            # Presence only: the seat stays. Nothing to say when a leave already removed
            # this socket, and the room's entry goes once no socket is left in it.
            still_here = _room_clients[room_id].pop(user_id, None) is not None
            if not _room_clients[room_id]:
                del _room_clients[room_id]
            elif still_here:
                asyncio.ensure_future(
                    _broadcast_room(
                        room_id,
                        {
                            "type": "participant_left",
                            "user_id": user_id,
                        },
                    )
                )
