# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — WebXR Suite
"""WebXR/VR suite: XR sessions, environments, multi-user rooms, spatial audio, visualizations."""

from __future__ import annotations

import math
import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class XRSessionType(StrEnum):
    IMMERSIVE_VR = "immersive_vr"
    IMMERSIVE_AR = "immersive_ar"
    INLINE = "inline"


class EnvironmentType(StrEnum):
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
    x: float = 0.0
    y: float = 0.0
    z: float = 0.0


@dataclass
class SpatialAudioSource:
    source_id: str
    position: dict[str, float] = field(default_factory=dict)
    gain: float = 1.0
    frequency_hz: float = 440.0
    active: bool = True


@dataclass
class EnvironmentConfig:
    environment: str
    skybox_color: str = "#000000"
    ambient_intensity: float = 0.3
    fog_density: float = 0.0
    particle_count: int = 0
    gravity: float = 0.0
    audio_reverb: float = 0.3


@dataclass
class XRSessionConfig:
    session_type: str = "immersive_vr"
    environment: str = "void_meditation"
    visualization: str = "waveform"
    hand_tracking: bool = False
    eye_tracking: bool = False
    spatial_audio: bool = True
    max_users: int = 1


@dataclass
class XRSession:
    session_id: str
    config: dict[str, Any]
    users: list[str] = field(default_factory=list)
    hand_data: dict[str, Any] = field(default_factory=dict)
    eye_data: dict[str, Any] = field(default_factory=dict)
    biometrics: dict[str, Any] = field(default_factory=dict)
    audio_sources: list[dict[str, Any]] = field(default_factory=list)
    started_at: str = ""
    ended_at: str | None = None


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
        self._sessions: dict[str, XRSession] = {}
        self._rooms: dict[str, list[str]] = {}

    def list_environments(self) -> list[dict[str, Any]]:
        return [{"id": k, "environment": k, **v} for k, v in ENVIRONMENT_PRESETS.items()]

    def get_environment(self, env_id: str) -> dict[str, Any] | None:
        preset = ENVIRONMENT_PRESETS.get(env_id)
        if not preset:
            return None
        return {"id": env_id, "environment": env_id, **preset}

    def list_visualizations(self) -> list[str]:
        return [v.value for v in VisualizationType]

    def create_session(self, config: dict[str, Any] | None = None) -> XRSession:
        cfg = config or {}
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
        s = self._sessions.get(session_id)
        return asdict(s) if s else None

    def end_session(self, session_id: str) -> XRSession | None:
        s = self._sessions.get(session_id)
        if not s:
            return None
        s.ended_at = datetime.now(UTC).isoformat()
        for _room_id, members in self._rooms.items():
            if session_id in members:
                members.remove(session_id)
        return s

    def list_sessions(self, limit: int = 20) -> list[dict[str, Any]]:
        ordered = sorted(self._sessions.values(), key=lambda x: x.started_at, reverse=True)
        return [asdict(s) for s in ordered[:limit]]

    # --- Multi-user rooms ---

    def create_room(self, room_name: str) -> dict[str, Any]:
        rid = uuid.uuid4().hex[:12]
        self._rooms[rid] = []
        return {"room_id": rid, "name": room_name, "users": []}

    def join_room(self, room_id: str, session_id: str) -> dict[str, Any] | None:
        members = self._rooms.get(room_id)
        if members is None:
            return None
        if session_id not in members:
            members.append(session_id)
        return {"room_id": room_id, "users": members}

    def leave_room(self, room_id: str, session_id: str) -> dict[str, Any] | None:
        members = self._rooms.get(room_id)
        if members is None:
            return None
        if session_id in members:
            members.remove(session_id)
        return {"room_id": room_id, "users": members}

    def get_room_state(self, room_id: str) -> dict[str, Any] | None:
        members = self._rooms.get(room_id)
        if members is None:
            return None
        states = {}
        for sid in members:
            s = self._sessions.get(sid)
            if s:
                states[sid] = {
                    "hand_data": s.hand_data,
                    "eye_data": s.eye_data,
                    "biometrics": s.biometrics,
                }
        return {"room_id": room_id, "users": members, "states": states}

    def list_rooms(self) -> list[dict[str, Any]]:
        return [{"room_id": rid, "user_count": len(m)} for rid, m in self._rooms.items()]

    # --- Tracking updates ---

    def update_hand_tracking(self, session_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
        s = self._sessions.get(session_id)
        if not s:
            return None
        s.hand_data = data
        return {"session_id": session_id, "hand_data": data}

    def update_eye_tracking(self, session_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
        s = self._sessions.get(session_id)
        if not s:
            return None
        s.eye_data = data
        return {"session_id": session_id, "eye_data": data}

    def update_biometrics(self, session_id: str, data: dict[str, Any]) -> dict[str, Any] | None:
        s = self._sessions.get(session_id)
        if not s:
            return None
        s.biometrics = data
        return {"session_id": session_id, "biometrics": data}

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
        s = self._sessions.get(session_id)
        if not s:
            return None
        return s.audio_sources

    def update_audio_source(
        self, session_id: str, source_id: str, updates: dict[str, Any]
    ) -> dict[str, Any] | None:
        s = self._sessions.get(session_id)
        if not s:
            return None
        for src in s.audio_sources:
            if src["source_id"] == source_id:
                src.update(updates)
                return src
        return None
