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
:func:`~fluctara.ws.auth.biometric_choice_required_frame` with the gate's coded
denial reason and stores and sends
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
import contextlib
import json
import math
from collections import deque
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Concatenate, Protocol, runtime_checkable

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from sqlalchemy.orm import Session
from starlette.websockets import WebSocketDisconnected

from fluctara.api.v1.group_choice import RoomChoiceRequired, bind_room_choice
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
from fluctara.ws.auth import authenticate_ws, biometric_choice_required_frame
from fluctara.ws.command_frames import read_command

router = APIRouter()

#: Route path of the group-session WebSocket; also its endpoint label in the metrics registry.
GROUP_SESSION_PATH = "/ws/group"

#: Maximum queued outbound frames per connected group WebSocket before drop-oldest applies.
DEFAULT_SEND_QUEUE_MAXSIZE: int = 64

#: Per-frame write timeout (seconds) on the background WebSocket writer task.
DEFAULT_SEND_TIMEOUT_S: float = 5.0

_dropped_messages_total: int = 0


def dropped_messages_total() -> int:
    """Return the cumulative count of oldest queued WebSocket frames dropped under backpressure."""
    return _dropped_messages_total


def reset_dropped_messages_total() -> None:
    """Reset the cumulative dropped-frame counter (used by isolated tests)."""
    global _dropped_messages_total
    _dropped_messages_total = 0


@runtime_checkable
class _TextSender(Protocol):
    """WebSocket interface :class:`_ClientMailbox` writes through: serialised JSON text."""

    async def send_text(self, data: str, /) -> None:
        """Send one serialised JSON text frame."""
        ...


@runtime_checkable
class _JsonSender(Protocol):
    """Socket interface that takes JSON objects; used only when text frames are absent."""

    async def send_json(self, data: dict[str, Any], /) -> None:
        """Send one JSON object."""
        ...


def _encode_frame(payload: dict[str, Any]) -> str:
    """Serialise one outbound JSON frame compactly for wire delivery."""
    return json.dumps(payload, separators=(",", ":"))


class _ClientMailbox:
    """Bounded per-connection WebSocket send queue with drop-oldest isolation.

    Each live ``/ws/group`` socket writes exclusively through one background
    writer task draining a bounded :class:`collections.deque`, so a slow or
    stalled client never blocks fan-out to other room members and cannot
    interleave concurrent writes. Room broadcasts pre-serialise the JSON frame
    once and enqueue the text string directly; outbound writes are bounded with
    :func:`asyncio.timeout` so each frame incurs zero wrapper-task allocation.
    """

    __slots__ = (
        "left_room",
        "ws",
        "_buf",
        "_closed",
        "_closing",
        "_direct",
        "_maxsize",
        "_on_dead",
        "_on_drop",
        "_send_json",
        "_send_text",
        "_send_timeout_s",
        "_task",
        "_waiter",
    )

    def __init__(
        self,
        ws: _TextSender | _JsonSender,
        *,
        maxsize: int = DEFAULT_SEND_QUEUE_MAXSIZE,
        send_timeout_s: float = DEFAULT_SEND_TIMEOUT_S,
        on_dead: Callable[[], None],
        on_drop: Callable[[], None] | None = None,
    ) -> None:
        """Initialise the bounded outbound buffer without starting the writer task.

        ``on_drop`` runs once for every queued frame discarded by drop-oldest, so the
        caller can record the backpressure event (for example in the metrics registry).
        """
        self.ws = ws
        # Chosen once: a socket with text frames writes them, any other sends JSON objects.
        self._send_text = ws.send_text if isinstance(ws, _TextSender) else None
        self._send_json = ws.send_json if isinstance(ws, _JsonSender) else None
        self._maxsize = maxsize
        self._send_timeout_s = send_timeout_s
        self._on_dead = on_dead
        self._on_drop = on_drop
        self._direct: deque[str] = deque()
        self._buf: deque[str] = deque()
        self._waiter: asyncio.Future[None] | None = None
        self._closed = False
        self._closing = False
        self.left_room = False
        self._task: asyncio.Task[None] | None = None

    def start(self) -> None:
        """Start the background writer task for this connection."""
        self._task = asyncio.create_task(self._writer_loop())

    def _wake_writer(self) -> None:
        """Resume a waiting writer once, leaving an active writer to drain its queues."""
        waiter = self._waiter
        if waiter is not None and not waiter.done():
            self._waiter = None
            waiter.set_result(None)

    def enqueue_text(self, encoded: str) -> bool:
        """Enqueue one pre-serialised broadcast frame without blocking; drops oldest when full."""
        global _dropped_messages_total
        if self._closed or self._closing:
            return False
        if len(self._buf) >= self._maxsize:
            self._buf.popleft()
            _dropped_messages_total += 1
            if self._on_drop is not None:
                self._on_drop()
        self._buf.append(encoded)
        self._wake_writer()
        return True

    def send_direct(self, payload: dict[str, Any]) -> None:
        """Enqueue a direct reply on the priority lane exempt from broadcast drop-oldest."""
        if self._closed or self._closing:
            return
        self._direct.append(_encode_frame(payload))
        self._wake_writer()

    async def _send_raw(self, encoded: str) -> None:
        """Send the encoded frame as text or decode it for a JSON-only socket."""
        if self._send_text is not None:
            await self._send_text(encoded)
        elif self._send_json is not None:
            await self._send_json(json.loads(encoded))
        else:
            raise TypeError("the socket has neither send_text nor send_json")

    async def _writer_loop(self) -> None:
        """Drain priority direct replies and queued room frames sequentially."""
        loop = asyncio.get_running_loop()
        try:
            while True:
                while self._direct or self._buf:
                    encoded = self._direct.popleft() if self._direct else self._buf.popleft()
                    try:
                        async with asyncio.timeout(self._send_timeout_s):
                            await self._send_raw(encoded)
                    except asyncio.CancelledError:
                        raise
                    except Exception:
                        self._closed = True
                        self._direct.clear()
                        self._buf.clear()
                        self._on_dead()
                        return
                if self._closing:
                    self._closed = True
                    return
                waiter = loop.create_future()
                self._waiter = waiter
                await waiter
        except asyncio.CancelledError:
            self._closed = True
            self._waiter = None
            raise

    async def close(self, *, drain_timeout_s: float = 0.25) -> None:
        """Flush pending direct replies briefly, then stop the background writer task cleanly."""
        self._closing = True
        self._buf.clear()
        self._wake_writer()
        task = self._task
        self._task = None
        if task is not None and not task.done():
            if self._direct:
                with contextlib.suppress(TimeoutError, Exception):
                    async with asyncio.timeout(drain_timeout_s):
                        await asyncio.shield(task)
            self._closed = True
            self._waiter = None
            if not task.done():
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        else:
            self._closed = True
            self._waiter = None


# One current mailbox for each account in a room.
_room_clients: dict[str, dict[str, _ClientMailbox]] = {}
# Deferred channel drops. A task that is not referenced can be collected before it runs.
_room_channel_tasks: set[asyncio.Future[Any]] = set()


def _default_session_factory() -> Session:
    """Open a database session on the process-wide engine.

    Import the engine lazily so only a call to ``get_session`` initialises the
    database.
    """
    from fluctara.db.engine import get_session

    return get_session()


# Swappable seam for tests: each message handled by the socket opens one
# session from here, does its work, and closes it.
_session_factory: Callable[[], Session] = _default_session_factory


_db_executor: ThreadPoolExecutor | None = None
_db_executor_workers: int | None = None


def _db_worker_count() -> int:
    """Size the group-session DB offload executor for the active SQL dialect.

    SQLite permits only one concurrent writer, so serialising DB work onto one
    dedicated offload worker thread prevents multi-thread ``SQLITE_BUSY``
    contention and connection-pool file-descriptor growth while still keeping
    every database query off the asyncio event loop. Client-server databases
    such as PostgreSQL run with a bounded four-worker pool.
    """
    if _session_factory is not _default_session_factory:
        return 1
    from fluctara.db.engine import get_engine

    return 1 if get_engine().dialect.name == "sqlite" else 4


def _get_db_executor() -> ThreadPoolExecutor:
    """Return the lazily initialised DB offload executor for ``/ws/group``."""
    global _db_executor, _db_executor_workers
    wanted = _db_worker_count()
    if _db_executor is None or _db_executor_workers != wanted:
        if _db_executor is not None:
            _db_executor.shutdown(wait=False)
        _db_executor = ThreadPoolExecutor(
            max_workers=wanted, thread_name_prefix="fluctara-group-db"
        )
        _db_executor_workers = wanted
    return _db_executor


async def _run_db[**P, T](fn: Callable[P, T], *args: P.args, **kwargs: P.kwargs) -> T:
    """Run one blocking database callable off the asyncio event loop."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_get_db_executor(), lambda: fn(*args, **kwargs))


def reset_db_executor() -> None:
    """Shut down and clear the group-session DB offload executor (for tests and teardown)."""
    global _db_executor, _db_executor_workers
    if _db_executor is not None:
        _db_executor.shutdown(wait=False, cancel_futures=True)
    _db_executor = None
    _db_executor_workers = None


async def _run_mgr[**P, T](
    fn: Callable[Concatenate[GroupRoomManager, P], T],
    *args: P.args,
    **kwargs: P.kwargs,
) -> T:
    """Execute one ``GroupRoomManager`` operation off the asyncio event loop."""

    def _work() -> T:
        """Run the room operation in a worker and close its database session even on error."""
        db = _session_factory()
        try:
            return fn(GroupRoomManager(db=db), *args, **kwargs)
        finally:
            db.close()

    return await asyncio.get_running_loop().run_in_executor(_get_db_executor(), _work)


def _mgr_create_and_join(
    mgr: GroupRoomManager,
    host_uid: str,
    protocol_id: str | None,
    max_p: int,
    visibility: str,
    host_name: str,
) -> GroupRoom:
    """Create a room with its host already seated in one persist step."""
    return mgr.create_room(host_uid, protocol_id, max_p, visibility, host_display_name=host_name)


def _mgr_start_and_fetch(mgr: GroupRoomManager, rid: str, uid: str, lead: int) -> GroupRoom | None:
    """Start ``rid`` when permitted and return its updated snapshot in one mutation."""
    return mgr.start_room_snapshot(rid, uid, lead)


def _mgr_pause_or_resume(mgr: GroupRoomManager, rid: str, uid: str, act: str) -> GroupRoom | None:
    """Pause or resume ``rid`` according to ``act``."""
    return mgr.pause_room(rid, uid) if act == "pause" else mgr.resume_room(rid, uid)


def _mgr_end_if_host(
    mgr: GroupRoomManager, rid: str, uid: str
) -> tuple[str | None, GroupRoom | None]:
    """End ``rid`` when ``uid`` is host; return ``(error, refreshed_room)``."""
    current = mgr.get_room(rid)
    if current is None:
        return "room not found", None
    if current.host_user_id != uid:
        return "only the host can end the room; leave instead", None
    mgr.end_room(rid)
    return None, mgr.refresh_room(rid)


def _mgr_room_member_ids(mgr: GroupRoomManager, rid: str) -> frozenset[str] | None:
    """Return the authoritative member IDs for ``rid``, or ``None`` if deleted."""
    current = mgr.get_room(rid)
    if current is None:
        return None
    return frozenset(p.user_id for p in current.participants)


def _mgr_membership_state(
    mgr: GroupRoomManager, rid: str, uid: str
) -> tuple[bool, frozenset[str] | None]:
    """Check whether ``uid`` is still seated in ``rid`` and return current members."""
    current = mgr.get_room(rid)
    if current is None:
        return False, None
    members = frozenset(p.user_id for p in current.participants)
    return (uid in members), members


async def _register_room_client(room_id: str, user_id: str, client: _ClientMailbox) -> None:
    """Attach a socket to ``room_id`` and subscribe its sharded Redis channel if first."""
    client.left_room = False
    existing = _room_clients.get(room_id)
    first = not existing
    _room_clients.setdefault(room_id, {})[user_id] = client
    if first:
        await backplane.subscribe_room(room_id)


async def _unregister_room_client(room_id: str, user_id: str, *, left: bool = False) -> bool:
    """Detach ``user_id`` from ``room_id`` and unsubscribe its sharded channel if empty."""
    clients = _room_clients.get(room_id)
    if clients is None:
        return False
    removed_client = clients.pop(user_id, None)
    if left and removed_client is not None:
        removed_client.left_room = True
    if not clients:
        _room_clients.pop(room_id, None)
        await backplane.unsubscribe_room(room_id)
    return removed_client is not None


def _apply_remote_departure(clients: dict[str, _ClientMailbox], payload: dict[str, Any]) -> None:
    """Evict only an explicit departure, preserving membership on a presence update."""
    if payload.get("type") == "participant_left" and payload.get("left") is True:
        evicted = clients.pop(str(payload.get("user_id")), None)
        if evicted is not None:
            evicted.left_room = True


async def _local_broadcast_room(
    room_id: str,
    payload: dict[str, Any],
    exclude: str | None = None,
    *,
    member_ids: frozenset[str] | None = None,
) -> None:
    """Send payload to this worker's clients in a room, optionally excluding one user.

    For protected room traffic (all payloads other than ``room_deleted`` and
    ``participant_left``), every live :class:`_ClientMailbox` recipient is checked
    against the authoritative database member set (either supplied from the caller's
    just-completed DB query or fetched off-loop via :func:`_run_mgr`). Any socket
    whose account left the room—even if a transient Redis leave broadcast was
    dropped during a pub/sub interruption—is evicted locally and receives nothing.
    """
    clients = _room_clients.get(room_id, {})
    msg_type = payload.get("type")
    _apply_remote_departure(clients, payload)
    verify_members = bool(clients) and msg_type not in ("room_deleted", "participant_left")
    authorized: frozenset[str] | None = member_ids
    if verify_members and authorized is None:
        authorized = await _run_mgr(_mgr_room_member_ids, room_id)
    encoded: str | None = None
    dead: list[str] = []
    for uid, client in list(clients.items()):
        if verify_members and (authorized is None or uid not in authorized):
            client.left_room = True
            dead.append(uid)
            continue
        if uid == exclude:
            continue
        if encoded is None:
            encoded = _encode_frame(payload)
        if not client.enqueue_text(encoded):
            dead.append(uid)
    for uid in dead:
        clients.pop(uid, None)
    if msg_type == "room_deleted" or not clients:
        # Deleted or every local socket failed: release room slot and sharded channel.
        _room_clients.pop(room_id, None)
        await backplane.unsubscribe_room(room_id)
    if encoded is not None:
        # Yield once so recipient writer tasks flush promptly under pipelined broadcasts.
        await asyncio.sleep(0)


async def _broadcast_room(
    room_id: str,
    payload: dict[str, Any],
    exclude: str | None = None,
    *,
    member_ids: frozenset[str] | None = None,
) -> None:
    """Send payload to all connected clients in a room, optionally excluding one user.

    Delivers to this worker's sockets, then relays through the Redis backplane
    (a no-op unless ``FLUCTARA_REDIS_URL`` is configured) so participants whose
    sockets live on other workers receive it too.
    """
    await _local_broadcast_room(room_id, payload, exclude, member_ids=member_ids)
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


async def _project_room(
    room_id: str,
    signal: dict[str, Any],
    *,
    room: GroupRoom | None = None,
) -> None:
    """Send each of this worker's members in the room their own view of ``signal``.

    When ``room`` is not supplied (remote backplane signals and score/feeling
    updates), the room is read fresh from the database through
    :meth:`~fluctara.sessions.group.GroupRoomManager.refresh_room` (a release due now
    happens first), so a share lowered or a choice withdrawn before this worker projects
    is honoured, and a socket whose account is no longer a member receives nothing
    and is evicted locally.
    """
    clients = _room_clients.get(room_id, {})
    if not clients:
        return
    if room is None:
        room = await _run_mgr(GroupRoomManager.refresh_room, room_id)
    if room is None:
        return
    dead: list[str] = []
    for uid, client in list(clients.items()):
        if not room.has_member(uid):
            client.left_room = True
            dead.append(uid)
            continue
        payload = _projection(room, uid, signal)
        if payload is None:
            continue
        if not client.enqueue_text(_encode_frame(payload)):
            dead.append(uid)
    for uid in dead:
        clients.pop(uid, None)
    if not clients:
        _room_clients.pop(room_id, None)
        await backplane.unsubscribe_room(room_id)


async def _signal_room(
    room_id: str,
    signal: dict[str, Any],
    *,
    room: GroupRoom | None = None,
) -> None:
    """Project ``signal`` on this worker and publish it, score-free, for the others."""
    if room is None:
        await _project_room(room_id, signal)
    else:
        await _project_room(room_id, signal, room=room)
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
        member_ids=frozenset(p.user_id for p in room.participants),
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
        member_ids=frozenset(p.user_id for p in room.participants),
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
        member_ids=frozenset(p.user_id for p in room.participants),
    )


async def announce_ended(
    room_id: str,
    reason: str | None = None,
    *,
    room: GroupRoom | None = None,
) -> None:
    """Tell every connected member that the room ended, each with their own average.

    Used by the socket and by the REST routes, so a room ended over REST reaches the
    sockets too. ``reason`` (e.g. ``"host_left"``) is passed on when given.
    """
    signal: dict[str, Any] = {"event": "ended"}
    if reason is not None:
        signal["reason"] = reason
    await _signal_room(room_id, signal, room=room)


async def announce_left(room_id: str, user_id: str) -> None:
    """Tell the others ``user_id`` left; every worker stops delivering to that account.

    The ``"left": true`` marks an explicit leave; a dropped socket's ``participant_left``
    has none and only reports presence (the seat stays).
    """
    await _unregister_room_client(room_id, user_id, left=True)
    await _broadcast_room(room_id, {"type": "participant_left", "user_id": user_id, "left": True})


async def announce_leave(room: GroupRoom, user_id: str, ended_now: bool) -> None:
    """Announce the outcome of :meth:`GroupRoomManager.leave_room` for ``user_id``.

    The leaver's socket stops receiving; a leave that ended the room is a
    ``session_ended`` with ``reason: "host_left"``, any other a ``participant_left``.
    """
    await _unregister_room_client(room.room_id, user_id, left=True)
    if ended_now:
        await announce_ended(room.room_id, "host_left", room=room)
    else:
        await announce_left(room.room_id, user_id)


def _metrics_drop_observer(ws: WebSocket) -> Callable[[], None] | None:
    """Return a callback counting one dropped frame in the app's metrics registry.

    The registry exists on ``app.state.metrics`` only when ``/metrics`` is enabled;
    without it the mailbox keeps only the process-local total.
    """
    registry = getattr(ws.app.state, "metrics", None)
    if registry is None:
        return None

    def _record_drop() -> None:
        """Count a discarded broadcast against the group session socket path."""
        registry.inc_ws_dropped_messages(GROUP_SESSION_PATH)

    return _record_drop


@dataclass
class _GroupConnection:
    """Per-socket state shared by the receive loop, the action handlers and teardown.

    ``user_id`` is always the token subject once set; ``room_id`` is the room this
    socket currently belongs to, cleared when it leaves, is removed or deletes the room.
    """

    auth_user_id: str
    mailbox: _ClientMailbox
    user_id: str | None = None
    room_id: str | None = None

    def refuse(self, message: str) -> None:
        """Send one authored error frame to this socket."""
        self.mailbox.send_direct({"type": "error", "msg": message})

    def joined(self) -> tuple[str, str] | None:
        """Return ``(room_id, user_id)``, or refuse with ``not in a room`` and return ``None``."""
        if self.room_id and self.user_id:
            return self.room_id, self.user_id
        self.refuse("not in a room")
        return None


_ActionHandler = Callable[
    [_GroupConnection, dict[str, Any], frozenset[str] | None], Awaitable[None]
]


def _send_pong(conn: _GroupConnection, msg: dict[str, Any]) -> None:
    """Answer a clock ping with the server time and the client's finite ``t0`` echoed."""
    t0 = msg.get("t0")
    conn.mailbox.send_direct(
        {
            "type": "pong",
            "t0": t0
            if isinstance(t0, (int, float)) and not isinstance(t0, bool) and math.isfinite(t0)
            else None,
            "server_ms": epoch_ms(datetime.now(UTC)),
        }
    )


async def _current_members(conn: _GroupConnection, action: Any) -> frozenset[str] | None:
    """Revalidate room membership against the database before a room action.

    A socket the room no longer lists (a missed Redis leave broadcast, an eviction)
    leaves the room locally, so the action then fails closed with ``not in a room``.
    Returns the authoritative member set when the room still exists.
    """
    if not (conn.room_id and conn.user_id) or action in ("create", "join"):
        return None
    if conn.mailbox.left_room:
        # Already evicted locally or via backplane: this socket is no longer in it.
        conn.room_id = None
        return None
    still_member, room_members = await _run_mgr(_mgr_membership_state, conn.room_id, conn.user_id)
    if room_members is not None and not still_member:
        # Fail closed against authoritative DB even when a Redis leave
        # broadcast was missed during a pub/sub interruption.
        await _unregister_room_client(conn.room_id, conn.user_id, left=True)
        conn.room_id = None
    return room_members


def _holds_presence(room_id: str, user_id: str, mailbox: _ClientMailbox) -> bool:
    """Tell whether ``mailbox`` is the socket that the room delivers to for this account."""
    return _room_clients.get(room_id, {}).get(user_id) is mailbox


async def _release_presence(room_id: str, user_id: str, mailbox: _ClientMailbox) -> None:
    """Drop the presence of ``mailbox`` in ``room_id`` and tell the others; the seat stays.

    Nothing happens when a leave already removed this socket or when another tab of the
    account has taken its place meanwhile. The room's entry goes once no socket is left in
    it, which also unsubscribes its backplane channel.
    """
    if not _holds_presence(room_id, user_id, mailbox):
        return
    still_here = await _unregister_room_client(room_id, user_id)
    if still_here and room_id in _room_clients:
        asyncio.ensure_future(
            _broadcast_room(room_id, {"type": "participant_left", "user_id": user_id})
        )


async def _leave_previous_room(conn: _GroupConnection, new_room_id: str) -> None:
    """Release this socket's presence in the room it moves away from to ``new_room_id``.

    Called only once a create or join has been accepted, so a refusal keeps the socket
    where it was. Joining the same room releases nothing. Only this socket's own entry is
    released, never another socket of the same account; a local eviction has already
    removed that entry. A membership the database no longer holds clears its entry
    without telling the room, because the room already saw that member go.
    """
    previous, user_id = conn.room_id, conn.user_id
    if not (previous and user_id) or previous == new_room_id:
        return
    if not _holds_presence(previous, user_id, conn.mailbox):
        return
    still_member, _members = await _run_mgr(_mgr_membership_state, previous, user_id)
    if not _holds_presence(previous, user_id, conn.mailbox):
        # Another tab of the account joined that room while the database answered.
        return
    if still_member:
        # The moving socket is unregistered before the frame goes out, so it never
        # receives its own departure after it has entered the new room.
        await _release_presence(previous, user_id, conn.mailbox)
    else:
        await _unregister_room_client(previous, user_id, left=True)


async def _action_create(
    conn: _GroupConnection, msg: dict[str, Any], _members: frozenset[str] | None
) -> None:
    """Create a room hosted by the token subject and join this socket to it."""
    requested = msg.get("user_id")
    if requested is not None and requested != conn.auth_user_id:
        conn.refuse("forbidden user_id")
        return
    conn.user_id = conn.auth_user_id
    protocol_id = msg.get("protocol_id")
    max_p = msg.get("max_participants", MAX_PARTICIPANTS)
    if (
        not isinstance(max_p, int)
        or isinstance(max_p, bool)
        or not MIN_PARTICIPANTS <= max_p <= MAX_PARTICIPANTS
    ):
        conn.refuse(f"max_participants must be {MIN_PARTICIPANTS} to {MAX_PARTICIPANTS}")
        return
    visibility = msg.get("visibility", RoomVisibility.INVITE.value)
    if not isinstance(visibility, str) or visibility not in ROOM_VISIBILITIES:
        conn.refuse(f"visibility must be one of: {', '.join(sorted(ROOM_VISIBILITIES))}")
        return
    host_name = msg.get("display_name", "Host")
    if not isinstance(host_name, str):
        conn.refuse("display_name must be a string")
        return
    room = await _run_mgr(
        _mgr_create_and_join, conn.user_id, protocol_id, max_p, visibility, host_name
    )
    await _leave_previous_room(conn, room.room_id)
    conn.room_id = room.room_id
    await _register_room_client(conn.room_id, conn.user_id, conn.mailbox)
    conn.mailbox.send_direct(
        {
            "type": "room_created",
            "room_id": conn.room_id,
            "protocol_id": protocol_id,
            "max_participants": max_p,
            "join_code": room.join_code,
        }
    )


async def _join_snapshot(conn: _GroupConnection, msg: dict[str, Any]) -> GroupRoom | None:
    """Join by room id or join code; refuse and return ``None`` when neither works."""
    display_name = msg.get("display_name", "")
    rid = msg.get("room_id")
    code = msg.get("code")
    if not isinstance(display_name, str) or not isinstance(rid, str | None):
        conn.refuse("room_id and display_name must be strings")
        return None
    if rid:
        snapshot = await _run_mgr(GroupRoomManager.join_by_id, rid, conn.auth_user_id, display_name)
    elif isinstance(code, str) and code:
        try:
            snapshot = await _run_mgr(
                GroupRoomManager.join_by_code, code, conn.auth_user_id, display_name
            )
        except JoinAttemptsExceededError:
            conn.refuse("too many attempts; try later")
            return None
    else:
        conn.refuse("room_id or code required")
        return None
    if snapshot is None:
        conn.refuse("cannot join room")
    return snapshot


async def _action_join(
    conn: _GroupConnection, msg: dict[str, Any], _members: frozenset[str] | None
) -> None:
    """Join an existing room as the token subject and announce the arrival."""
    requested = msg.get("user_id")
    if requested is not None and requested != conn.auth_user_id:
        conn.refuse("forbidden user_id")
        return
    snapshot = await _join_snapshot(conn, msg)
    if snapshot is None:
        return
    conn.user_id = conn.auth_user_id
    await _leave_previous_room(conn, snapshot.room_id)
    conn.room_id = snapshot.room_id
    await _register_room_client(conn.room_id, conn.user_id, conn.mailbox)
    conn.mailbox.send_direct(
        {
            "type": "joined",
            "room_id": conn.room_id,
            "status": snapshot.status.value,
            "protocol_id": snapshot.protocol_id,
            "intensity": snapshot.intensity,
            **snapshot.timing(datetime.now(UTC)),
        }
    )
    await _broadcast_room(
        conn.room_id,
        {
            "type": "participant_joined",
            "user_id": conn.user_id,
            "display_name": msg.get("display_name", ""),
        },
        exclude=conn.user_id,
        member_ids=frozenset(p.user_id for p in snapshot.participants),
    )


async def _action_start(
    conn: _GroupConnection, msg: dict[str, Any], _members: frozenset[str] | None
) -> None:
    """Start the host's waiting room after the requested lead time."""
    ids = conn.joined()
    if ids is None:
        return
    room_id, user_id = ids
    lead = msg.get("lead_seconds", DEFAULT_LEAD_SECONDS)
    if (
        not isinstance(lead, int)
        or isinstance(lead, bool)
        or not MIN_LEAD_SECONDS <= lead <= MAX_LEAD_SECONDS
    ):
        conn.refuse(f"lead_seconds must be {MIN_LEAD_SECONDS} to {MAX_LEAD_SECONDS}")
        return
    started = await _run_mgr(_mgr_start_and_fetch, room_id, user_id, lead)
    if started is None:
        conn.refuse("cannot start (not host or not waiting)")
        return
    await announce_started(started)


async def _action_evs_update(
    conn: _GroupConnection, msg: dict[str, Any], _members: frozenset[str] | None
) -> None:
    """Record the subject's EVS score under the biometric choice and signal the room."""
    ids = conn.joined()
    if ids is None:
        return
    room_id, user_id = ids
    verify = await _run_db(bind_room_choice, user_id)
    raw_score = msg.get("evs_score")
    if raw_score is None:
        conn.refuse("evs_score required")
        return
    score = valid_evs_score(raw_score)
    if score is None:
        conn.refuse("evs_score must be a number from 0 to 100")
        return
    posted = await _run_mgr(
        GroupRoomManager.post_evs, room_id, user_id, score, verify_choice=verify
    )
    if posted is None:
        return
    await _signal_room(
        room_id, {"event": "evs", "sender_id": user_id, "band_changed": posted.average}
    )
    if posted.synchrony:
        await _signal_room(room_id, {"event": "sync", "sender_id": user_id, "band_changed": True})


def _share_scope(conn: _GroupConnection, msg: dict[str, Any]) -> str | None:
    """Return the requested share scope, or refuse and return ``None`` when it is unknown."""
    scope = msg.get("share")
    if scope in SHARE_SCOPES:
        return str(scope)
    conn.refuse(f"share must be one of: {', '.join(sorted(SHARE_SCOPES))}")
    return None


async def _action_share(
    conn: _GroupConnection, msg: dict[str, Any], _members: frozenset[str] | None
) -> None:
    """Set how the subject's readings are shared; any sharing needs the biometric choice."""
    ids = conn.joined()
    if ids is None:
        return
    room_id, user_id = ids
    scope = _share_scope(conn, msg)
    if scope is None:
        return
    verify = await _run_db(bind_room_choice, user_id) if scope != ShareScope.NONE.value else None
    if not await _run_mgr(
        GroupRoomManager.set_share, room_id, user_id, scope, verify_choice=verify
    ):
        conn.refuse("not in a room")
        return
    conn.mailbox.send_direct({"type": "share_set", "share": scope})


async def _action_self_report_share(
    conn: _GroupConnection, msg: dict[str, Any], _members: frozenset[str] | None
) -> None:
    """Set how the subject's self-reported feeling is shared."""
    ids = conn.joined()
    if ids is None:
        return
    room_id, user_id = ids
    scope = _share_scope(conn, msg)
    if scope is None:
        return
    if not await _run_mgr(GroupRoomManager.set_self_report_share, room_id, user_id, scope):
        conn.refuse("not in a room")
        return
    conn.mailbox.send_direct({"type": "self_report_share_set", "share": scope})


async def _action_feeling(
    conn: _GroupConnection, msg: dict[str, Any], _members: frozenset[str] | None
) -> None:
    """Store the subject's calm and alert self-report and announce a band change."""
    ids = conn.joined()
    if ids is None:
        return
    room_id, user_id = ids
    try:
        changed = await _run_mgr(
            GroupRoomManager.store_feeling,
            room_id,
            user_id,
            msg.get("calm"),
            msg.get("alert"),
        )
    except ValueError as exc:
        conn.refuse(str(exc))
        return
    if changed is None:
        conn.refuse("the room has ended")
        return
    await announce_feeling(room_id, user_id, changed)


async def _action_chat(
    conn: _GroupConnection, msg: dict[str, Any], members: frozenset[str] | None
) -> None:
    """Broadcast a chat line to the room's current members only."""
    ids = conn.joined()
    if ids is None:
        return
    room_id, user_id = ids
    if members is None or user_id not in members:
        await _unregister_room_client(room_id, user_id, left=True)
        conn.room_id = None
        conn.refuse("not in a room")
        return
    text = msg.get("text", "")
    if not text:
        conn.refuse("text required")
        return
    await _broadcast_room(
        room_id,
        {"type": "chat", "user_id": user_id, "text": text},
        member_ids=members,
    )


async def _action_status(
    conn: _GroupConnection, _msg: dict[str, Any], _members: frozenset[str] | None
) -> None:
    """Send the room's state, roster and the shared group readings this viewer may see."""
    if not conn.room_id:
        conn.refuse("not in a room")
        return
    room = await _run_mgr(GroupRoomManager.refresh_room, conn.room_id)
    if not room:
        conn.refuse("room not found")
        return
    viewer = conn.user_id or ""
    conn.mailbox.send_direct(
        {
            "type": "room_status",
            "room_id": conn.room_id,
            "status": room.status.value,
            "protocol_id": room.protocol_id,
            "intensity": room.intensity,
            "participants": room.roster_for(viewer),
            "group_avg": room.shared_average_for(viewer),
            "group_sync": room.shared_sync_for(viewer),
            **{f"group_{name}": band for name, band in room.shared_feeling_for(viewer).items()},
            **room.timing(datetime.now(UTC)),
        }
    )


async def _action_delete(
    conn: _GroupConnection, _msg: dict[str, Any], _members: frozenset[str] | None
) -> None:
    """Delete the host's waiting or ended room and announce it."""
    ids = conn.joined()
    if ids is None:
        return
    room_id, user_id = ids
    if not await _run_mgr(GroupRoomManager.delete_room, room_id, user_id):
        conn.refuse("only the host can delete a waiting or ended room")
        return
    await announce_deleted(room_id)
    conn.room_id = None


async def _action_adapt(
    conn: _GroupConnection, msg: dict[str, Any], _members: frozenset[str] | None
) -> None:
    """Change the host's running room protocol or intensity after a lead time."""
    ids = conn.joined()
    if ids is None:
        return
    room_id, user_id = ids
    lead = msg.get("lead_seconds", DEFAULT_LEAD_SECONDS)
    if isinstance(lead, bool) or not isinstance(lead, int):
        conn.refuse("lead_seconds must be a whole number")
        return
    try:
        adapted = await _run_mgr(
            GroupRoomManager.adapt_room,
            room_id,
            user_id,
            msg.get("protocol_id"),
            msg.get("intensity"),
            lead,
        )
    except ValueError as exc:
        conn.refuse(str(exc))
        return
    if adapted is None:
        conn.refuse("only the host can adapt a running room")
        return
    await announce_adapted(adapted)


async def _action_pause_or_resume(
    conn: _GroupConnection, msg: dict[str, Any], _members: frozenset[str] | None
) -> None:
    """Pause the host's running room or resume a paused one."""
    ids = conn.joined()
    if ids is None:
        return
    room_id, user_id = ids
    action = msg["action"]
    changed = await _run_mgr(_mgr_pause_or_resume, room_id, user_id, action)
    if changed is None:
        state = "running" if action == "pause" else "paused"
        conn.refuse(f"only the host can {action} a {state} room")
        return
    await announce_pause(changed)


async def _action_end(
    conn: _GroupConnection, _msg: dict[str, Any], _members: frozenset[str] | None
) -> None:
    """End the host's room for everyone."""
    ids = conn.joined()
    if ids is None:
        return
    room_id, user_id = ids
    error, ended_room = await _run_mgr(_mgr_end_if_host, room_id, user_id)
    if error is not None:
        conn.refuse(error)
        return
    await announce_ended(room_id, room=ended_room)


async def _action_leave(
    conn: _GroupConnection, _msg: dict[str, Any], _members: frozenset[str] | None
) -> None:
    """Give up the subject's seat in the room and announce the departure."""
    ids = conn.joined()
    if ids is None:
        return
    left_id, user_id = ids
    outcome = await _run_mgr(GroupRoomManager.leave_room, left_id, user_id)
    conn.room_id = None
    if outcome is None:
        await _unregister_room_client(left_id, user_id)
        conn.refuse("room not found")
        return
    conn.mailbox.send_direct({"type": "left", "room_id": left_id})
    await announce_leave(outcome[0], user_id, outcome[1])


_ACTIONS: dict[str, _ActionHandler] = {
    "create": _action_create,
    "join": _action_join,
    "start": _action_start,
    "evs_update": _action_evs_update,
    "share": _action_share,
    "self_report_share": _action_self_report_share,
    "feeling": _action_feeling,
    "chat": _action_chat,
    "status": _action_status,
    "delete": _action_delete,
    "adapt": _action_adapt,
    "pause": _action_pause_or_resume,
    "resume": _action_pause_or_resume,
    "end": _action_end,
    "leave": _action_leave,
}
"""One handler per client action; the stream only receives, dispatches and tears down."""


def _evict_dead_socket(conn: _GroupConnection) -> None:
    """Drop a socket whose writer died from its room, and the room's channel if now empty."""
    room_id, user_id = conn.room_id, conn.user_id
    if not (
        room_id
        and user_id
        and room_id in _room_clients
        and _room_clients[room_id].get(user_id) is conn.mailbox
    ):
        return
    room = _room_clients[room_id]
    room.pop(user_id, None)
    if room:
        return
    # The last live socket is gone. An explicit disconnect already drops the
    # slot; a dead writer must do the same, or the empty room keeps its channel.
    _room_clients.pop(room_id, None)

    async def _unsubscribe_if_still_empty(dropped: str = room_id) -> None:
        """Release the room subscription unless a local client rejoined before this task ran."""
        # A join in this turn re-registers before the task runs. Its subscribe
        # is a no-op while this channel is still held, so unsubscribing now
        # would drop a live room.
        if dropped in _room_clients:
            return
        await backplane.unsubscribe_room(dropped)

    task = asyncio.ensure_future(_unsubscribe_if_still_empty())
    _room_channel_tasks.add(task)
    task.add_done_callback(_room_channel_tasks.discard)


async def _release_socket(conn: _GroupConnection) -> None:
    """Close the mailbox and drop this socket's presence; the seat stays in the room."""
    await conn.mailbox.close()
    room_id, user_id = conn.room_id, conn.user_id
    if room_id and user_id:
        await _release_presence(room_id, user_id, conn.mailbox)


@router.websocket(GROUP_SESSION_PATH)
async def group_session_stream(ws: WebSocket) -> None:
    """Stream real-time group-session events for the authenticated subject.

    The participant identity is always the token subject (``auth_user_id``), never
    a client-supplied ``user_id``: create and join derive the room member from the
    authenticated socket, and an explicit ``user_id`` that does not match the token
    subject is rejected with ``forbidden user_id``. All database queries run off the
    event loop via :func:`_run_mgr`, and outbound frames flow through a bounded
    per-connection :class:`_ClientMailbox` so a slow client never stalls its room.
    Each action is handled by its entry in :data:`_ACTIONS`.
    """
    auth_user_id = await authenticate_ws(ws)
    if auth_user_id is None:
        return
    conn: _GroupConnection

    def _evict_dead() -> None:
        """Remove this connection from local delivery when its mailbox writer fails."""
        _evict_dead_socket(conn)

    mailbox = _ClientMailbox(ws, on_dead=_evict_dead, on_drop=_metrics_drop_observer(ws))
    conn = _GroupConnection(auth_user_id=auth_user_id, mailbox=mailbox, user_id=auth_user_id)
    mailbox.start()
    try:
        while True:
            msg = await read_command(ws)
            if isinstance(msg, str):
                conn.refuse(msg)
                continue
            action = msg.get("action")
            if action == "ping":
                _send_pong(conn, msg)
                continue
            members = await _current_members(conn, action)
            handler = _ACTIONS.get(action) if isinstance(action, str) else None
            if handler is None:
                conn.refuse(f"unknown action: {action}")
                continue
            try:
                await handler(conn, msg, members)
            except RoomChoiceRequired as exc:
                conn.mailbox.send_direct(biometric_choice_required_frame(exc.reason))
    except WebSocketDisconnect, WebSocketDisconnected:
        pass
    finally:
        await _release_socket(conn)
