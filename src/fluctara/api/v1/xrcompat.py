# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — XR Immersive Compatibility
"""Standalone-compatible /api/v3/xr/* routes for XR immersive sessions.

Thin in-memory layer over the existing FLUCTARA immersive substrate. Routes
match the standalone exact contract.

Authorisation (lead first)
--------------------------
Every ``/api/v3/xr/*`` route sits behind the global authentication middleware,
so ``request.state.user_id`` is always populated. An **XR session is a private,
single-user resource**: the account that starts it owns it (the ``user_id`` is
stamped on the session record), and only that account may end it, configure its
spatial audio, add audio sources, or record and read its eye-tracking (a
biometric stream). Ownership is checked directly against the inline ``user_id``
via :func:`_owned_session`; a session the caller does not own — like one that
does not exist — returns an indistinguishable 404, so the surface never
confirms another user's session or discloses its owner. Eye-tracking is keyed
by session id and inherits the session's ownership.

Social rooms are, by contrast, an **intentionally shared** primitive: any
authenticated account may create a room and any account holding the opaque
``room_id`` may join it (that is the feature). ``/environments`` and
``/status`` are static reference / aggregate data.

Gaze fixations are biometric, so recording them needs the explicit
``PUR-BIOMETRIC`` choice and otherwise answers 403 ``privacy_choice_required``.
Withdrawing the choice drops the fixations recorded for the caller's sessions
(:func:`forget_eye_tracking`); the sessions themselves stay.
"""

from __future__ import annotations

import math
import time
import uuid
from dataclasses import dataclass, field
from threading import RLock
from typing import TYPE_CHECKING, Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id, require_operator
from fluctara.api.v1.privacy import require_biometric_choice

if TYPE_CHECKING:
    from sqlalchemy.orm import Session

router = APIRouter(prefix="/api/v3/xr", tags=["xr"])

_LOCK = RLock()
_sessions: dict[str, dict[str, Any]] = {}
_rooms: dict[str, dict[str, Any]] = {}


@dataclass
class _GazeHistory:
    """Keep the session total and the readings together for withdrawal and erasure."""

    records: list[dict[str, Any]] = field(default_factory=list)
    total_ms: float = 0.0


_eye_records: dict[str, _GazeHistory] = {}

_ENVIRONMENTS = [
    {"env_id": "forest_glade", "name": "Forest Glade", "theme": "nature"},
    {"env_id": "ocean_horizon", "name": "Ocean Horizon", "theme": "water"},
    {"env_id": "mountain_peak", "name": "Mountain Peak", "theme": "elevation"},
    {"env_id": "cosmic_drift", "name": "Cosmic Drift", "theme": "space"},
    {"env_id": "temple_garden", "name": "Temple Garden", "theme": "sacred"},
]


class XRSessionStartRequest(BaseModel):
    """Parameters for starting an account-owned XR immersive session."""

    environment: str = "forest_glade"
    duration_minutes: int = Field(20, ge=5, le=120)


class SpatialAudioRequest(BaseModel):
    """Spherical spatial-audio listener coordinates for an XR session."""

    azimuth: float = Field(0.0, ge=-180.0, le=180.0)
    elevation: float = Field(0.0, ge=-90.0, le=90.0)
    distance: float = Field(1.0, ge=0.1, le=100.0)


class AudioSourceRequest(BaseModel):
    """Parameters for attaching a finite-valued audio source to an XR session."""

    model_config = ConfigDict(allow_inf_nan=False)
    source_type: str = Field("ambient")
    frequency_hz: float = Field(220.0, gt=0.0)
    amplitude: float = Field(0.5, ge=0.0, le=1.0)


class SocialRoomCreateRequest(BaseModel):
    """Parameters for creating a shared multi-participant XR social room."""

    name: str
    max_participants: int = Field(8, ge=1, le=64)


class EyeTrackingRecordRequest(BaseModel):
    """Batch of gaze fixation records submitted for an owned XR session."""

    session_id: str
    fixations: list[dict[str, Any]] = Field(default_factory=list)


def forget_eye_tracking(user_id: str, db: Session) -> int:
    """Drop the gaze fixations recorded for ``user_id``'s sessions; returns how many went.

    The sessions stay: start time, environment and audio settings are not readings. The
    records live in process memory, so ``db`` is not needed.
    """
    del db
    with _LOCK:
        owned = [sid for sid, item in _sessions.items() if item["user_id"] == user_id]
        return sum(len(_eye_records.pop(sid, _GazeHistory()).records) for sid in owned)


def _owned_session(session_id: str, user_id: str) -> dict[str, Any]:
    """Return the caller's session or raise an indistinguishable 404.

    A missing session and another user's session yield the same 404, so the
    surface never confirms the existence of a session the caller does not own.
    Must be called with ``_LOCK`` held.
    """
    session = _sessions.get(session_id)
    if session is None or session["user_id"] != user_id:
        raise HTTPException(404, "Session not found")
    return session


def _open_session(session_id: str, user_id: str) -> dict[str, Any]:
    """Select the caller's live XR session under the lock held through the write.

    Parameters
    ----------
    session_id : str
        Session named by the request.
    user_id : str
        Account identified by the token.

    Returns
    -------
    dict[str, Any]
        The session that can still receive gaze or audio changes.

    Raises
    ------
    HTTPException
        A missing or foreign session returns 404. An ended session returns 409.
    """
    session = _owned_session(session_id, user_id)
    if session["ended_at"] is not None:
        raise HTTPException(409, "This XR session has ended. Start a new session to continue.")
    return session


@router.get("/status")
def xr_status(_operator: str = Depends(require_operator)) -> dict[str, Any]:
    """Report how many XR sessions and rooms run across the platform; operators only."""
    with _LOCK:
        return {
            "service": "XR Immersive",
            "phase": 27,
            "available": True,
            "active_sessions": sum(s["ended_at"] is None for s in _sessions.values()),
            "active_rooms": len(_rooms),
            "environment_count": len(_ENVIRONMENTS),
        }


@router.get("/environments")
def list_environments() -> dict[str, Any]:
    """Return the static catalogue of available XR immersive environments."""
    return {"environments": _ENVIRONMENTS}


@router.get("/environments/{env_id}")
def get_environment(env_id: str) -> dict[str, Any]:
    """Return metadata for ``env_id``, or raise 404 if unknown."""
    for env in _ENVIRONMENTS:
        if env["env_id"] == env_id:
            return env
    raise HTTPException(404, "Environment not found")


@router.post("/session/start")
def start_xr_session(
    request: XRSessionStartRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Create and store a caller-owned XR session in a known environment."""
    if not any(env["env_id"] == request.environment for env in _ENVIRONMENTS):
        raise HTTPException(400, f"Unknown environment: {request.environment}")
    session_id = f"xrs_{uuid.uuid4().hex[:10]}"
    with _LOCK:
        _sessions[session_id] = {
            "session_id": session_id,
            "user_id": user_id,
            "environment": request.environment,
            "duration_minutes": request.duration_minutes,
            "started_at": time.time(),
            "ended_at": None,
            "spatial_position": {"azimuth": 0.0, "elevation": 0.0, "distance": 1.0},
            "audio_sources": [],
        }
        return {
            **_sessions[session_id],
            "audio_sources": _sessions[session_id]["audio_sources"].copy(),
        }


@router.post("/session/{session_id}/end")
def end_xr_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """End the session once and return its original result on retries."""
    with _LOCK:
        session = _owned_session(session_id, user_id)
        if session["ended_at"] is None:
            session["ended_at"] = time.time()
            session["duration_seconds"] = session["ended_at"] - session["started_at"]
        return dict(session)


@router.post("/session/{session_id}/spatial-audio")
def configure_spatial_audio(
    session_id: str,
    request: SpatialAudioRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Update spherical spatial-audio coordinates on the caller's XR session."""
    with _LOCK:
        session = _open_session(session_id, user_id)
        session["spatial_position"] = {
            "azimuth": request.azimuth,
            "elevation": request.elevation,
            "distance": request.distance,
        }
        return {"session_id": session_id, "spatial_position": session["spatial_position"]}


@router.post("/session/{session_id}/audio-source")
def add_audio_source(
    session_id: str,
    request: AudioSourceRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Append a new audio source record to the caller's XR session."""
    with _LOCK:
        session = _open_session(session_id, user_id)
        source = request.model_dump()
        source["source_id"] = f"src_{uuid.uuid4().hex[:8]}"
        session["audio_sources"].append(source)
    return source


@router.post("/social/room/create")
def create_social_room(
    request: SocialRoomCreateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Create a shared XR social room with the caller as initial host and member."""
    room_id = f"room_{uuid.uuid4().hex[:10]}"
    with _LOCK:
        _rooms[room_id] = {
            "room_id": room_id,
            "name": request.name,
            "host_user_id": user_id,
            "max_participants": request.max_participants,
            "participants": [user_id],
            "created_at": time.time(),
        }
    return _rooms[room_id]


@router.post("/social/room/{room_id}/join")
def join_social_room(
    room_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Add the authenticated caller to ``room_id`` if capacity allows."""
    with _LOCK:
        room = _rooms.get(room_id)
        if room is None:
            raise HTTPException(404, "Room not found")
        if len(room["participants"]) >= room["max_participants"]:
            raise HTTPException(409, "Room full")
        if user_id not in room["participants"]:
            room["participants"].append(user_id)
    return room


def _duration_ms(value: object) -> float:
    """Accept numeric strings from older clients without coercing booleans."""
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError
    duration = float(value)
    if not math.isfinite(duration) or duration < 0:
        raise ValueError
    return duration


@router.post("/eye-tracking/record")
def record_eye_tracking(
    request: EyeTrackingRecordRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Record gaze fixations for the caller's session; needs the biometric choice."""
    require_biometric_choice(user_id)
    with _LOCK:
        _open_session(request.session_id, user_id)
        history = _eye_records.get(request.session_id)
        if history is None:
            history = _GazeHistory()
        try:
            durations = [_duration_ms(f.get("duration_ms", 200.0)) for f in request.fixations]
            total_ms = math.fsum([history.total_ms, *durations])
        except (ValueError, OverflowError) as exc:
            raise HTTPException(
                400, "Use finite, non-negative duration_ms values with a finite session total."
            ) from exc
        for fixation, duration in zip(request.fixations, durations, strict=True):
            history.records.append({"timestamp": time.time(), **fixation, "duration_ms": duration})
        history.total_ms = total_ms
        _eye_records[request.session_id] = history
        total = len(history.records)
    return {"recorded": len(request.fixations), "total": total}


@router.get("/eye-tracking/{session_id}/analysis")
def analyze_eye_tracking(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Summarise recorded gaze fixation count and duration for an owned session."""
    with _LOCK:
        _owned_session(session_id, user_id)
        history = _eye_records.get(session_id)
        if not history or not history.records:
            return {"session_id": session_id, "fixation_count": 0, "average_duration_ms": 0.0}
        count = len(history.records)
        total_ms = history.total_ms
    return {
        "session_id": session_id,
        "fixation_count": count,
        "average_duration_ms": round(total_ms / count, 2),
        "total_duration_ms": round(total_ms, 2),
    }


def erase_user_data(user_id: str) -> int:
    """Erase ``user_id``'s XR sessions, hosted rooms, and memberships in other rooms.

    Eye-tracking fixations are cleared first by ``CMP-BIOMETRIC``
    (``forget_eye_tracking``); this hook removes the sessions, any remaining
    eye-tracking buckets for removed sessions, hosted rooms, and room
    memberships under :data:`_LOCK`.
    """
    removed = 0
    with _LOCK:
        owned_sessions = [sid for sid, sess in _sessions.items() if sess.get("user_id") == user_id]
        for sid in owned_sessions:
            del _sessions[sid]
            leftover = _eye_records.pop(sid, _GazeHistory()).records
            removed += 1 + len(leftover)
        hosted_rooms = [rid for rid, room in _rooms.items() if room.get("host_user_id") == user_id]
        for rid in hosted_rooms:
            del _rooms[rid]
            removed += 1
        for room in _rooms.values():
            if user_id in room["participants"]:
                room["participants"].remove(user_id)
                removed += 1
    return removed
