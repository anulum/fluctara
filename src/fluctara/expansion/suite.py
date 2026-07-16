# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Expansion Suite
"""Clinical expansion suite.

Pain management, psychedelic therapy, addiction, PTSD, autism, Parkinson.

Sessions are persistent: the suite composes
:class:`~fluctara.db.persistent.PersistentEngineMixin` (engine ``"expansion"``),
storing one ``session`` entity per run keyed by the session id and owner-scoped
on the ``GenericStore.user_id`` column, so a person's clinical protocol run —
its pain/anxiety score series and outcome notes — survives a restart. Score
appends and the stop transition run through the mixin's atomic ``_mutate``; the
listing fetches the owner's sessions and sorts them by ``started_at`` in code.
With ``db=None`` the in-memory fallback applies (tests/CLI). The protocol
catalogue and the audio-parameter calculator are stateless reference data.
"""

from __future__ import annotations

import uuid
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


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


class ExpansionSuite(PersistentEngineMixin):
    """Persistent clinical expansion suite: protocol catalogue, audio params, sessions."""

    _engine_name = "expansion"

    def __init__(self, sample_rate: int = 44100, db: Session | None = None) -> None:
        self._init_persistent(db)
        self._sr = sample_rate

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
        self._store("session", sid, asdict(session), user_id=user_id)
        return session

    def _append_score(
        self, session_id: str, field_name: str, score: float, user_id: str | None
    ) -> dict[str, Any] | None:
        """Atomically append a clamped score to an owner-scoped session's series."""

        def _apply(s: dict[str, Any]) -> dict[str, Any] | None:
            if user_id is not None and s["user_id"] != user_id:
                return None
            s[field_name].append(max(0, min(10, score)))
            return s

        updated = self._mutate("session", session_id, _apply, user_id=user_id)
        if updated is None:
            return None
        return {"session_id": session_id, field_name: updated[field_name]}

    def record_pain_score(
        self, session_id: str, score: float, user_id: str | None = None
    ) -> dict[str, Any] | None:
        return self._append_score(session_id, "pain_scores", score, user_id)

    def record_anxiety_score(
        self, session_id: str, score: float, user_id: str | None = None
    ) -> dict[str, Any] | None:
        return self._append_score(session_id, "anxiety_scores", score, user_id)

    def stop_session(
        self, session_id: str, notes: str = "", user_id: str | None = None
    ) -> ExpansionSession | None:
        def _apply(s: dict[str, Any]) -> dict[str, Any] | None:
            if user_id is not None and s["user_id"] != user_id:
                return None
            s["ended_at"] = datetime.now(UTC).isoformat()
            s["outcome_notes"] = notes
            return s

        updated = self._mutate("session", session_id, _apply, user_id=user_id)
        return ExpansionSession(**updated) if updated is not None else None

    def get_session(self, session_id: str, user_id: str | None = None) -> dict[str, Any] | None:
        s = self._load("session", session_id)
        if s is None or (user_id is not None and s["user_id"] != user_id):
            return None
        return dict(s)

    def list_sessions(self, limit: int = 20, user_id: str | None = None) -> list[dict[str, Any]]:
        # Fetch the owner's sessions (a very high bound stands in for "all", as
        # the in-memory backend applies its limit before the sort), then order
        # by ``started_at`` and cap — matching the in-memory suite exactly.
        rows = self._list_entities("session", user_id=user_id, limit=1_000_000)
        rows.sort(key=lambda s: s["started_at"], reverse=True)
        return [dict(s) for s in rows[:limit]]
