# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WebXR Suite
"""WebXR/VR suite: XR sessions, environments, multi-user rooms, spatial audio, visualisations."""

from __future__ import annotations

import copy
import math
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class WebXRValidationError(ValueError):
    """Raised when a WebXR input field or spatial audio update is invalid."""


class XRSessionType(StrEnum):
    """Supported WebXR presentation session modes."""

    IMMERSIVE_VR = "immersive_vr"
    IMMERSIVE_AR = "immersive_ar"
    INLINE = "inline"


class EnvironmentType(StrEnum):
    """Built-in immersive WebXR environment identifiers."""

    VOID_MEDITATION = "void_meditation"
    COSMIC_JOURNEY = "cosmic_journey"
    NATURE_RETREAT = "nature_retreat"
    OCEAN_DEPTHS = "ocean_depths"
    SACRED_TEMPLE = "sacred_temple"
    CRYSTAL_CAVE = "crystal_cave"
    MOUNTAIN_PEAK = "mountain_peak"
    ABSTRACT_FLOW = "abstract_flow"
    MANDALA_SPACE = "mandala_space"
    CHAKRA_JOURNEY = "chakra_journey"


class VisualizationType(StrEnum):
    """Supported real-time audio-reactive XR visualisation modes."""

    WAVEFORM = "waveform"
    PARTICLES = "particles"
    GEOMETRY = "geometry"
    FREQUENCY_BARS = "frequency_bars"
    SPHERE_PULSE = "sphere_pulse"
    TOROIDAL = "toroidal"
    NEURAL = "neural"
    FRACTAL = "fractal"


@dataclass
class Vector3:
    """Three-dimensional Cartesian coordinate in XR world space."""

    x: float = 0.0
    y: float = 0.0
    z: float = 0.0


@dataclass
class SpatialAudioSource:
    """Positioned spatial-audio emitter attached to an XR session."""

    source_id: str
    position: dict[str, float] = field(default_factory=dict)
    gain: float = 1.0
    frequency_hz: float = 440.0
    active: bool = True


@dataclass
class EnvironmentConfig:
    """Rendering and acoustic parameters for an XR environment."""

    environment: str
    skybox_color: str = "#000000"
    ambient_intensity: float = 0.3
    fog_density: float = 0.0
    particle_count: int = 0
    gravity: float = 0.0
    audio_reverb: float = 0.3


@dataclass
class XRSessionConfig:
    """Configuration options for an XR session."""

    session_type: str = "immersive_vr"
    environment: str = "void_meditation"
    visualization: str = "waveform"
    hand_tracking: bool = False
    eye_tracking: bool = False
    spatial_audio: bool = True
    max_users: int = 1


@dataclass
class XRSession:
    """Active or ended in-memory XR session record."""

    session_id: str
    config: dict[str, Any]
    users: list[str] = field(default_factory=list)
    hand_data: dict[str, Any] = field(default_factory=dict)
    eye_data: dict[str, Any] = field(default_factory=dict)
    biometrics: dict[str, Any] = field(default_factory=dict)
    audio_sources: list[dict[str, Any]] = field(default_factory=list)
    started_at: str = ""
    ended_at: str | None = None


_MUTABLE_AUDIO_SOURCE_FIELDS: frozenset[str] = frozenset(
    {"position", "gain", "frequency_hz", "active"}
)
_POSITION_AXES: frozenset[str] = frozenset({"x", "y", "z"})


def _is_finite_number(value: Any) -> bool:
    """Return True when ``value`` is a non-boolean finite int or float."""
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _validate_audio_source_updates(updates: dict[str, Any]) -> dict[str, Any]:
    """Validate and normalise mutable spatial-audio source fields."""
    validated: dict[str, Any] = {}
    for key, value in updates.items():
        if key not in _MUTABLE_AUDIO_SOURCE_FIELDS:
            raise WebXRValidationError("Unsupported audio source field")
        if key == "gain":
            if not _is_finite_number(value) or float(value) < 0.0:
                raise WebXRValidationError("Audio source gain must be a non-negative finite number")
            validated["gain"] = float(value)
        elif key == "frequency_hz":
            if not _is_finite_number(value) or float(value) <= 0.0:
                raise WebXRValidationError(
                    "Audio source frequency must be a positive finite number"
                )
            validated["frequency_hz"] = float(value)
        elif key == "active":
            if not isinstance(value, bool):
                raise WebXRValidationError("Audio source active flag must be a boolean")
            validated["active"] = value
        else:
            if not isinstance(value, dict) or not set(value).issubset(_POSITION_AXES):
                raise WebXRValidationError("Audio source position must map x, y, z axes to numbers")
            pos: dict[str, float] = {}
            for axis, coord in value.items():
                if not _is_finite_number(coord):
                    raise WebXRValidationError(
                        "Audio source position coordinates must be finite numbers"
                    )
                pos[axis] = float(coord)
            validated["position"] = pos
    return validated


ENVIRONMENT_PRESETS: dict[str, dict[str, Any]] = {
    "void_meditation": dict(
        skybox_color="#0a0a1a",
        ambient_intensity=0.1,
        fog_density=0.0,
        particle_count=200,
        gravity=0.0,
        audio_reverb=0.8,
    ),
    "cosmic_journey": dict(
        skybox_color="#000022",
        ambient_intensity=0.15,
        fog_density=0.01,
        particle_count=5000,
        gravity=0.0,
        audio_reverb=0.6,
    ),
    "nature_retreat": dict(
        skybox_color="#87ceeb",
        ambient_intensity=0.7,
        fog_density=0.02,
        particle_count=300,
        gravity=9.8,
        audio_reverb=0.2,
    ),
    "ocean_depths": dict(
        skybox_color="#001a33",
        ambient_intensity=0.2,
        fog_density=0.05,
        particle_count=1000,
        gravity=0.5,
        audio_reverb=0.7,
    ),
    "sacred_temple": dict(
        skybox_color="#1a0f00",
        ambient_intensity=0.4,
        fog_density=0.01,
        particle_count=100,
        gravity=9.8,
        audio_reverb=0.9,
    ),
    "crystal_cave": dict(
        skybox_color="#0d001a",
        ambient_intensity=0.3,
        fog_density=0.03,
        particle_count=800,
        gravity=9.8,
        audio_reverb=0.85,
    ),
    "mountain_peak": dict(
        skybox_color="#4a90d9",
        ambient_intensity=0.9,
        fog_density=0.04,
        particle_count=50,
        gravity=9.8,
        audio_reverb=0.15,
    ),
    "abstract_flow": dict(
        skybox_color="#1a001a",
        ambient_intensity=0.5,
        fog_density=0.0,
        particle_count=3000,
        gravity=0.0,
        audio_reverb=0.5,
    ),
    "mandala_space": dict(
        skybox_color="#0a0020",
        ambient_intensity=0.35,
        fog_density=0.0,
        particle_count=1500,
        gravity=0.0,
        audio_reverb=0.6,
    ),
    "chakra_journey": dict(
        skybox_color="#0d000d",
        ambient_intensity=0.25,
        fog_density=0.0,
        particle_count=700,
        gravity=0.0,
        audio_reverb=0.7,
    ),
}


class WebXRSuite:
    """In-memory WebXR suite: XR sessions, environments, rooms, spatial audio, tracking."""

    def __init__(self) -> None:
        """Initialise empty in-memory registries for XR sessions and rooms."""
        self._sessions: dict[str, XRSession] = {}
        self._rooms: dict[str, list[str]] = {}

    def list_environments(self) -> list[dict[str, Any]]:
        """Return detached descriptors for all built-in XR environments."""
        return [{"id": k, "environment": k, **v} for k, v in ENVIRONMENT_PRESETS.items()]

    def get_environment(self, env_id: str) -> dict[str, Any] | None:
        """Return a built-in environment preset by identifier, or ``None``."""
        preset = ENVIRONMENT_PRESETS.get(env_id)
        if not preset:
            return None
        return {"id": env_id, "environment": env_id, **preset}

    def list_visualizations(self) -> list[str]:
        """Return all supported XR visualisation mode names."""
        return [v.value for v in VisualizationType]

    def create_session(self, config: dict[str, Any] | None = None) -> XRSession:
        """Create and register a new XR session with optional spatial-audio ring."""
        cfg = copy.deepcopy(config) if config is not None else {}
        sid = uuid.uuid4().hex[:16]
        sources = self._generate_spatial_sources(8) if cfg.get("spatial_audio", True) else []
        session = XRSession(
            session_id=sid,
            config=cfg,
            audio_sources=[asdict(s) for s in sources],
            started_at=datetime.now(UTC).isoformat(),
        )
        self._sessions[sid] = session
        return session

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        """Return a detached dictionary snapshot of an XR session, or ``None``."""
        s = self._sessions.get(session_id)
        return asdict(s) if s else None

    def end_session(self, session_id: str) -> XRSession | None:
        """End an XR session idempotently and evict it from all rooms."""
        s = self._sessions.get(session_id)
        if not s:
            return None
        if s.ended_at is None:
            s.ended_at = datetime.now(UTC).isoformat()
        for _room_id, members in self._rooms.items():
            if session_id in members:
                members.remove(session_id)
        return s

    def list_sessions(self, limit: int = 20) -> list[dict[str, Any]]:
        """Return up to ``limit`` newest XR sessions; non-positive limits return empty."""
        if limit <= 0:
            return []
        ordered = sorted(self._sessions.values(), key=lambda x: x.started_at, reverse=True)
        return [asdict(s) for s in ordered[:limit]]

    # --- Multi-user rooms ---

    def create_room(self, room_name: str) -> dict[str, Any]:
        """Create an empty multi-user room and return its descriptor."""
        rid = uuid.uuid4().hex[:12]
        self._rooms[rid] = []
        return {"room_id": rid, "name": room_name, "users": []}

    def join_room(self, room_id: str, session_id: str) -> dict[str, Any] | None:
        """Add ``session_id`` to a room without duplicates, or return ``None``."""
        members = self._rooms.get(room_id)
        if members is None:
            return None
        if session_id not in members:
            members.append(session_id)
        return {"room_id": room_id, "users": list(members)}

    def leave_room(self, room_id: str, session_id: str) -> dict[str, Any] | None:
        """Remove ``session_id`` from a room if present, or return ``None``."""
        members = self._rooms.get(room_id)
        if members is None:
            return None
        if session_id in members:
            members.remove(session_id)
        return {"room_id": room_id, "users": list(members)}

    def get_room_state(self, room_id: str) -> dict[str, Any] | None:
        """Return detached membership and live tracking state for a room."""
        members = self._rooms.get(room_id)
        if members is None:
            return None
        states = {}
        for sid in members:
            s = self._sessions.get(sid)
            if s:
                states[sid] = {
                    "hand_data": copy.deepcopy(s.hand_data),
                    "eye_data": copy.deepcopy(s.eye_data),
                    "biometrics": copy.deepcopy(s.biometrics),
                }
        return {"room_id": room_id, "users": list(members), "states": states}

    def list_rooms(self) -> list[dict[str, Any]]:
        """List all rooms with their current member counts."""
        return [{"room_id": rid, "user_count": len(m)} for rid, m in self._rooms.items()]

    # --- Tracking updates ---

    def update_hand_tracking(self, session_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
        """Store detached hand-tracking state for an XR session, or return ``None``."""
        s = self._sessions.get(session_id)
        if not s:
            return None
        s.hand_data = copy.deepcopy(data)
        return {"session_id": session_id, "hand_data": copy.deepcopy(s.hand_data)}

    def update_eye_tracking(self, session_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
        """Store detached eye-tracking state for an XR session, or return ``None``."""
        s = self._sessions.get(session_id)
        if not s:
            return None
        s.eye_data = copy.deepcopy(data)
        return {"session_id": session_id, "eye_data": copy.deepcopy(s.eye_data)}

    def update_biometrics(self, session_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
        """Store detached biometric telemetry for an XR session, or return ``None``."""
        s = self._sessions.get(session_id)
        if not s:
            return None
        s.biometrics = copy.deepcopy(data)
        return {"session_id": session_id, "biometrics": copy.deepcopy(s.biometrics)}

    # --- Spatial audio ---

    def _generate_spatial_sources(self, count: int) -> list[SpatialAudioSource]:
        sources = []
        for i in range(count):
            angle = 2 * math.pi * i / count
            sources.append(
                SpatialAudioSource(
                    source_id=f"src-{i}",
                    position={
                        "x": round(math.cos(angle), 4),
                        "y": 0.0,
                        "z": round(math.sin(angle), 4),
                    },
                    gain=1.0 / count,
                    frequency_hz=220.0 * (1 + i * 0.25),
                )
            )
        return sources

    def get_audio_sources(self, session_id: str) -> list[dict[str, Any]] | None:
        """Return detached spatial-audio source records for a session, or ``None``."""
        s = self._sessions.get(session_id)
        if not s:
            return None
        return [copy.deepcopy(src) for src in s.audio_sources]

    def update_audio_source(
        self, session_id: str, source_id: str, updates: dict[str, Any]
    ) -> dict[str, Any] | None:
        """Validate and apply mutable field updates to a session spatial-audio source.

        Parameters
        ----------
        session_id : str
            Identifier of the target XR session.
        source_id : str
            Identifier of the spatial-audio source within the session.
        updates : dict[str, Any]
            Mapping of allowed mutable fields (``position``, ``gain``,
            ``frequency_hz``, ``active``).

        Returns
        -------
        dict[str, Any] | None
            Detached updated source dictionary, or ``None`` when the session or
            source does not exist.

        Raises
        ------
        WebXRValidationError
            If ``updates`` contains an unsupported or immutable key (such as
            ``source_id``) or an out-of-range/non-finite field value.
        """
        s = self._sessions.get(session_id)
        if not s:
            return None
        validated = _validate_audio_source_updates(updates)
        for src in s.audio_sources:
            if src["source_id"] == source_id:
                src.update(validated)
                return copy.deepcopy(src)
        return None
