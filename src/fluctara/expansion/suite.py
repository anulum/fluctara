# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Expansion Suite
"""Clinical expansion suite.

Pain management, psychedelic therapy, addiction, PTSD, autism, Parkinson.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any


class ExpansionProtocol(StrEnum):
    PAIN_GATE = "pain_gate"
    PSYCHEDELIC_SUPPORT = "psychedelic_support"
    ADDICTION_RECOVERY = "addiction_recovery"
    PTSD_BILATERAL = "ptsd_bilateral"
    AUTISM_SENSORY = "autism_sensory"
    PARKINSON_GAIT = "parkinson_gait"


@dataclass
class ExpansionConfig:
    protocol: str
    intensity: float = 0.5
    duration_minutes: int = 30
    adaptive: bool = True
    params: dict[str, Any] = field(default_factory=dict)


@dataclass
class ExpansionSession:
    session_id: str
    protocol: str
    config: dict[str, Any]
    started_at: str
    user_id: str = ""
    ended_at: str | None = None
    pain_scores: list[float] = field(default_factory=list)
    anxiety_scores: list[float] = field(default_factory=list)
    outcome_notes: str = ""


PROTOCOL_INFO: dict[str, dict[str, Any]] = {
    "pain_gate": {
        "name": "Pain Gate Protocol",
        "description": "Theta-alpha entrainment activating gate control theory of pain",
        "frequency_range": (4.0, 10.0),
        "references": ["Melzack & Wall, Science 1965", "Jensen et al., Pain 2014"],
        "duration_minutes": 25,
    },
    "psychedelic_support": {
        "name": "Psychedelic Therapy Support",
        "description": "Audio environment for ketamine/psilocybin-assisted therapy",
        "frequency_range": (4.0, 8.0),
        "references": ["Carhart-Harris et al., Lancet Psychiatry 2021"],
        "duration_minutes": 60,
    },
    "addiction_recovery": {
        "name": "Addiction Recovery Protocol",
        "description": "Alpha-theta protocol for craving reduction",
        "frequency_range": (6.0, 12.0),
        "references": ["Scott et al., Applied Psychophysiology 2005"],
        "duration_minutes": 30,
    },
    "ptsd_bilateral": {
        "name": "PTSD Bilateral Stimulation",
        "description": "Bilateral audio stimulation for trauma processing",
        "frequency_range": (1.0, 8.0),
        "references": ["Shapiro, EMDR 2001", "van der Kolk, Body Keeps the Score 2014"],
        "duration_minutes": 30,
    },
    "autism_sensory": {
        "name": "Autism Sensory Regulation",
        "description": "Gentle, predictable entrainment for sensory regulation",
        "frequency_range": (7.0, 12.0),
        "references": ["Porges, Safe & Sound Protocol"],
        "duration_minutes": 20,
    },
    "parkinson_gait": {
        "name": "Parkinson Gait Entrainment",
        "description": "Rhythmic auditory stimulation for gait improvement",
        "frequency_range": (1.5, 3.0),  # typical walking cadence Hz
        "references": ["Thaut et al., Movement Disorders 1996"],
        "duration_minutes": 20,
    },
}


class ExpansionSuite:
    """In-memory clinical expansion suite: protocol catalogue, audio params, sessions."""

    def __init__(self, sample_rate: int = 44100):
        self._sr = sample_rate
        self._sessions: dict[str, ExpansionSession] = {}

    def get_protocols(self) -> list[dict[str, Any]]:
        return [{"id": k, **v} for k, v in PROTOCOL_INFO.items()]

    def get_protocol(self, protocol_id: str) -> dict[str, Any] | None:
        info = PROTOCOL_INFO.get(protocol_id)
        return {"id": protocol_id, **info} if info else None

    def generate_audio_params(self, protocol: str, intensity: float = 0.5) -> dict[str, Any]:
        info = PROTOCOL_INFO.get(protocol)
        if not info:
            return {"error": "unknown protocol"}
        freq_range = info["frequency_range"]
        low: float = float(freq_range[0])
        high: float = float(freq_range[1])
        target_hz = low + (high - low) * intensity
        return {
            "protocol": protocol,
            "target_frequency_hz": round(target_hz, 2),
            "carrier_frequency_hz": 200.0,
            "intensity": intensity,
            "duration_minutes": info["duration_minutes"],
        }

    def start_session(
        self, protocol: str, config: dict[str, Any] | None = None, user_id: str = ""
    ) -> ExpansionSession:
        sid = uuid.uuid4().hex[:16]
        session = ExpansionSession(
            session_id=sid,
            protocol=protocol,
            config=config or {},
            started_at=datetime.now(UTC).isoformat(),
            user_id=user_id,
        )
        self._sessions[sid] = session
        return session

    def record_pain_score(
        self, session_id: str, score: float, user_id: str | None = None
    ) -> dict[str, Any] | None:
        s = self._sessions.get(session_id)
        if s is None or (user_id is not None and s.user_id != user_id):
            return None
        s.pain_scores.append(max(0, min(10, score)))
        return {"session_id": session_id, "pain_scores": s.pain_scores}

    def record_anxiety_score(
        self, session_id: str, score: float, user_id: str | None = None
    ) -> dict[str, Any] | None:
        s = self._sessions.get(session_id)
        if s is None or (user_id is not None and s.user_id != user_id):
            return None
        s.anxiety_scores.append(max(0, min(10, score)))
        return {"session_id": session_id, "anxiety_scores": s.anxiety_scores}

    def stop_session(
        self, session_id: str, notes: str = "", user_id: str | None = None
    ) -> ExpansionSession | None:
        s = self._sessions.get(session_id)
        if s is None or (user_id is not None and s.user_id != user_id):
            return None
        s.ended_at = datetime.now(UTC).isoformat()
        s.outcome_notes = notes
        return s

    def get_session(self, session_id: str, user_id: str | None = None) -> dict[str, Any] | None:
        s = self._sessions.get(session_id)
        if s is None or (user_id is not None and s.user_id != user_id):
            return None
        return asdict(s)

    def list_sessions(self, limit: int = 20, user_id: str | None = None) -> list[dict[str, Any]]:
        sessions = list(self._sessions.values())
        if user_id is not None:
            sessions = [s for s in sessions if s.user_id == user_id]
        return [
            asdict(s) for s in sorted(sessions, key=lambda x: x.started_at, reverse=True)[:limit]
        ]
