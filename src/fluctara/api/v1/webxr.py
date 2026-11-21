# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WebXR API
"""REST endpoints for native WebXR sessions, rooms and spatial mapping.

Authorisation (lead first)
--------------------------
Every ``/api/v1/webxr/*`` route sits behind the global authentication
middleware, so ``request.state.user_id`` is always populated. Spatial mapping,
status, environments and the visualisation catalogue are stateless / static
reference data. A **session** is a per-caller resource: the account that creates
it owns it, recorded in the ``GenericStore.user_id`` column of the ORM store
(kept off the session record so the wire shape is unchanged). Only the owner may
read a session, list it, read its audio sources or end it; a session the caller
does not own — like one that does not exist — is an indistinguishable 404. The
session holds only the caller's own configuration (type / status), not sensitive
data, so the exposure closed here is cross-caller session enumeration, read and
end (tamper/DoS). Rooms are, by contrast, an intentionally shared primitive: any
account may create a room and any account holding the opaque ``room_id`` may
join, leave or read its state.

Persistence: sessions and rooms live in the ORM ``GenericStore`` behind
``Depends(get_db)`` (``ORMXRSessionStore``) — they survive a process restart.
The former module-global dicts lost every session on redeploy.
"""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.webxr.orm_sessions import ORMXRSessionStore

router = APIRouter(prefix="/api/v1/webxr", tags=["webxr"])


def _store(db: Session = Depends(get_db)) -> ORMXRSessionStore:
    return ORMXRSessionStore(db=db)


_environments: dict[str, dict[str, Any]] = {
    "metatron_cave": {
        "id": "metatron_cave",
        "name": "Metatron Cave",
        "type": "immersive_vr",
        "spatial_audio": True,
    },
    "sacred_geometry_lab": {
        "id": "sacred_geometry_lab",
        "name": "Sacred Geometry Lab",
        "type": "augmented_reality",
        "spatial_audio": True,
    },
}


def _owned_session(store: ORMXRSessionStore, session_id: str, user_id: str) -> dict[str, Any]:
    """Return the caller's session or raise an indistinguishable 404.

    A missing session and another user's session yield the same 404, so the
    surface never confirms the existence of a session the caller does not own.
    """
    session = store.get_session(session_id, user_id)
    if session is None:
        raise HTTPException(404, "Session not found")
    return session


class XRMappingRequest(BaseModel):
    """A spatial mapping request; the engine maps the Metatron pattern only.

    Another pattern is refused with 422 naming ``metatron``, instead of being echoed
    back over Metatron nodes.
    """

    radius: float = Field(2.0, ge=0.5, le=10.0)
    pattern: Literal["metatron"] = "metatron"


class SessionCreate(BaseModel):
    session_type: str = "immersive_vr"


class RoomCreate(BaseModel):
    room_name: str


class RoomAction(BaseModel):
    session_id: str


# --- Mapping (Rust-backed) ---


@router.post("/mapping")
async def get_xr_mapping(req: XRMappingRequest) -> Any:
    """Get 3D spatial mapping for immersive geometry.

    The compiled engine computes the nodes; there is no Python floor.

    Raises
    ------
    HTTPException
        503 with the shared audio engine refusal when the engine is not installed,
        instead of a 200 that carries an error.
    """
    try:
        from fluctara_engine import py_map_metatron_xr
    except ImportError:
        from fluctara.api.v1.audio import ENGINE_UNAVAILABLE

        raise HTTPException(status_code=503, detail=ENGINE_UNAVAILABLE) from None
    nodes = py_map_metatron_xr(req.radius)
    return {"pattern": req.pattern, "nodes": nodes}


@router.get("/status")
async def get_xr_status() -> Any:
    return {"webxr_supported": True, "spatial_audio": "HRTF"}


# --- Environments ---


@router.get("/environments")
async def list_environments() -> Any:
    return {"environments": list(_environments.values())}


@router.get("/environments/{env_id}")
async def get_environment(env_id: str) -> Any:
    if env_id not in _environments:
        raise HTTPException(404, "Environment not found")
    return _environments[env_id]


# --- Visualizations ---


@router.get("/visualizations")
async def list_visualizations() -> Any:
    return {"visualizations": ["metatron_cube", "flower_of_life", "sri_yantra"]}


# --- Sessions ---


@router.post("/sessions")
async def create_session(
    req: SessionCreate | None = None,
    user_id: str = Depends(get_current_user_id),
    store: ORMXRSessionStore = Depends(_store),
) -> Any:
    return store.create_session(req.session_type if req else "immersive_vr", user_id)


@router.get("/sessions")
async def list_sessions(
    user_id: str = Depends(get_current_user_id),
    store: ORMXRSessionStore = Depends(_store),
) -> Any:
    return {"sessions": store.list_sessions(user_id)}


@router.get("/sessions/{session_id}")
async def get_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMXRSessionStore = Depends(_store),
) -> Any:
    return _owned_session(store, session_id, user_id)


@router.get("/sessions/{session_id}/audio-sources")
async def get_audio_sources(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMXRSessionStore = Depends(_store),
) -> Any:
    session = _owned_session(store, session_id, user_id)
    return {"audio_sources": session.get("audio_sources", [])}


@router.post("/sessions/{session_id}/end")
async def end_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMXRSessionStore = Depends(_store),
) -> Any:
    if store.end_session(session_id, user_id) is None:
        raise HTTPException(404, "Session not found")
    return {"status": "ended", "session_id": session_id}


# --- Rooms ---


@router.post("/rooms")
async def create_room(req: RoomCreate, store: ORMXRSessionStore = Depends(_store)) -> Any:
    return store.create_room(req.room_name)


@router.get("/rooms")
async def list_rooms(store: ORMXRSessionStore = Depends(_store)) -> Any:
    return {"rooms": store.list_rooms()}


@router.get("/rooms/{room_id}/state")
async def get_room_state(room_id: str, store: ORMXRSessionStore = Depends(_store)) -> Any:
    room = store.get_room(room_id)
    if room is None:
        raise HTTPException(404, "Room not found")
    return room


@router.post("/rooms/{room_id}/join")
async def join_room(
    room_id: str, req: RoomAction, store: ORMXRSessionStore = Depends(_store)
) -> Any:
    if store.join_room(room_id, req.session_id) is None:
        raise HTTPException(404, "Room not found")
    return {"joined": True, "room_id": room_id}


@router.post("/rooms/{room_id}/leave")
async def leave_room(
    room_id: str, req: RoomAction, store: ORMXRSessionStore = Depends(_store)
) -> Any:
    if store.leave_room(room_id, req.session_id) is None:
        raise HTTPException(404, "Room not found")
    return {"left": True, "room_id": room_id}
