# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Theta-gamma session manager
"""In-memory theta-gamma session management.

In-memory theta-gamma sessions with global and per-owner capacity, phase progression
and owner-confined access.
"""

from __future__ import annotations

import secrets
from datetime import UTC, datetime
from statistics import pstdev
from typing import Any

from fluctara.protocols.theta_gamma_sessions.catalogue import (
    MEMORY_ENCODING_PROTOCOL,
    PROTOCOL_REGISTRY,
)
from fluctara.protocols.theta_gamma_sessions.model import (
    CognitiveTarget,
    CouplingParameters,
    CouplingSession,
)
from fluctara.protocols.theta_gamma_sessions.personalisation import IAFPersonalizer

MAX_ACTIVE_SESSIONS = 1024


MAX_ACTIVE_SESSIONS_PER_OWNER = 8


class SessionCapacityError(RuntimeError):
    """Raised when global active theta-gamma session capacity is full."""


class ThetaGammaCouplingManager:
    """Bounded in-memory manager for owner-scoped theta-gamma coupling sessions."""

    def __init__(
        self,
        max_active_sessions: int = MAX_ACTIVE_SESSIONS,
        max_sessions_per_owner: int = MAX_ACTIVE_SESSIONS_PER_OWNER,
    ) -> None:
        """Start empty, with the global and per-owner session limits (each at least 1)."""
        self.active_sessions: dict[str, CouplingSession] = {}
        self.personaliser = IAFPersonalizer()
        self._max_active_sessions = max(1, max_active_sessions)
        self._max_sessions_per_owner = max(1, max_sessions_per_owner)

    def _resolve_session(
        self,
        session_id: str,
        owner_id: str | None = None,
    ) -> CouplingSession | None:
        """Return the session, or ``None`` when it is unknown or another owner's."""
        session = self.active_sessions.get(session_id)
        if session is None:
            return None
        if owner_id is not None and session.owner_id != owner_id:
            return None
        return session

    def get_available_protocols(self) -> list[dict[str, Any]]:
        """Return serialised descriptors for every registered cognitive protocol."""
        return [protocol.to_dict() for protocol in PROTOCOL_REGISTRY.values()]

    def forget_iaf(self, owner_id: str) -> int:
        """Retire the caller's sessions with IAF-derived coupling parameters."""
        ids = [
            key
            for key, s in self.active_sessions.copy().items()
            if s.owner_id == owner_id and s.from_iaf
        ]
        for key in ids:
            self.active_sessions.pop(key, None)
        return len(ids)

    def create_session(
        self,
        target: CognitiveTarget,
        iaf_hz: float | None = None,
        owner_id: str | None = None,
    ) -> CouplingSession:
        """Start and register a new session with an unguessable CSPRNG identifier."""
        protocol = PROTOCOL_REGISTRY.get(target, MEMORY_ENCODING_PROTOCOL)
        session_id = f"tgc_{secrets.token_hex(12)}"
        if iaf_hz is not None:
            current_params = self.personaliser.adjust_protocol_for_iaf(protocol, iaf_hz)
        else:
            current_params = CouplingParameters(
                theta_frequency=protocol.parameters.theta_frequency,
                gamma_frequency=protocol.parameters.gamma_frequency,
                theta_amplitude=protocol.parameters.theta_amplitude,
                gamma_amplitude=protocol.parameters.gamma_amplitude,
                coupling_strength=protocol.parameters.coupling_strength,
                coupling_phase=protocol.parameters.coupling_phase,
                phase_offset_degrees=protocol.parameters.phase_offset_degrees,
                theta_carrier=protocol.parameters.theta_carrier,
                gamma_carrier=protocol.parameters.gamma_carrier,
            )
        owner_session_ids = [
            sid for sid, existing in self.active_sessions.items() if existing.owner_id == owner_id
        ]
        while len(owner_session_ids) >= self._max_sessions_per_owner:
            self.active_sessions.pop(owner_session_ids.pop(0), None)
        if len(self.active_sessions) >= self._max_active_sessions:
            raise SessionCapacityError("Active theta-gamma session capacity reached")
        session = CouplingSession(
            session_id=session_id,
            protocol=protocol,
            started_at=datetime.now(UTC),
            owner_id=owner_id,
            current_parameters=current_params,
            from_iaf=iaf_hz is not None,
        )
        self.active_sessions[session_id] = session
        return session

    def get_current_parameters(
        self,
        session_id: str,
        elapsed_seconds: float,
        owner_id: str | None = None,
    ) -> CouplingParameters | None:
        """Advance a session to ``elapsed_seconds`` and return its phase parameters."""
        session = self._resolve_session(session_id, owner_id=owner_id)
        if not session or not session.current_parameters:
            return None

        session.elapsed_seconds = elapsed_seconds
        protocol = session.protocol
        cumulative_time = 0.0

        for index, phase in enumerate(protocol.phases):
            phase_duration = float(phase.get("duration_seconds", 0.0))
            if cumulative_time + phase_duration > elapsed_seconds:
                session.current_phase_index = index
                session.current_parameters.coupling_strength = phase.get(
                    "coupling_strength",
                    session.current_parameters.coupling_strength,
                )
                if "gamma_freq" in phase:
                    session.current_parameters.gamma_frequency = float(phase["gamma_freq"])
                if "theta_freq" in phase:
                    session.current_parameters.theta_frequency = float(phase["theta_freq"])
                if "gamma_amp" in phase:
                    session.current_parameters.gamma_amplitude = float(phase["gamma_amp"])
                break
            cumulative_time += phase_duration
        else:
            session.current_phase_index = max(0, len(protocol.phases) - 1)

        return session.current_parameters

    def adjust_coupling_strength(
        self,
        session_id: str,
        delta: float,
        owner_id: str | None = None,
    ) -> float | None:
        """Apply a bounded coupling-strength adjustment and record it in history."""
        session = self._resolve_session(session_id, owner_id=owner_id)
        if not session or not session.current_parameters:
            return None

        new_strength = max(0.1, min(0.9, session.current_parameters.coupling_strength + delta))
        session.current_parameters.coupling_strength = new_strength
        session.coupling_strength_history.append(new_strength)
        return new_strength

    def complete_session(
        self,
        session_id: str,
        owner_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Remove an owned active session and return its completion summary."""
        session = self._resolve_session(session_id, owner_id=owner_id)
        if not session:
            return None
        self.active_sessions.pop(session_id, None)

        stability = 0.0
        if len(session.coupling_strength_history) > 1:
            stability = 1.0 - min(1.0, pstdev(session.coupling_strength_history))

        return {
            "session_id": session_id,
            "protocol_name": session.protocol.name,
            "target": session.protocol.target.value,
            "duration_minutes": round(session.elapsed_seconds / 60, 1),
            "phases_completed": session.current_phase_index + 1,
            "total_phases": len(session.protocol.phases),
            "final_parameters": (
                session.current_parameters.to_dict() if session.current_parameters else None
            ),
            "coupling_stability": round(stability, 2),
            "strength_adjustments": len(session.coupling_strength_history),
        }

    def get_session(
        self,
        session_id: str,
        owner_id: str | None = None,
    ) -> CouplingSession | None:
        """Return an active session by ID when visible to ``owner_id``."""
        return self._resolve_session(session_id, owner_id=owner_id)
