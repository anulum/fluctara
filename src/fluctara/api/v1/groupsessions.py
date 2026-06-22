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
async def end_room(room_id: str) -> Any:
    room = _get_group_mgr().end_room(room_id)
    return asdict(room) if room else {"error": "Room not found"}


@group_router.get("/rooms/{room_id}")
async def get_room(room_id: str) -> Any:
    room = _get_group_mgr().get_room(room_id)
    return asdict(room) if room else {"error": "Room not found"}


@group_router.get("/rooms/{room_id}/evs")
async def group_evs(room_id: str) -> Any:
    avg = _get_group_mgr().group_evs_avg(room_id)
    return {"evs_avg": avg}
