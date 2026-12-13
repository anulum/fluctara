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
Catalogue entries and session results are snapshots. Editing nested fields
in one result leaves stored records and other results unchanged.
"""

from __future__ import annotations

import uuid
from copy import deepcopy
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy.orm import Session

from fluctara.db.persistent import PersistentEngineMixin


class ExpansionProtocol(StrEnum):
    """Name the six entries in the expansion protocol catalogue."""

    PAIN_GATE = "pain_gate"
    PSYCHEDELIC_SUPPORT = "psychedelic_support"
    ADDICTION_RECOVERY = "addiction_recovery"
    PTSD_BILATERAL = "ptsd_bilateral"
    AUTISM_SENSORY = "autism_sensory"
    PARKINSON_GAIT = "parkinson_gait"


@dataclass
class ExpansionConfig:
    """Group protocol settings, duration in minutes and additional parameters."""

    protocol: str
    intensity: float = 0.5
    duration_minutes: int = 30
    adaptive: bool = True
    params: dict[str, Any] = field(default_factory=dict)


@dataclass
class ExpansionSession:
    """Describe a session with its owner, UTC timestamps, score histories and notes."""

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
        """Bind the suite to a database session or use a separate in-memory store."""
        self._init_persistent(db)
        self._sr = sample_rate

    def get_protocols(self) -> list[dict[str, Any]]:
        """List catalogue entries in declaration order with their protocol IDs."""
        return [{"id": k, **deepcopy(v)} for k, v in PROTOCOL_INFO.items()]

    def get_protocol(self, protocol_id: str) -> dict[str, Any] | None:
        """Return the catalogue entry for a protocol ID, or ``None`` if unknown."""
        info = PROTOCOL_INFO.get(protocol_id)
        return {"id": protocol_id, **deepcopy(info)} if info else None

    def generate_audio_params(self, protocol: str, intensity: float = 0.5) -> dict[str, Any]:
        """Calculate audio settings without rendering audio or starting a session.

        Intensity zero selects the lower frequency and one selects the upper.
        The calculation uses the supplied intensity directly and rounds the target
        to two decimal places in hertz. An unknown protocol returns an error.
        """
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
        """Save a new session with empty score lists and return its starting state.

        The stored configuration is copied at creation. Read the session again
        to see scores and notes added later.
        """
        sid = uuid.uuid4().hex[:16]
        session = ExpansionSession(
            session_id=sid,
            protocol=protocol,
            config=deepcopy(config) if config else {},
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
            """Abort for a different owner or append a value bounded to the range 0–10."""
            if user_id is not None and s["user_id"] != user_id:
                return None
            # Publish a new series under the store lock so a later append cannot
            # change the snapshot between the commit and the caller's copy.
            return {**s, field_name: [*s[field_name], max(0, min(10, score))]}

        updated = self._mutate("session", session_id, _apply, user_id=user_id)
        if updated is None:
            return None
        return {"session_id": session_id, field_name: list(updated[field_name])}

    def record_pain_score(
        self, session_id: str, score: float, user_id: str | None = None
    ) -> dict[str, Any] | None:
        """Append a pain score bounded to 0–10 and return the updated pain history.

        Return ``None`` if the session is absent or the supplied owner differs.
        """
        return self._append_score(session_id, "pain_scores", score, user_id)

    def record_anxiety_score(
        self, session_id: str, score: float, user_id: str | None = None
    ) -> dict[str, Any] | None:
        """Append an anxiety score bounded to 0–10 and return the updated anxiety history.

        Return ``None`` if the session is absent or the supplied owner differs.
        """
        return self._append_score(session_id, "anxiety_scores", score, user_id)

    def stop_session(
        self, session_id: str, notes: str = "", user_id: str | None = None
    ) -> ExpansionSession | None:
        """Store the UTC end time and notes alongside the existing scores.

        Return the updated session, or ``None`` for a missing session or a
        different owner. A later stop replaces both the timestamp and notes.
        """

        def _apply(s: dict[str, Any]) -> dict[str, Any] | None:
            """Set the end time and notes only for a matching or unscoped request."""
            if user_id is not None and s["user_id"] != user_id:
                return None
            return {**s, "ended_at": datetime.now(UTC).isoformat(), "outcome_notes": notes}

        updated = self._mutate("session", session_id, _apply, user_id=user_id)
        return ExpansionSession(**deepcopy(updated)) if updated is not None else None

    def get_session(self, session_id: str, user_id: str | None = None) -> dict[str, Any] | None:
        """Return the record, or ``None`` if absent or owned by a different supplied user."""
        s = self._load("session", session_id)
        if s is None or (user_id is not None and s["user_id"] != user_id):
            return None
        return deepcopy(s)

    def list_sessions(self, limit: int = 20, user_id: str | None = None) -> list[dict[str, Any]]:
        # Fetch the owner's sessions (a very high bound stands in for "all", as
        # the in-memory backend applies its limit before the sort), then order
        # by ``started_at`` and cap — matching the in-memory suite exactly.
        """Return the newest sessions first, including those already stopped.

        A supplied user ID restricts the records before the limit is applied.
        Omitting the ID lists sessions across users.
        """
        rows = self._list_entities("session", user_id=user_id, limit=1_000_000)
        rows.sort(key=lambda s: s["started_at"], reverse=True)
        return [deepcopy(s) for s in rows[:limit]]
