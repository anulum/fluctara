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
read its state and join or leave it with a session it owns. Another account's
session id, like an unknown one, is the same 404 as on the session routes, so
nobody can put another account's session in a room or take it out (since
2026-11-24; before, join and leave took any session id).

Persistence: sessions and rooms live in the ORM ``GenericStore`` behind
``Depends(get_db)`` (``ORMXRSessionStore``) — they survive a process restart.
The former module-global dicts lost every session on redeploy.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, BeforeValidator, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.db.deps import Session, get_db
from fluctara.webxr.orm_sessions import ORMXRSessionStore

router = APIRouter(prefix="/api/v1/webxr", tags=["webxr"])


def _reject_bool_number(value: Any) -> Any:
    """Reject JSON booleans before Pydantic float coercion."""
    if isinstance(value, bool):
        raise ValueError("Numeric value must not be a boolean")
    return value


def _non_blank_str(value: Any) -> Any:
    """Trim string values and refuse blank or whitespace-only inputs."""
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped:
            raise ValueError("Value must not be blank")
        return stripped
    return value


_NonBoolFloat = Annotated[float, BeforeValidator(_reject_bool_number)]
_NonBlankStr = Annotated[str, BeforeValidator(_non_blank_str)]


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

    radius: _NonBoolFloat = Field(2.0, ge=0.5, le=10.0, allow_inf_nan=False)
    pattern: Literal["metatron"] = "metatron"


class SessionCreate(BaseModel):
    """Payload for creating an authenticated WebXR session."""

    session_type: _NonBlankStr = Field("immersive_vr", max_length=64)


class RoomCreate(BaseModel):
    """Payload for creating a shared WebXR room."""

    room_name: _NonBlankStr = Field(..., max_length=128)


class RoomAction(BaseModel):
    """Payload identifying the session joining or leaving a WebXR room."""

    session_id: _NonBlankStr = Field(..., max_length=128)


# --- Mapping (Rust-backed) ---


@router.post("/mapping")
async def get_xr_mapping(req: XRMappingRequest) -> Any:
    """Get 3D spatial mapping for immersive geometry.

    The compiled engine computes the nodes; there is no Python floor.

    Parameters
    ----------
    req : XRMappingRequest
        Mapping options supplied by the XR client.

    Returns
    -------
    Any
        Spatial coordinates for the requested immersive layout.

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
    """Return static WebXR capability and spatial-audio metadata."""
    return {"webxr_supported": True, "spatial_audio": "HRTF"}


# --- Environments ---


@router.get("/environments")
async def list_environments() -> Any:
    """List detached descriptors for all native WebXR environments."""
    return {"environments": [dict(env) for env in _environments.values()]}


@router.get("/environments/{env_id}")
async def get_environment(env_id: str) -> Any:
    """Return a detached native WebXR environment descriptor or raise 404."""
    env = _environments.get(env_id)
    if env is None:
        raise HTTPException(404, "Environment not found")
    return dict(env)


# --- Visualizations ---


@router.get("/visualizations")
async def list_visualizations() -> Any:
    """List supported native WebXR sacred-geometry visualisations."""
    return {"visualizations": ["metatron_cube", "flower_of_life", "sri_yantra"]}


# --- Sessions ---


@router.post("/sessions")
def create_session(
    req: SessionCreate | None = None,
    user_id: str = Depends(get_current_user_id),
    store: ORMXRSessionStore = Depends(_store),
) -> Any:
    """Create a persistent WebXR session owned by the authenticated caller."""
    return store.create_session(req.session_type if req else "immersive_vr", user_id)


@router.get("/sessions")
def list_sessions(
    user_id: str = Depends(get_current_user_id),
    store: ORMXRSessionStore = Depends(_store),
) -> Any:
    """List persistent WebXR sessions owned by the authenticated caller."""
    return {"sessions": store.list_sessions(user_id)}


@router.get("/sessions/{session_id}")
def get_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMXRSessionStore = Depends(_store),
) -> Any:
    """Return an owned WebXR session or raise an indistinguishable 404."""
    return _owned_session(store, session_id, user_id)


@router.get("/sessions/{session_id}/audio-sources")
def get_audio_sources(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMXRSessionStore = Depends(_store),
) -> Any:
    """Return spatial-audio sources for an owned WebXR session or raise 404."""
    session = _owned_session(store, session_id, user_id)
    return {"audio_sources": session.get("audio_sources", [])}


@router.post("/sessions/{session_id}/end")
def end_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
    store: ORMXRSessionStore = Depends(_store),
) -> Any:
    """End an owned WebXR session or raise an indistinguishable 404."""
    if store.end_session(session_id, user_id) is None:
        raise HTTPException(404, "Session not found")
    return {"status": "ended", "session_id": session_id}


# --- Rooms ---


@router.post("/rooms")
def create_room(req: RoomCreate, store: ORMXRSessionStore = Depends(_store)) -> Any:
    """Create a persistent shared WebXR room."""
    return store.create_room(req.room_name)


@router.get("/rooms")
def list_rooms(store: ORMXRSessionStore = Depends(_store)) -> Any:
    """List persistent shared WebXR rooms."""
    return {"rooms": store.list_rooms()}


@router.get("/rooms/{room_id}/state")
def get_room_state(room_id: str, store: ORMXRSessionStore = Depends(_store)) -> Any:
    """Return current membership state for a shared WebXR room or raise 404."""
    room = store.get_room(room_id)
    if room is None:
        raise HTTPException(404, "Room not found")
    return room


@router.post("/rooms/{room_id}/join")
def join_room(
    room_id: str,
    req: RoomAction,
    user_id: str = Depends(get_current_user_id),
    store: ORMXRSessionStore = Depends(_store),
) -> Any:
    """Join the caller's own session to a shared WebXR room.

    A session the caller does not own (or that does not exist) is 404 ``Session not
    found``; a missing room is 404 ``Room not found``.
    """
    _owned_session(store, req.session_id, user_id)
    if store.join_room(room_id, req.session_id) is None:
        raise HTTPException(404, "Room not found")
    return {"joined": True, "room_id": room_id}


@router.post("/rooms/{room_id}/leave")
def leave_room(
    room_id: str,
    req: RoomAction,
    user_id: str = Depends(get_current_user_id),
    store: ORMXRSessionStore = Depends(_store),
) -> Any:
    """Take the caller's own session out of a shared WebXR room.

    A session the caller does not own (or that does not exist) is 404 ``Session not
    found``; a missing room is 404 ``Room not found``; leaving a room the session is not
    in changes nothing.
    """
    _owned_session(store, req.session_id, user_id)
    if store.leave_room(room_id, req.session_id) is None:
        raise HTTPException(404, "Room not found")
    return {"left": True, "room_id": room_id}
