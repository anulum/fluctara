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
(`GET /rooms/{id}/evs`) and ending a room (`POST /rooms/{id}/end`) are confined
to a member — the host or a joined participant — via `GroupRoom.has_member`:
without it any authenticated account could read another circle's participant
list by room id or terminate a live session it never joined. A non-member and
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

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import get_db

if TYPE_CHECKING:
    from fluctara.sessions.group import GroupRoomManager


group_router = APIRouter(prefix="/api/v1/sessions/group", tags=["group_sessions"])


def _suite(db: Session = Depends(get_db)) -> GroupRoomManager:
    """Request-scoped manager persisting through the request's database session."""
    from fluctara.sessions.group import GroupRoomManager

    return GroupRoomManager(db=db)


class CreateRoomRequest(BaseModel):
    protocol_id: str | None = None
    max_participants: int = Field(default=10, ge=2, le=100)


class JoinRoomRequest(BaseModel):
    display_name: str


#: The wire values of :class:`fluctara.sessions.group.ShareScope` (named here so this module
#: does not import the engine; a test keeps the two equal).
ShareValue = Literal["none", "aggregate", "host", "room"]


class ShareRequest(BaseModel):
    """The caller's sharing choice for their own score in the room."""

    share: ShareValue


@group_router.post("/rooms")
async def create_room(
    req: CreateRoomRequest,
    host_user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    room = mgr.create_room(host_user_id, req.protocol_id, req.max_participants)
    return room.view_for(host_user_id)


@group_router.post("/rooms/{room_id}/join")
async def join_room(
    room_id: str,
    req: JoinRoomRequest,
    user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    ok = mgr.join_room(room_id, user_id, req.display_name)
    return {"joined": ok}


@group_router.post("/rooms/{room_id}/start")
async def start_room(
    room_id: str,
    host_user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    return {"started": mgr.start_room(room_id, host_user_id)}


@group_router.post("/rooms/{room_id}/end")
async def end_room(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    room = mgr.get_room(room_id)
    # The manager returns the post-mutation snapshot; the pre-check snapshot
    # only gates membership and is never echoed back.
    ended = mgr.end_room(room_id) if room is not None and room.has_member(user_id) else None
    if ended is None:
        return {"error": "Room not found"}
    return ended.view_for(user_id)


@group_router.get("/rooms/{room_id}")
async def get_room(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    room = mgr.get_room(room_id)
    if room is None or not room.has_member(user_id):
        return {"error": "Room not found"}
    return room.view_for(user_id)


@group_router.get("/rooms/{room_id}/evs")
async def group_evs(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
    mgr: GroupRoomManager = Depends(_suite),
) -> Any:
    room = mgr.get_room(room_id)
    if room is None or not room.has_member(user_id):
        return {"evs_avg": None}
    return {"evs_avg": room.shared_average_for(user_id)}


@group_router.post("/rooms/{room_id}/share")
async def set_share(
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
    if req.share != "none":
        from fluctara.api.v1.privacy import require_biometric_choice

        require_biometric_choice(user_id)
    if not mgr.set_share(room_id, user_id, req.share):
        return {"error": "Room not found"}
    return {"share": req.share}
