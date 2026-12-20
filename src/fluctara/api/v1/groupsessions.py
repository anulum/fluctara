# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Group Sessions
"""Group-session room management endpoints.

Single responsibility: multi-participant room lifecycle (create,
join, start, end, read, EVS aggregation). Previously bundled in
`cgp.py`; split per SHARED_CONTEXT rule 10.

Persistence. The `GroupRoomManager` persists rooms through the ORM store
behind `Depends(get_db)`, so a circle survives a process restart and is the
SAME room the `/ws/group` socket serves — the socket builds its per-message
manager over the same store, replacing the two independent module-global
managers that previously made a room created on one surface invisible to the
other.

Authorisation. Every route binds the authenticated caller (the bearer-token
subject), never a body- or path-supplied id. Creating hosts the caller,
joining enrols the caller, and starting is host-only (enforced in the engine).
Reading the roster (`GET /rooms/{id}`), reading the aggregate EVS
(`GET /rooms/{id}/evs`) and leaving (`POST /rooms/{id}/leave`) are confined
to a member — the host or a joined participant — via `GroupRoom.has_member`:
without it any authenticated account could read another circle's participant
list by room id. Ending a room (`POST /rooms/{id}/end`) is the host's alone
(since 2026-11-22; before, any member could end it for everyone); a participant
leaves instead, and the host leaving ends the room. Rooms hold 2 to 10
participants. End and leave are announced to the connected sockets. A room's join
code is shown to its host only; a `friends` room is listed to the host's friends
(`GET /rooms/friends`); the host invites friends (`POST /rooms/{id}/invite`, listed
under `GET /rooms/invitations`). Joining by id admits only members, invited current
friends of the host and, for a `friends` room, any current friend of the host; it uses
the invitation up, and a member already seated is answered `joined` again.
`POST /rooms/join` takes a code in any letter case,
answers unknown, ended and full codes alike, and refuses with 429 after ten failed
codes in ten minutes. The host may pause and resume a running room. A seated
participant chooses whom self-report goes to (`POST /rooms/{id}/self-report-share`)
and checks in while the room runs, is paused or after it ended (`POST
/rooms/{id}/checkin`: calm and alert 1–5, a note of at most 280 characters that
reaches only the host). The host reads every response as shared with the host, with
the released bands, at `GET /rooms/{id}/responses`. A non-member and
a missing room are answered identically (the room's "not found" body / a null
average), so membership is not turned into an existence oracle.

Responses. A participant's EVS score (scored from EEG) is theirs unless they share it:
each chooses ``none`` (default), ``aggregate``, ``host`` or ``room`` via
``POST /rooms/{id}/share``. A room read shows every member's seat but a score only to
whom its owner shares it with, and the average only when at least three participants
share at all (owner decision 2026-11-22) and not exactly one of them is hidden from the
caller, who could otherwise subtract it down to that one score.

The `GroupRoomManager` engine is imported lazily inside the `_suite`
dependency so merely importing this module stays lightweight —
the lazy-load contract is covered by
`tests/unit/test_startup.py::test_groupsessions_defers_engine`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, StrictFloat, StrictInt
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import get_db
from fluctara.refusals import refusal_detail

if TYPE_CHECKING:
    from fluctara.sessions.group import GroupRoomManager


group_router = APIRouter(prefix="/api/v1/sessions/group", tags=["group_sessions"])


def _suite(db: Session = Depends(get_db)) -> GroupRoomManager:
    """Request-scoped manager persisting through the request's database session."""
    from fluctara.sessions.group import GroupRoomManager

    return GroupRoomManager(db=db)


class CreateRoomRequest(BaseModel):
    """A room to open; 2 to 10 participants (the engine's ``MIN_``/``MAX_PARTICIPANTS``)."""

    protocol_id: str | None = None
    max_participants: int = Field(default=10, ge=2, le=10)
    visibility: Literal["invite", "friends"] = "invite"


class InviteRequest(BaseModel):
    """The friend of the host to invite."""

    friend_id: str = Field(min_length=1, max_length=128)


class AdaptRoomRequest(BaseModel):
    """A new protocol (restarts playback after ``lead_seconds``) and / or an intensity 0.5–1.5."""

    protocol_id: str | None = Field(default=None, min_length=1, max_length=128)
    intensity: StrictFloat | StrictInt | None = Field(default=None, ge=0.5, le=1.5)
    lead_seconds: StrictInt = Field(default=5, ge=2, le=30)


class StartRoomRequest(BaseModel):
    """Seconds until playback begins (the engine's ``MIN_``/``MAX_LEAD_SECONDS``)."""

    lead_seconds: int = Field(default=5, ge=2, le=30)


class JoinRoomRequest(BaseModel):
    """Display name under which the caller takes a seat in the room."""

    display_name: str


#: The wire values of :class:`fluctara.sessions.group.ShareScope` (named here so this module
#: does not import the engine; a test keeps the two equal).
ShareValue = Literal["none", "aggregate", "host", "room"]


class JoinByCodeRequest(BaseModel):
    """A room's join code (any letter case) and the name to join under."""

    code: str = Field(min_length=1, max_length=32)
    display_name: str


class ShareRequest(BaseModel):
    """The caller's sharing choice for their own score in the room."""

    share: ShareValue


class CheckInRequest(BaseModel):
    """A check-in: calm and alert 1–5 (whole numbers, not booleans) and a short note.

    The note's limit (280 characters once trimmed) is the engine's; this bound only keeps
    the body small.
    """

    calm: StrictInt | None = Field(default=None, ge=1, le=5)
    alert: StrictInt | None = Field(default=None, ge=1, le=5)
    note: str | None = Field(default=None, max_length=2000)


@group_router.post("/rooms")
def create_room(
    req: CreateRoomRequest,
    host_user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    """Create a group session room hosted by the authenticated caller."""
    room = mgr.create_room(host_user_id, req.protocol_id, req.max_participants, req.visibility)
    return room.view_for(host_user_id)


@group_router.post("/rooms/join")
def join_by_code(
    req: JoinByCodeRequest,
    user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    """Join the room behind a join code; unknown, ended and full codes answer alike.

    Ten failed codes in ten minutes answer 429 until the window moves on.
    """
    from fluctara.sessions.group import JoinAttemptsExceededError

    try:
        room = mgr.join_by_code(req.code, user_id, req.display_name)
    except JoinAttemptsExceededError:
        raise HTTPException(429, "Too many join-code attempts; try later") from None
    if room is None:
        return {"error": "Room not found"}
    return room.view_for(user_id)


@group_router.post("/rooms/{room_id}/join")
def join_room(
    room_id: str,
    req: JoinRoomRequest,
    user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    """Take a seat by room id (members, invited friends, friends of a friends room's host).

    ``joined`` is ``true`` as well for an account already seated in a room that has not
    ended; everyone else joins with the room's code (``POST /rooms/join``).
    """
    return {"joined": mgr.join_by_id(room_id, user_id, req.display_name) is not None}


@group_router.post("/rooms/{room_id}/start")
async def start_room(
    room_id: str,
    req: StartRoomRequest | None = None,
    host_user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    """Start a waiting room ``lead_seconds`` (2 to 30, default 5) from now; the host only.

    Answers ``{"started": true}`` with the room's timing (``starts_at_ms`` on the server
    clock, ``server_ms``, ``countdown_ms``, ``position_ms``) and tells the sockets; else
    ``{"started": false}``.
    """
    lead = req.lead_seconds if req is not None else 5

    def _start() -> Any:
        return mgr.get_room(room_id) if mgr.start_room(room_id, host_user_id, lead) else None

    room = await run_in_threadpool(_start)
    if room is None:
        return {"started": False}
    from datetime import UTC, datetime

    from fluctara.ws.group_session import announce_started

    await announce_started(room)
    return {"started": True, **room.timing(datetime.now(UTC))}


@group_router.get("/history")
def room_history(
    user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    """List the ended rooms the caller hosted or sits in, newest first, as the caller sees them.

    Each with protocol, start, end, member count, the caller's own seat and the bands the
    caller may receive now (from the room's live release state); never another member's
    values. Rooms stay until their host deletes them; leaving an ended room drops it here.
    """
    return {"rooms": mgr.history_for(user_id)}


@group_router.delete("/rooms/{room_id}")
async def delete_room(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    """Delete a waiting or ended room whole — seats, scores, self-report, notes; host only.

    ``{"deleted": false}`` for anyone else, an unknown room, or a room that runs or is
    paused (end it first). Connected members are told (``room_deleted``).
    """
    if not await run_in_threadpool(mgr.delete_room, room_id, user_id):
        return {"deleted": False}
    from fluctara.ws.group_session import announce_deleted

    await announce_deleted(room_id)
    return {"deleted": True}


@group_router.post("/rooms/{room_id}/adapt")
async def adapt_room(
    room_id: str,
    req: AdaptRoomRequest,
    host_user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    """Change a running or paused room's protocol or intensity; the host only.

    A new protocol restarts playback from its beginning ``lead_seconds`` from now (a paused
    room stays paused); an intensity alone keeps it going. Answers ``{"adapted": true}`` with
    the protocol, intensity and timing and tells the sockets; ``{"adapted": false}`` for a
    caller who is not the host or a room that neither runs nor is paused; 422 when neither
    is given.
    """
    try:
        room = await run_in_threadpool(
            mgr.adapt_room,
            room_id,
            host_user_id,
            req.protocol_id,
            req.intensity,
            req.lead_seconds,
        )
    except ValueError as exc:
        raise HTTPException(422, refusal_detail(exc, "Invalid room settings")) from None
    if room is None:
        return {"adapted": False}
    from datetime import UTC, datetime

    from fluctara.ws.group_session import announce_adapted

    await announce_adapted(room)
    return {
        "adapted": True,
        "protocol_id": room.protocol_id,
        "intensity": room.intensity,
        **room.timing(datetime.now(UTC)),
    }


@group_router.post("/rooms/{room_id}/end")
async def end_room(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    """End the room for everyone: the host only; a participant gets told to leave instead.

    A non-member gets the room's not-found body. The connected sockets are told.
    """

    def _end() -> tuple[str | None, Any]:
        room = mgr.get_room(room_id)
        if room is None or not room.has_member(user_id):
            return ("Room not found", None)
        if room.host_user_id != user_id:
            return ("Only the host can end the room; leave instead", None)
        # The manager returns the post-mutation snapshot; the pre-check snapshot
        # only gates membership and is never echoed back.
        ended_room = mgr.end_room(room_id)
        if ended_room is None:
            return ("Room not found", None)
        return (None, ended_room)

    error, ended = await run_in_threadpool(_end)
    if error is not None:
        return {"error": error}
    from fluctara.ws.group_session import announce_ended

    await announce_ended(room_id)
    return ended.view_for(user_id)


@group_router.post("/rooms/{room_id}/pause")
async def pause_room(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    """Pause a running room (host only) and tell the sockets; else the not-found body."""
    room = await run_in_threadpool(mgr.pause_room, room_id, user_id)
    if room is None:
        return {"error": "Room not found"}
    from fluctara.ws.group_session import announce_pause

    await announce_pause(room)
    return room.view_for(user_id)


@group_router.post("/rooms/{room_id}/resume")
async def resume_room(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    """Resume a paused room (host only) and tell the sockets; else the not-found body."""
    room = await run_in_threadpool(mgr.resume_room, room_id, user_id)
    if room is None:
        return {"error": "Room not found"}
    from fluctara.ws.group_session import announce_pause

    await announce_pause(room)
    return room.view_for(user_id)


@group_router.post("/rooms/{room_id}/leave")
async def leave_room(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    """Give up the caller's seat with its score and choice; the host leaving ends the room.

    A non-member gets the room's not-found body. The connected sockets are told.
    """
    outcome = await run_in_threadpool(mgr.leave_room, room_id, user_id)
    if outcome is None:
        return {"error": "Room not found"}
    room, ended_now = outcome
    from fluctara.ws.group_session import announce_leave

    await announce_leave(room, user_id, ended_now)
    return {"left": True, "status": room.status.value}


@group_router.get("/rooms/invitations")
def list_invitations(
    user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    """List the rooms the caller is invited to and may still join (no codes, no rosters)."""
    return {"invitations": mgr.invitations_for(user_id)}


@group_router.get("/rooms/friends")
def list_friends_rooms(
    user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    """List the open ``friends`` rooms hosted by the caller's friends (no codes, no rosters)."""
    return {"rooms": mgr.friends_rooms(user_id)}


@group_router.post("/rooms/{room_id}/invite")
def invite_friend(
    room_id: str,
    req: InviteRequest,
    user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    """Invite a friend of the host; anything else answers the room's not-found body.

    The host only, a current friend only (``/api/v1/gamification/friends``), a room that
    has not ended, at most ``max_participants`` invitations.
    """
    if not mgr.invite(room_id, user_id, req.friend_id):
        return {"error": "Room not found"}
    return {"invited": True}


@group_router.get("/rooms/{room_id}")
def get_room(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    """Return the caller-scoped view of a group room, or the not-found body."""
    room = mgr.get_room(room_id)
    if room is None or not room.has_member(user_id):
        return {"error": "Room not found"}
    return room.view_for(user_id)


@group_router.get("/rooms/{room_id}/responses")
def room_responses(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    """Show the host how the room responds: each member as shared with the host, and bands.

    Only the room's host; anyone else gets the room's not-found body. Each participant
    carries what the host may see — the score under ``share`` ``host`` or ``room``, calm and
    alert under ``self_report_share`` ``host`` or ``room``, and the check-in note under the
    same — and ``null`` otherwise; the bands are the released ones (the read runs the
    release step first) under the same rules as for any viewer. The latest values only; no
    history. Also the room's status and timing.
    """
    from datetime import UTC, datetime

    room = mgr.refresh_room(room_id)
    if room is None or room.host_user_id != user_id:
        return {"error": "Room not found"}
    return {
        "room_id": room.room_id,
        "status": room.status.value,
        "participants": room.roster_for(user_id),
        "group_avg": room.shared_average_for(user_id),
        "group_sync": room.shared_sync_for(user_id),
        **{f"group_{name}": band for name, band in room.shared_feeling_for(user_id).items()},
        **room.timing(datetime.now(UTC)),
    }


@group_router.get("/rooms/{room_id}/evs")
def group_evs(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    """Return the room's released average band as the caller may get it (members only).

    Never the exact average: a band of 5 points, released at most once per 30-second tick
    (the read runs the release step first), ``null`` below three sharers or when it would
    leave exactly one hidden score to subtract. A non-member gets ``null`` like a missing
    room.
    """
    room = mgr.refresh_room(room_id)
    if room is None or not room.has_member(user_id):
        return {"evs_avg": None}
    return {"evs_avg": room.shared_average_for(user_id)}


@group_router.post("/rooms/{room_id}/share")
def set_share(
    room_id: str,
    req: ShareRequest,
    user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    """Choose who may see the caller's own score: ``none``, ``aggregate``, ``host`` or ``room``.

    Anything but ``none`` shares a value scored from EEG, so it needs the ``PUR-BIOMETRIC``
    choice (403 ``privacy_choice_required`` otherwise). A caller who is not a participant
    gets the room's not-found body.
    """
    from fluctara.api.v1.group_choice import bind_room_choice

    verify = bind_room_choice(user_id) if req.share != "none" else None
    if not mgr.set_share(room_id, user_id, req.share, verify_choice=verify):
        return {"error": "Room not found"}
    return {"share": req.share}


@group_router.post("/rooms/{room_id}/self-report-share")
def set_self_report_share(
    room_id: str,
    req: ShareRequest,
    user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    """Choose who may see the caller's calm, alert and note: the same four scopes.

    Self-report is not scored from a body signal, so no biometric choice is needed. The
    note goes at most to the host, never to other members. A caller who is not a
    participant gets the room's not-found body.
    """
    if not mgr.set_self_report_share(room_id, user_id, req.share):
        return {"error": "Room not found"}
    return {"self_report_share": req.share}


@group_router.post("/rooms/{room_id}/checkin")
async def check_in(
    room_id: str,
    req: CheckInRequest,
    user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    """Record the caller's check-in while the room runs, is paused, or after it ended.

    ``checked_in`` is ``false`` for a waiting room; a caller who is not a participant gets
    the room's not-found body; a note over 280 characters or an empty check-in is a 422.
    The connected sockets are told only when calm or alert came with it (never the note,
    and a note alone tells nobody that it was written).
    """

    def _check_in() -> tuple[bool, Any]:
        room = mgr.get_room(room_id)
        if room is None or all(p.user_id != user_id for p in room.participants):
            return (False, None)
        return (True, mgr.check_in(room_id, user_id, req.calm, req.alert, req.note))

    try:
        found, outcome = await run_in_threadpool(_check_in)
    except ValueError as exc:
        raise HTTPException(422, refusal_detail(exc, "Invalid check-in")) from None
    if not found:
        return {"error": "Room not found"}
    if outcome is None:
        return {"checked_in": False}
    if req.calm is not None or req.alert is not None:
        from fluctara.ws.group_session import announce_feeling

        await announce_feeling(room_id, user_id, outcome[1])
    return {"checked_in": True}
