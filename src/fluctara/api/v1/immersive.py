# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Immersive
"""REST endpoints for immersive experiences (spatial audio, noise, journeys).

Authorisation (lead first)
--------------------------
Every ``/api/v1/immersive/*`` route sits behind the global authentication
middleware, so ``request.state.user_id`` is always populated. Noise generation,
spatial computation and the journey catalogue are stateless / static reference
data. An immersive **session** is, by contrast, a per-caller resource: the
account that starts it owns it, recorded in the module-level ``_session_owner``
side map (kept off the ``ImmersiveSession`` record so the wire shape is
unchanged — the record is serialised wholesale). Only the owner may stop a
session or see it listed; a session the caller does not own — like one that does
not exist — is an indistinguishable 404. The session carries only the caller's
own experience configuration (journey / spatial / noise), not sensitive data, so
the exposure closed here is cross-caller session enumeration and stop
(tamper/DoS), but the ownership boundary is enforced regardless.

The store is the in-memory ``ImmersiveSuite`` singleton (:func:`_get_inmem`);
persistent ORM backing (via ``fluctara.immersive.orm_scenes``) is a pending
architectural task and is not wired here.
"""

from __future__ import annotations

from dataclasses import asdict
from threading import Lock
from typing import TYPE_CHECKING, Any, Literal, cast

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, JsonValue

from fluctara.api.v1.deps import ListLimit, get_current_user_id

if TYPE_CHECKING:
    from fluctara.immersive.suite import ImmersiveSession, ImmersiveSuite

router = APIRouter(prefix="/api/v1/immersive", tags=["immersive"])


_inmem: ImmersiveSuite | None = None

# session_id -> owning account (request.state.user_id). Held beside the engine
# so the serialised ImmersiveSession record stays wire-identical.
_session_owner: dict[str, str] = {}
_session_lock = Lock()
_suite_lock = Lock()


def _get_inmem() -> ImmersiveSuite:
    """Construct one catalogue per process, even on concurrent first requests."""
    global _inmem
    with _suite_lock:
        if _inmem is None:
            from fluctara.immersive.suite import ImmersiveSuite

            _inmem = ImmersiveSuite()
        return _inmem


def erase_user_data(user_id: str) -> int:
    """Remove an account's sessions and their owner-index entries."""
    with _session_lock:
        owned = {session_id for session_id, owner in _session_owner.items() if owner == user_id}
        if not owned:
            return 0
        removed = _get_inmem().erase_sessions(owned)
        for session_id in owned:
            del _session_owner[session_id]
    return removed


#: The colours ``ImmersiveSuite.generate_noise`` shapes, spelt out so that this module
#: keeps the suite's numerical imports lazy; a test holds it equal to ``NoiseColour``.
NoiseColourName = Literal["white", "pink", "brown", "blue", "violet", "grey"]


class NoiseRequest(BaseModel):
    """Choose the noise colour, duration in seconds and peak amplitude for a preview."""

    color: NoiseColourName = "pink"
    duration_s: float = Field(10.0, gt=0, le=300)
    amplitude: float = Field(0.3, ge=0, le=1)


class SpatialRequest(BaseModel):
    """Specify angles in degrees and a relative distance for the stereo preview."""

    model_config = ConfigDict(allow_inf_nan=False)
    azimuth: float = 0.0
    elevation: float = 0.0
    distance: float = 1.0


class SessionStartRequest(BaseModel):
    """Attach an optional journey reference and finite JSON settings to a session."""

    model_config = ConfigDict(allow_inf_nan=False)
    journey_id: str | None = None
    spatial: dict[str, JsonValue] | None = None
    noise: dict[str, JsonValue] | None = None


@router.post("/noise/generate")
def generate_noise(req: NoiseRequest) -> Any:
    """Return sample count, RMS and peak amplitude without storing the generated audio."""
    return _get_inmem().generate_noise(req.color, req.duration_s, req.amplitude)


@router.get("/noise/types")
def noise_types() -> Any:
    """List supported noise colours and their spectral descriptions."""
    return {"types": _get_inmem().get_noise_types()}


@router.post("/spatial/compute")
def compute_spatial(req: SpatialRequest) -> Any:
    """Estimate stereo gains, time delay in microseconds and level difference in decibels."""
    return _get_inmem().compute_spatial(req.azimuth, req.elevation, req.distance)


@router.get("/journeys")
def list_journeys() -> Any:
    """List built-in journeys with identifiers local to this server process."""
    return {"journeys": _get_inmem().list_journeys()}


@router.get("/journeys/{journey_id}")
def get_journey(journey_id: str) -> Any:
    """Look up a journey by its current catalogue ID or return 404."""
    j = _get_inmem().get_journey(journey_id)
    if not j:
        raise HTTPException(404, "Journey not found")
    return j


@router.post("/sessions/start")
def start_session(req: SessionStartRequest, user_id: str = Depends(get_current_user_id)) -> Any:
    """Open a session owned by the authenticated account and return its settings."""
    with _session_lock:
        session = _get_inmem().start_session(req.journey_id, req.spatial, req.noise)
        _session_owner[session.session_id] = user_id
        return asdict(session)


@router.post("/sessions/{session_id}/stop")
def stop_session(session_id: str, user_id: str = Depends(get_current_user_id)) -> Any:
    """Set the end time on an owned session and return 404 for unknown or foreign IDs."""
    with _session_lock:
        if _session_owner.get(session_id) != user_id:
            raise HTTPException(404, "Session not found")
        session = _get_inmem().stop_session(session_id)
        return asdict(cast("ImmersiveSession", session))


@router.get("/sessions")
def list_sessions(limit: ListLimit = 20, user_id: str = Depends(get_current_user_id)) -> Any:
    """Return the caller's immersive sessions, newest first, up to ``limit`` (1–200)."""
    with _session_lock:
        owned = {sid for sid, owner in _session_owner.items() if owner == user_id}
        return {"sessions": _get_inmem().list_sessions(limit, owner_ids=owned)}
