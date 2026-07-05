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

The `GroupSessionManager` engine is imported lazily inside
`_get_group_mgr` so merely importing this module stays lightweight —
the lazy-load contract is covered by
`tests/unit/test_startup.py::test_groupsessions_defers_engine`.
"""

from __future__ import annotations

from dataclasses import asdict
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id

if TYPE_CHECKING:
    from fluctara.sessions.group import GroupSessionManager


group_router = APIRouter(prefix="/api/v1/sessions/group", tags=["group_sessions"])
_group_mgr: GroupSessionManager | None = None


def _get_group_mgr() -> GroupSessionManager:
    global _group_mgr
    if _group_mgr is None:
        from fluctara.sessions.group import GroupSessionManager

        _group_mgr = GroupSessionManager()
    return _group_mgr


class CreateRoomRequest(BaseModel):
    protocol_id: str | None = None
    max_participants: int = Field(default=10, ge=2, le=100)


class JoinRoomRequest(BaseModel):
    display_name: str


@group_router.post("/rooms")
async def create_room(
    req: CreateRoomRequest,
    host_user_id: str = Depends(get_current_user_id),
) -> Any:
    room = _get_group_mgr().create_room(host_user_id, req.protocol_id, req.max_participants)
    return asdict(room)


@group_router.post("/rooms/{room_id}/join")
async def join_room(
    room_id: str,
    req: JoinRoomRequest,
    user_id: str = Depends(get_current_user_id),
) -> Any:
    ok = _get_group_mgr().join_room(room_id, user_id, req.display_name)
    return {"joined": ok}


@group_router.post("/rooms/{room_id}/start")
async def start_room(room_id: str, host_user_id: str = Depends(get_current_user_id)) -> Any:
    return {"started": _get_group_mgr().start_room(room_id, host_user_id)}


@group_router.post("/rooms/{room_id}/end")
async def end_room(room_id: str, user_id: str = Depends(get_current_user_id)) -> Any:
    mgr = _get_group_mgr()
    room = mgr.get_room(room_id)
    if room is None or not room.has_member(user_id):
        return {"error": "Room not found"}
    mgr.end_room(room_id)  # mutates `room` in place (same stored object)
    return asdict(room)


@group_router.get("/rooms/{room_id}")
async def get_room(room_id: str, user_id: str = Depends(get_current_user_id)) -> Any:
    room = _get_group_mgr().get_room(room_id)
    if room is None or not room.has_member(user_id):
        return {"error": "Room not found"}
    return asdict(room)


@group_router.get("/rooms/{room_id}/evs")
async def group_evs(room_id: str, user_id: str = Depends(get_current_user_id)) -> Any:
    mgr = _get_group_mgr()
    room = mgr.get_room(room_id)
    if room is None or not room.has_member(user_id):
        return {"evs_avg": None}
    return {"evs_avg": mgr.group_evs_avg(room_id)}
