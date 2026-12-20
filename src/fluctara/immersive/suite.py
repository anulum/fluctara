# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Immersive Suite
"""Immersive experience suite: spatial audio, colored noise, ASMR, 3D journeys."""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

import numpy as np

from fluctara.immersive.immersive_audio import NoiseColour, noise_layer


class NoiseColor(StrEnum):
    """Spectral colours exposed by the noise catalogue and accepted by the renderer."""

    WHITE = "white"
    PINK = "pink"
    BROWN = "brown"
    BLUE = "blue"
    VIOLET = "violet"
    GREY = "grey"


class SpatialMode(StrEnum):
    """Motion labels for a spatial configuration."""

    STATIC = "static"
    ROTATING = "rotating"
    PULSING = "pulsing"
    ORBITAL = "orbital"


class JourneyTheme(StrEnum):
    """Journey categories, including themes without a built-in itinerary."""

    OCEAN = "ocean"
    FOREST = "forest"
    MOUNTAIN = "mountain"
    SPACE = "space"
    CAVE = "cave"
    TEMPLE = "temple"
    GARDEN = "garden"


@dataclass
class SpatialConfig:
    """Spatial settings retained with a session.

    Attributes
    ----------
    mode : str
        Motion label, for example ``rotating``.
    azimuth : float
        Source angles in degrees.
    elevation : float
        Source angles in degrees.
    rotation_speed : float
        Revolutions per second.
    distance : float
        Relative source distance. Unit distance gives unity distance gain.
    room_size : float
        Room and reverberation settings carried with the configuration.
    reverb_mix : float
        Room and reverberation settings carried with the configuration.
    """

    mode: str = "rotating"
    azimuth: float = 0.0
    elevation: float = 0.0
    rotation_speed: float = 0.1  # Hz
    distance: float = 1.0
    room_size: float = 0.5
    reverb_mix: float = 0.3


@dataclass
class NoiseConfig:
    """Noise settings retained with a session.

    Attributes
    ----------
    color : str
        Catalogue colour name.
    amplitude : float
        Requested peak magnitude.
    filter_cutoff : float
        Filter setting in hertz. Noise statistics use the colour and amplitude only.
    """

    color: str = "pink"
    amplitude: float = 0.3
    filter_cutoff: float = 1000.0


@dataclass
class Journey:
    """Itinerary with a suite-local ID and an ordered list of waypoints.

    The theme and display title identify the experience. The duration is in
    minutes. Each waypoint may specify a frequency in hertz and an azimuth
    in degrees. Spatial settings and the UTC creation time accompany the route.
    """

    journey_id: str
    theme: str
    title: str
    duration_minutes: int
    waypoints: list[dict[str, Any]] = field(default_factory=list)
    spatial_config: dict[str, Any] = field(default_factory=dict)
    created_at: str = ""


@dataclass
class ImmersiveSession:
    """Live record of a session and its optional journey.

    The spatial and noise dictionaries hold the supplied settings. Start and
    end times are ISO-formatted UTC strings. An open session has no end time.
    """

    session_id: str
    journey_id: str | None = None
    spatial_config: dict[str, Any] = field(default_factory=dict)
    noise_config: dict[str, Any] = field(default_factory=dict)
    started_at: str = ""
    ended_at: str | None = None


_DEFAULT_JOURNEYS: list[dict[str, Any]] = [
    dict(
        theme="ocean",
        title="Deep Ocean Descent",
        duration_minutes=30,
        waypoints=[
            {"name": "Shore", "depth": 0, "frequency": 10.0, "azimuth": 0},
            {"name": "Shallow Reef", "depth": 10, "frequency": 8.0, "azimuth": 90},
            {"name": "Deep Blue", "depth": 50, "frequency": 4.0, "azimuth": 180},
            {"name": "Abyss", "depth": 200, "frequency": 2.0, "azimuth": 270},
            {"name": "Return", "depth": 0, "frequency": 10.0, "azimuth": 360},
        ],
    ),
    dict(
        theme="forest",
        title="Ancient Forest Walk",
        duration_minutes=25,
        waypoints=[
            {"name": "Clearing", "frequency": 12.0, "azimuth": 0},
            {"name": "Stream", "frequency": 8.0, "azimuth": 60},
            {"name": "Old Growth", "frequency": 6.0, "azimuth": 180},
            {"name": "Canopy", "frequency": 7.83, "azimuth": 270},
        ],
    ),
    dict(
        theme="space",
        title="Cosmic Meditation",
        duration_minutes=40,
        waypoints=[
            {"name": "Launch", "frequency": 14.0, "azimuth": 0},
            {"name": "Low Orbit", "frequency": 10.0, "azimuth": 90},
            {"name": "Deep Space", "frequency": 4.0, "azimuth": 180},
            {"name": "Nebula", "frequency": 6.0, "azimuth": 270},
            {"name": "Return", "frequency": 10.0, "azimuth": 360},
        ],
    ),
    dict(
        theme="temple",
        title="Sacred Temple Journey",
        duration_minutes=35,
        waypoints=[
            {"name": "Entrance", "frequency": 7.83, "azimuth": 0},
            {"name": "Hall", "frequency": 6.0, "azimuth": 120},
            {"name": "Inner Sanctum", "frequency": 3.5, "azimuth": 240},
            {"name": "Emergence", "frequency": 10.0, "azimuth": 360},
        ],
    ),
]


class ImmersiveSuite:
    """In-memory immersive suite: coloured-noise generation, spatial audio, journeys, sessions."""

    def __init__(self, sample_rate: int = 44100) -> None:
        """Load the default journeys and use ``sample_rate`` samples per second for noise."""
        self._sr = sample_rate
        self._journeys: dict[str, Journey] = {}
        self._sessions: dict[str, ImmersiveSession] = {}
        self._load_defaults()

    def _load_defaults(self) -> None:
        """Assign suite-local identifiers and UTC creation times to the built-in journeys."""
        for j in _DEFAULT_JOURNEYS:
            jid = f"{j['theme']}-{uuid.uuid4().hex[:6]}"
            self._journeys[jid] = Journey(
                journey_id=jid,
                created_at=datetime.now(UTC).isoformat(),
                theme=str(j["theme"]),
                title=str(j["title"]),
                duration_minutes=int(j["duration_minutes"]),
                waypoints=list(j["waypoints"]),
            )

    def generate_noise(
        self, color: str = "pink", duration_s: float = 10.0, amplitude: float = 0.3
    ) -> dict[str, Any]:
        """Generate ``duration_s`` of noise peaking at ``amplitude``; return its statistics.

        Every colour of :class:`NoiseColor` is shaped by the renderer's own layer,
        :func:`fluctara.immersive.immersive_audio.noise_layer`, so the catalogue,
        these statistics and the rendered audio share one spectrum per colour.

        Parameters
        ----------
        color : str
            Spectral profile of the generated noise.
        duration_s : float
            Length of the rendered signal in seconds.
        amplitude : float
            Signal amplitude before output quantisation.

        Returns
        -------
        dict[str, Any]
            Generated noise and its rendering metadata.

        Notes
        -----
        ``ValueError`` — For a colour that is not in :class:`NoiseColor`.
        """
        colour = NoiseColour(color)
        n = int(self._sr * duration_s)
        layer = noise_layer(colour, np.random.SeedSequence(), n, self._sr)
        signal = layer(0, n) if n else np.zeros(0)
        if n:
            signal = amplitude * signal / (np.max(np.abs(signal)) + 1e-12)
        return {
            "color": colour.value,
            "duration_s": duration_s,
            "samples": n,
            "rms": float(np.sqrt(np.mean(signal**2))) if n else 0.0,
            "peak": float(np.max(np.abs(signal))) if n else 0.0,
        }

    def compute_spatial(
        self, azimuth: float, elevation: float = 0.0, distance: float = 1.0
    ) -> dict[str, Any]:
        """Estimate interaural differences and linear channel gains.

        Parameters
        ----------
        azimuth : float
            Horizontal angle in degrees. Positive sine attenuates the left channel.
        elevation : float
            Vertical angle in degrees, echoed without affecting the horizontal model.
        distance : float
            Relative distance. The inverse-distance factor uses a minimum of 0.1.

        Returns
        -------
        dict[str, Any]
            Input position, time difference in microseconds, level difference in
            decibels and left and right gains. Gains can exceed one at close range.
        """
        az_rad = np.radians(azimuth)
        np.radians(elevation)
        itd_us = 650 * np.sin(az_rad)  # interaural time difference, microseconds
        ild_db = 10 * np.sin(az_rad)  # interaural level difference, dB
        gain_l = 10 ** (-max(0, ild_db) / 20)
        gain_r = 10 ** (-max(0, -ild_db) / 20)
        attenuation = 1.0 / max(distance, 0.1)
        return {
            "azimuth": azimuth,
            "elevation": elevation,
            "distance": distance,
            "itd_us": round(itd_us, 1),
            "ild_db": round(ild_db, 1),
            "gain_l": round(gain_l * attenuation, 4),
            "gain_r": round(gain_r * attenuation, 4),
        }

    def list_journeys(self) -> list[dict[str, Any]]:
        """Return independent dictionaries for the journeys in catalogue order."""
        return [asdict(j) for j in self._journeys.values()]

    def get_journey(self, journey_id: str) -> dict[str, Any] | None:
        """Return a copy of the selected journey, or None for an unknown ID."""
        j = self._journeys.get(journey_id)
        return asdict(j) if j else None

    def start_session(
        self,
        journey_id: str | None = None,
        spatial: dict[str, Any] | None = None,
        noise: dict[str, Any] | None = None,
    ) -> ImmersiveSession:
        """Open a session in this suite and return its live record.

        Parameters
        ----------
        journey_id : str | None
            Optional itinerary reference supplied by the caller.
        spatial : dict[str, Any] | None
            Settings retained by reference when nonempty.
        noise : dict[str, Any] | None
            Settings retained by reference when nonempty.

        Returns
        -------
        ImmersiveSession
            Record with a new session ID and a UTC start timestamp.
        """
        sid = uuid.uuid4().hex[:16]
        session = ImmersiveSession(
            session_id=sid,
            journey_id=journey_id,
            spatial_config=spatial or {},
            noise_config=noise or {},
            started_at=datetime.now(UTC).isoformat(),
        )
        self._sessions[sid] = session
        return session

    def erase_sessions(self, session_ids: set[str]) -> int:
        """Remove the identified sessions and return the number removed."""
        return sum(self._sessions.pop(session_id, None) is not None for session_id in session_ids)

    def stop_session(self, session_id: str) -> ImmersiveSession | None:
        """Set the end time on the stored record and return it, or None if absent.

        The session remains available for listing. A repeated stop sets a new end time.
        """
        s = self._sessions.get(session_id)
        if s:
            s.ended_at = datetime.now(UTC).isoformat()
        return s

    def list_sessions(
        self, limit: int = 20, owner_ids: set[str] | None = None
    ) -> list[dict[str, Any]]:
        """Most-recent sessions, newest first, capped at ``limit``.

        When ``owner_ids`` is given, only sessions whose id is in the set are
        considered before the cap, so a caller sees up to ``limit`` of *their
        own* sessions rather than the global most-recent ones. ``None`` keeps
        the unfiltered behaviour.
        """
        sessions = list(self._sessions.values())
        if owner_ids is not None:
            sessions = [s for s in sessions if s.session_id in owner_ids]
        return [
            asdict(s) for s in sorted(sessions, key=lambda x: x.started_at, reverse=True)[:limit]
        ]

    def get_noise_types(self) -> list[dict[str, Any]]:
        """Return each supported colour and its spectral description in catalogue order."""
        descriptions = {
            "white": "Flat spectrum: equal power per hertz",
            "pink": "Power falls 3 dB per octave (1/f): equal power per octave",
            "brown": "Power falls 6 dB per octave (1/f²): weighted to the lows",
            "blue": "Power rises 3 dB per octave (f): weighted to the highs",
            "violet": "Power rises 6 dB per octave (f²): weighted to the top octaves",
            "grey": "Inverse A-weighting: lifts the bands the ear hears faintly",
        }
        return [
            {"color": c.value, "description": descriptions.get(c.value, "")} for c in NoiseColor
        ]
