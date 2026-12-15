# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Theta Gamma
"""Theta-gamma coupling endpoints for memory and cognition.

This module keeps the richer theta-gamma session layer separate from
`protocols.py`. The API-layer catalogue, personalisation, and session
state are implemented locally so importing the module stays light.
"""

from __future__ import annotations

import secrets
from dataclasses import dataclass, field
from datetime import UTC, datetime
from enum import StrEnum
from statistics import pstdev
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.api.v1.deps import get_current_user_id
from fluctara.api.v1.privacy import require_biometric_choice
from fluctara.privacy.score_retention import score_write

MAX_ACTIVE_SESSIONS = 1024
MAX_ACTIVE_SESSIONS_PER_OWNER = 8


class SessionCapacityError(RuntimeError):
    """Raised when global active theta-gamma session capacity is full."""


class CouplingMode(StrEnum):
    """Cross-frequency coupling topologies supported by the theta-gamma surface."""

    THETA_GAMMA_PAC = "theta_gamma_pac"
    THETA_GAMMA_NESTED = "theta_gamma_nested"
    ALPHA_GAMMA = "alpha_gamma"
    THETA_BETA = "theta_beta"
    MULTI_FREQUENCY = "multi_frequency"


class CognitiveTarget(StrEnum):
    """Cognitive goals used to look up theta-gamma protocol presets."""

    MEMORY_ENCODING = "memory_encoding"
    MEMORY_RETRIEVAL = "memory_retrieval"
    WORKING_MEMORY = "working_memory"
    ATTENTION = "attention"
    LEARNING = "learning"
    CREATIVITY = "creativity"
    COGNITIVE_FLEXIBILITY = "cognitive_flexibility"
    GENUS_PROTOCOL = "genus_protocol"


class CouplingPhase(StrEnum):
    """Theta phase window targeted for gamma burst nesting."""

    THETA_PEAK = "theta_peak"
    THETA_TROUGH = "theta_trough"
    ASCENDING = "ascending"
    DESCENDING = "descending"
    ADAPTIVE = "adaptive"


@dataclass
class CouplingParameters:
    """Oscillator frequencies, amplitudes and phase-coupling settings."""

    theta_frequency: float = 6.0
    gamma_frequency: float = 40.0
    theta_amplitude: float = 0.7
    gamma_amplitude: float = 0.5
    coupling_strength: float = 0.5
    coupling_phase: CouplingPhase = CouplingPhase.THETA_PEAK
    phase_offset_degrees: float = 0.0
    theta_carrier: float = 250.0
    gamma_carrier: float = 340.0

    def to_dict(self) -> dict[str, Any]:
        """Serialise coupling parameters with rounded display precision."""
        return {
            "theta_frequency": round(self.theta_frequency, 2),
            "gamma_frequency": round(self.gamma_frequency, 2),
            "theta_amplitude": round(self.theta_amplitude, 2),
            "gamma_amplitude": round(self.gamma_amplitude, 2),
            "coupling_strength": round(self.coupling_strength, 2),
            "coupling_phase": self.coupling_phase.value,
            "phase_offset_degrees": round(self.phase_offset_degrees, 1),
            "gamma_to_theta_ratio": round(self.gamma_frequency / self.theta_frequency, 1),
        }


@dataclass
class CognitiveProtocol:
    """Declarative multi-phase theta-gamma entrainment protocol specification."""

    name: str
    target: CognitiveTarget
    coupling_mode: CouplingMode
    description: str
    parameters: CouplingParameters
    phases: list[dict[str, Any]]
    duration_minutes: int = 20
    evidence_level: str = "emerging"
    research_basis: str = ""
    contraindications: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Serialise the protocol metadata, baseline parameters and phase schedule."""
        return {
            "name": self.name,
            "target": self.target.value,
            "coupling_mode": self.coupling_mode.value,
            "description": self.description,
            "parameters": self.parameters.to_dict(),
            "phases": self.phases,
            "duration_minutes": self.duration_minutes,
            "evidence_level": self.evidence_level,
            "research_basis": self.research_basis,
            "contraindications": self.contraindications,
        }


@dataclass
class CouplingSession:
    """In-memory runtime state for an active owner-scoped coupling session."""

    session_id: str
    protocol: CognitiveProtocol
    started_at: datetime
    owner_id: str | None = None
    from_iaf: bool = False
    current_phase_index: int = 0
    elapsed_seconds: float = 0.0
    current_parameters: CouplingParameters | None = None
    coupling_strength_history: list[float] = field(default_factory=list)
    baseline_coupling: float | None = None
    current_coupling: float | None = None

    def to_dict(self) -> dict[str, Any]:
        """Serialise public session metadata and current parameters."""
        return {
            "session_id": self.session_id,
            "protocol_name": self.protocol.name,
            "target": self.protocol.target.value,
            "started_at": self.started_at.isoformat(),
            "current_phase_index": self.current_phase_index,
            "elapsed_seconds": round(self.elapsed_seconds, 1),
            "elapsed_minutes": round(self.elapsed_seconds / 60, 1),
            "current_parameters": (
                self.current_parameters.to_dict() if self.current_parameters else None
            ),
        }


@dataclass
class IAFPersonalization:
    """Individual alpha frequency (IAF) derived theta and gamma band anchors."""

    iaf_hz: float
    personalized_theta: tuple[float, float]
    personalized_low_gamma: float
    personalized_mid_gamma: float
    coupling_ratio: float

    def to_dict(self) -> dict[str, Any]:
        """Serialise the personalised frequency bands and gamma-to-theta ratio."""
        return {
            "iaf_hz": round(self.iaf_hz, 2),
            "personalized_theta": (
                round(self.personalized_theta[0], 2),
                round(self.personalized_theta[1], 2),
            ),
            "personalized_low_gamma": round(self.personalized_low_gamma, 1),
            "personalized_mid_gamma": round(self.personalized_mid_gamma, 1),
            "coupling_ratio": round(self.coupling_ratio, 1),
        }


MEMORY_ENCODING_PROTOCOL = CognitiveProtocol(
    name="Memory Encoding Enhancement",
    target=CognitiveTarget.MEMORY_ENCODING,
    coupling_mode=CouplingMode.THETA_GAMMA_PAC,
    description=(
        "Enhances memory encoding through theta-gamma phase-amplitude coupling "
        "with gamma bursts at theta peaks. Based on hippocampal memory circuits."
    ),
    parameters=CouplingParameters(
        theta_frequency=6.0,
        gamma_frequency=40.0,
        theta_amplitude=0.7,
        gamma_amplitude=0.5,
        coupling_strength=0.6,
        coupling_phase=CouplingPhase.THETA_PEAK,
    ),
    phases=[
        {"name": "Baseline", "duration_seconds": 60, "coupling_strength": 0.3},
        {"name": "Induction", "duration_seconds": 180, "coupling_strength": 0.5},
        {"name": "Enhancement", "duration_seconds": 600, "coupling_strength": 0.7},
        {"name": "Maintenance", "duration_seconds": 300, "coupling_strength": 0.6},
        {"name": "Integration", "duration_seconds": 60, "coupling_strength": 0.4},
    ],
    evidence_level="moderate",
    research_basis="Canolty et al. (2006), Lisman & Jensen (2013)",
    contraindications=["epilepsy", "photosensitivity"],
)

MEMORY_RETRIEVAL_PROTOCOL = CognitiveProtocol(
    name="Memory Retrieval Enhancement",
    target=CognitiveTarget.MEMORY_RETRIEVAL,
    coupling_mode=CouplingMode.THETA_GAMMA_PAC,
    description=(
        "Enhances memory retrieval through theta-gamma coupling with gamma "
        "bursts at theta troughs. Supports recall and recognition."
    ),
    parameters=CouplingParameters(
        theta_frequency=5.0,
        gamma_frequency=35.0,
        theta_amplitude=0.65,
        gamma_amplitude=0.55,
        coupling_strength=0.55,
        coupling_phase=CouplingPhase.THETA_TROUGH,
    ),
    phases=[
        {"name": "Preparation", "duration_seconds": 60, "coupling_strength": 0.3},
        {"name": "Activation", "duration_seconds": 120, "coupling_strength": 0.5},
        {"name": "Retrieval", "duration_seconds": 600, "coupling_strength": 0.65},
        {"name": "Consolidation", "duration_seconds": 300, "coupling_strength": 0.5},
        {"name": "Completion", "duration_seconds": 60, "coupling_strength": 0.35},
    ],
    evidence_level="moderate",
    research_basis="Fell & Axmacher (2011), Nyhus & Curran (2010)",
)

WORKING_MEMORY_PROTOCOL = CognitiveProtocol(
    name="Working Memory Enhancement",
    target=CognitiveTarget.WORKING_MEMORY,
    coupling_mode=CouplingMode.THETA_GAMMA_NESTED,
    description=(
        "Enhances working memory capacity through nested theta-gamma oscillations. "
        "Each theta cycle contains multiple gamma cycles representing memory items."
    ),
    parameters=CouplingParameters(
        theta_frequency=6.0,
        gamma_frequency=42.0,
        theta_amplitude=0.7,
        gamma_amplitude=0.6,
        coupling_strength=0.65,
        coupling_phase=CouplingPhase.ADAPTIVE,
    ),
    phases=[
        {"name": "Baseline", "duration_seconds": 60, "coupling_strength": 0.3},
        {"name": "Loading", "duration_seconds": 180, "coupling_strength": 0.5, "gamma_freq": 35.0},
        {
            "name": "Expansion",
            "duration_seconds": 300,
            "coupling_strength": 0.65,
            "gamma_freq": 42.0,
        },
        {
            "name": "Maintenance",
            "duration_seconds": 480,
            "coupling_strength": 0.7,
            "gamma_freq": 42.0,
        },
        {
            "name": "Integration",
            "duration_seconds": 120,
            "coupling_strength": 0.5,
            "gamma_freq": 38.0,
        },
    ],
    evidence_level="moderate",
    research_basis="Lisman & Idiart (1995), Roux & Uhlhaas (2014)",
)

ATTENTION_PROTOCOL = CognitiveProtocol(
    name="Sustained Attention Enhancement",
    target=CognitiveTarget.ATTENTION,
    coupling_mode=CouplingMode.ALPHA_GAMMA,
    description=(
        "Enhances sustained attention through alpha-gamma coupling. "
        "Alpha provides attentional gating while gamma supports processing."
    ),
    parameters=CouplingParameters(
        theta_frequency=10.0,
        gamma_frequency=40.0,
        theta_amplitude=0.65,
        gamma_amplitude=0.55,
        coupling_strength=0.55,
        coupling_phase=CouplingPhase.DESCENDING,
    ),
    phases=[
        {"name": "Centering", "duration_seconds": 60, "coupling_strength": 0.3},
        {"name": "Focusing", "duration_seconds": 180, "coupling_strength": 0.5},
        {"name": "Attention", "duration_seconds": 600, "coupling_strength": 0.6},
        {"name": "Sustained", "duration_seconds": 300, "coupling_strength": 0.55},
        {"name": "Completion", "duration_seconds": 60, "coupling_strength": 0.35},
    ],
    evidence_level="low-moderate",
    research_basis="Szczepanski et al. (2014), Jensen et al. (2012)",
)

GENUS_PROTOCOL = CognitiveProtocol(
    name="GENUS Cognitive Protocol",
    target=CognitiveTarget.GENUS_PROTOCOL,
    coupling_mode=CouplingMode.THETA_GAMMA_PAC,
    description=(
        "MIT GENUS-inspired 40Hz gamma entrainment protocol for cognitive enhancement. "
        "Extended duration for maximum effect."
    ),
    parameters=CouplingParameters(
        theta_frequency=6.0,
        gamma_frequency=40.0,
        theta_amplitude=0.6,
        gamma_amplitude=0.7,
        coupling_strength=0.7,
        coupling_phase=CouplingPhase.THETA_PEAK,
        gamma_carrier=340.0,
    ),
    phases=[
        {
            "name": "Preparation",
            "duration_seconds": 120,
            "coupling_strength": 0.4,
            "gamma_amp": 0.4,
        },
        {
            "name": "Induction",
            "duration_seconds": 300,
            "coupling_strength": 0.6,
            "gamma_amp": 0.6,
        },
        {
            "name": "Full_GENUS",
            "duration_seconds": 2400,
            "coupling_strength": 0.75,
            "gamma_amp": 0.7,
        },
        {
            "name": "Wind_Down",
            "duration_seconds": 300,
            "coupling_strength": 0.5,
            "gamma_amp": 0.5,
        },
        {
            "name": "Completion",
            "duration_seconds": 180,
            "coupling_strength": 0.3,
            "gamma_amp": 0.3,
        },
    ],
    duration_minutes=60,
    evidence_level="emerging",
    research_basis="Iaccarino et al. (2016), Martorell et al. (2019), MIT GENUS Phase 2A",
    contraindications=["epilepsy", "photosensitivity", "migraine_history"],
)

CREATIVITY_PROTOCOL = CognitiveProtocol(
    name="Creative Insight Enhancement",
    target=CognitiveTarget.CREATIVITY,
    coupling_mode=CouplingMode.THETA_GAMMA_PAC,
    description=(
        "Enhances creative insight through theta-gamma coupling at the theta-alpha border, "
        "facilitating divergent thinking and insight moments."
    ),
    parameters=CouplingParameters(
        theta_frequency=7.0,
        gamma_frequency=35.0,
        theta_amplitude=0.7,
        gamma_amplitude=0.45,
        coupling_strength=0.5,
        coupling_phase=CouplingPhase.ASCENDING,
    ),
    phases=[
        {
            "name": "Opening",
            "duration_seconds": 120,
            "coupling_strength": 0.3,
            "theta_freq": 8.0,
        },
        {
            "name": "Exploration",
            "duration_seconds": 300,
            "coupling_strength": 0.5,
            "theta_freq": 7.0,
        },
        {
            "name": "Incubation",
            "duration_seconds": 600,
            "coupling_strength": 0.55,
            "theta_freq": 6.5,
        },
        {
            "name": "Insight",
            "duration_seconds": 300,
            "coupling_strength": 0.6,
            "theta_freq": 7.0,
        },
        {
            "name": "Integration",
            "duration_seconds": 180,
            "coupling_strength": 0.4,
            "theta_freq": 8.0,
        },
    ],
    duration_minutes=25,
    evidence_level="low-moderate",
    research_basis="Lustenberger et al. (2015), Ritter & Dijksterhuis (2014)",
)

PROTOCOL_REGISTRY: dict[CognitiveTarget, CognitiveProtocol] = {
    CognitiveTarget.MEMORY_ENCODING: MEMORY_ENCODING_PROTOCOL,
    CognitiveTarget.MEMORY_RETRIEVAL: MEMORY_RETRIEVAL_PROTOCOL,
    CognitiveTarget.WORKING_MEMORY: WORKING_MEMORY_PROTOCOL,
    CognitiveTarget.ATTENTION: ATTENTION_PROTOCOL,
    CognitiveTarget.GENUS_PROTOCOL: GENUS_PROTOCOL,
    CognitiveTarget.CREATIVITY: CREATIVITY_PROTOCOL,
}


class IAFPersonalizer:
    """Compute IAF-scaled theta and gamma bands and adapt protocol parameters."""

    @staticmethod
    def personalise(iaf_hz: float) -> IAFPersonalization:
        """Derive theta and gamma band anchors from an individual alpha frequency."""
        iaf_hz = max(7.5, min(13.0, iaf_hz))
        theta_low = max(4.0, iaf_hz * 0.5)
        theta_high = iaf_hz * 0.8
        gamma_adjustment = (iaf_hz - 10.0) * 0.5
        low_gamma = 35.0 + gamma_adjustment
        mid_gamma = 40.0 + gamma_adjustment
        optimal_theta = (theta_low + theta_high) / 2
        coupling_ratio = mid_gamma / optimal_theta
        return IAFPersonalization(
            iaf_hz=iaf_hz,
            personalized_theta=(theta_low, theta_high),
            personalized_low_gamma=low_gamma,
            personalized_mid_gamma=mid_gamma,
            coupling_ratio=coupling_ratio,
        )

    @staticmethod
    def adjust_protocol_for_iaf(protocol: CognitiveProtocol, iaf_hz: float) -> CouplingParameters:
        """Return protocol parameters shifted to align with the caller's IAF."""
        personalisation = IAFPersonalizer.personalise(iaf_hz)
        base_params = protocol.parameters
        theta_range = personalisation.personalized_theta
        adjusted_theta = max(theta_range[0], min(theta_range[1], base_params.theta_frequency))
        adjusted_gamma = adjusted_theta * personalisation.coupling_ratio
        adjusted_gamma = max(30.0, min(50.0, adjusted_gamma))
        return CouplingParameters(
            theta_frequency=adjusted_theta,
            gamma_frequency=adjusted_gamma,
            theta_amplitude=base_params.theta_amplitude,
            gamma_amplitude=base_params.gamma_amplitude,
            coupling_strength=base_params.coupling_strength,
            coupling_phase=base_params.coupling_phase,
            phase_offset_degrees=base_params.phase_offset_degrees,
            theta_carrier=base_params.theta_carrier,
            gamma_carrier=base_params.gamma_carrier,
        )


class ThetaGammaCouplingManager:
    """Bounded in-memory manager for owner-scoped theta-gamma coupling sessions."""

    def __init__(
        self,
        max_active_sessions: int = MAX_ACTIVE_SESSIONS,
        max_sessions_per_owner: int = MAX_ACTIVE_SESSIONS_PER_OWNER,
    ) -> None:
        self.active_sessions: dict[str, CouplingSession] = {}
        self.personaliser = IAFPersonalizer()
        self._max_active_sessions = max(1, max_active_sessions)
        self._max_sessions_per_owner = max(1, max_sessions_per_owner)

    def _resolve_session(
        self,
        session_id: str,
        owner_id: str | None = None,
    ) -> CouplingSession | None:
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


class ThetaGammaCouplingService:
    """High-level façade over the theta-gamma protocol catalogue and session manager."""

    def __init__(self) -> None:
        self.manager = ThetaGammaCouplingManager()
        self.personaliser = IAFPersonalizer()

    def get_protocols(self) -> list[dict[str, Any]]:
        """Return all registered theta-gamma protocols."""
        return self.manager.get_available_protocols()

    def get_protocol_for_goal(self, goal: str) -> dict[str, Any] | None:
        """Look up a protocol by natural-language goal alias, or return ``None``."""
        goal_mapping: dict[str, CognitiveTarget] = {
            "memory": CognitiveTarget.MEMORY_ENCODING,
            "memorize": CognitiveTarget.MEMORY_ENCODING,
            "learn": CognitiveTarget.MEMORY_ENCODING,
            "recall": CognitiveTarget.MEMORY_RETRIEVAL,
            "remember": CognitiveTarget.MEMORY_RETRIEVAL,
            "working_memory": CognitiveTarget.WORKING_MEMORY,
            "focus": CognitiveTarget.ATTENTION,
            "attention": CognitiveTarget.ATTENTION,
            "concentrate": CognitiveTarget.ATTENTION,
            "creative": CognitiveTarget.CREATIVITY,
            "creativity": CognitiveTarget.CREATIVITY,
            "insight": CognitiveTarget.CREATIVITY,
            "genus": CognitiveTarget.GENUS_PROTOCOL,
            "cognitive": CognitiveTarget.GENUS_PROTOCOL,
            "40hz": CognitiveTarget.GENUS_PROTOCOL,
        }
        target = goal_mapping.get(goal.lower())
        if target is None:
            return None
        protocol = PROTOCOL_REGISTRY.get(target)
        return protocol.to_dict() if protocol else None

    def personalise_for_iaf(
        self,
        protocol_target: CognitiveTarget,
        iaf_hz: float,
    ) -> dict[str, Any]:
        """Return original and IAF-adjusted parameters with explanatory notes."""
        protocol = PROTOCOL_REGISTRY.get(protocol_target, MEMORY_ENCODING_PROTOCOL)
        adjusted_params = self.personaliser.adjust_protocol_for_iaf(protocol, iaf_hz)
        personalisation = self.personaliser.personalise(iaf_hz)
        return {
            "protocol_name": protocol.name,
            "original_parameters": protocol.parameters.to_dict(),
            "personalized_parameters": adjusted_params.to_dict(),
            "iaf_personalization": personalisation.to_dict(),
            "adjustment_notes": self._generate_adjustment_notes(
                protocol.parameters,
                adjusted_params,
                iaf_hz,
            ),
        }

    def _generate_adjustment_notes(
        self,
        original: CouplingParameters,
        adjusted: CouplingParameters,
        iaf_hz: float,
    ) -> list[str]:
        notes: list[str] = []
        if iaf_hz < 10.0:
            notes.append(
                f"Your IAF ({iaf_hz:.1f} Hz) is below average, so theta and gamma "
                "frequencies were adjusted lower."
            )
        elif iaf_hz > 10.0:
            notes.append(
                f"Your IAF ({iaf_hz:.1f} Hz) is above average, so theta and gamma "
                "frequencies were adjusted higher."
            )

        theta_change = adjusted.theta_frequency - original.theta_frequency
        if abs(theta_change) > 0.1:
            direction = "increased" if theta_change > 0 else "decreased"
            notes.append(
                f"Theta frequency {direction} from {original.theta_frequency:.1f} "
                f"to {adjusted.theta_frequency:.1f} Hz."
            )

        gamma_change = adjusted.gamma_frequency - original.gamma_frequency
        if abs(gamma_change) > 0.5:
            direction = "increased" if gamma_change > 0 else "decreased"
            notes.append(
                f"Gamma frequency {direction} from {original.gamma_frequency:.1f} "
                f"to {adjusted.gamma_frequency:.1f} Hz."
            )

        return notes if notes else ["Parameters match your individual profile."]

    def start_session(
        self,
        target: CognitiveTarget,
        iaf_hz: float | None = None,
        owner_id: str | None = None,
    ) -> dict[str, Any]:
        """Start an owner-scoped session and return its initial schedule summary."""
        session = self.manager.create_session(target, iaf_hz, owner_id=owner_id)
        return {
            "session_id": session.session_id,
            "protocol_name": session.protocol.name,
            "target": target.value,
            "duration_minutes": session.protocol.duration_minutes,
            "phases": [phase["name"] for phase in session.protocol.phases],
            "initial_parameters": (
                session.current_parameters.to_dict() if session.current_parameters else None
            ),
            "personalized_for_iaf": iaf_hz is not None,
        }

    def get_session_state(
        self,
        session_id: str,
        elapsed_seconds: float,
        owner_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Advance an owned session to ``elapsed_seconds`` and return its status."""
        params = self.manager.get_current_parameters(session_id, elapsed_seconds, owner_id=owner_id)
        session = self.manager.get_session(session_id, owner_id=owner_id)
        if session is None:
            return None
        current_phase = session.protocol.phases[session.current_phase_index]
        return {
            "session_id": session_id,
            "elapsed_seconds": elapsed_seconds,
            "current_phase": current_phase["name"],
            "phase_index": session.current_phase_index,
            "parameters": params.to_dict() if params else None,
            "remaining_seconds": max(0.0, session.protocol.duration_minutes * 60 - elapsed_seconds),
        }

    def end_session(
        self,
        session_id: str,
        owner_id: str | None = None,
    ) -> dict[str, Any] | None:
        """Complete an owned session and return its summary, or ``None``."""
        return self.manager.complete_session(session_id, owner_id=owner_id)


theta_gamma_service = ThetaGammaCouplingService()


def get_coupling_info(coupling_mode: str) -> dict[str, Any] | None:
    """Return reference metadata for a coupling mode, or ``None`` if unknown."""
    try:
        mode = CouplingMode(coupling_mode)
    except ValueError:
        return None

    info: dict[CouplingMode, dict[str, Any]] = {
        CouplingMode.THETA_GAMMA_PAC: {
            "name": "Theta-Gamma Phase-Amplitude Coupling",
            "description": "Gamma amplitude is modulated by theta phase",
            "cognitive_functions": ["memory", "learning", "cognitive processing"],
            "research_support": "strong",
        },
        CouplingMode.THETA_GAMMA_NESTED: {
            "name": "Nested Theta-Gamma Oscillations",
            "description": "Multiple gamma cycles nested within each theta cycle",
            "cognitive_functions": ["working memory", "item representation"],
            "research_support": "moderate",
        },
        CouplingMode.ALPHA_GAMMA: {
            "name": "Alpha-Gamma Coupling",
            "description": "Gamma modulated by alpha rhythm",
            "cognitive_functions": ["attention", "perceptual processing"],
            "research_support": "moderate",
        },
        CouplingMode.THETA_BETA: {
            "name": "Theta-Beta Coupling",
            "description": "Beta modulated by theta",
            "cognitive_functions": ["cognitive control", "motor planning"],
            "research_support": "emerging",
        },
    }
    return info.get(mode)


def calculate_optimal_gamma(theta_freq: float, items: int = 7) -> float:
    """Compute a clamped 30–80 Hz gamma frequency nesting ``items`` cycles per theta cycle."""
    gamma = theta_freq * items
    return max(30.0, min(80.0, gamma))


def get_cognitive_target_info(target: str) -> dict[str, Any] | None:
    """Return reference metadata for a cognitive target, or ``None`` if unmapped."""
    try:
        t = CognitiveTarget(target)
    except ValueError:
        return None

    protocol = PROTOCOL_REGISTRY.get(t)
    if protocol is None:
        return None

    return {
        "target": t.value,
        "protocol_name": protocol.name,
        "description": protocol.description,
        "duration_minutes": protocol.duration_minutes,
        "evidence_level": protocol.evidence_level,
    }


theta_gamma_router = APIRouter(prefix="/api/v1/theta-gamma", tags=["theta_gamma"])


class ThetaGammaTargetRequest(BaseModel):
    """Request payload specifying a cognitive target and positive finite IAF."""

    model_config = ConfigDict(allow_inf_nan=False)
    target: str
    iaf_hz: float = Field(gt=0)


class ThetaGammaStateRequest(BaseModel):
    """Request payload querying an active session at a non-negative elapsed time."""

    model_config = ConfigDict(allow_inf_nan=False)
    session_id: str
    elapsed_seconds: float = Field(ge=0)


class ThetaGammaAdjustRequest(BaseModel):
    """Request payload adjusting coupling strength on an owned active session."""

    model_config = ConfigDict(allow_inf_nan=False)
    session_id: str
    delta: float


@theta_gamma_router.get("/protocols", summary="Get all theta-gamma protocols")
async def get_theta_gamma_protocols() -> dict[str, Any]:
    """Return all registered theta-gamma protocols and the catalogue count."""
    return {
        "protocols": theta_gamma_service.get_protocols(),
        "total_count": len(PROTOCOL_REGISTRY),
    }


@theta_gamma_router.get("/protocols/{target}", summary="Get protocol for cognitive goal")
async def get_theta_gamma_protocol_for_goal(target: str) -> dict[str, Any]:
    """Return the protocol matching a cognitive goal alias, or HTTP 404."""
    protocol = theta_gamma_service.get_protocol_for_goal(target)
    if protocol is None:
        raise HTTPException(
            status_code=404,
            detail=(
                f"No protocol found for goal. Valid targets: {[t.value for t in CognitiveTarget]}"
            ),
        )
    return protocol


@theta_gamma_router.post("/personalize", summary="Personalise protocol for IAF")
async def personalise_theta_gamma_protocol(
    request: ThetaGammaTargetRequest, user_id: str = Depends(get_current_user_id)
) -> dict[str, Any]:
    """Personalise a target protocol's frequencies for the caller's IAF."""
    try:
        target = CognitiveTarget(request.target)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid target. Valid targets: {[t.value for t in CognitiveTarget]}",
        ) from exc
    require_biometric_choice(user_id)
    return theta_gamma_service.personalise_for_iaf(target, request.iaf_hz)


@theta_gamma_router.post("/session/start", summary="Start theta-gamma session")
async def start_theta_gamma_session(
    request: ThetaGammaTargetRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Start an owner-scoped theta-gamma session for the authenticated caller."""
    try:
        target = CognitiveTarget(request.target)
    except ValueError as exc:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid target. Valid targets: {[t.value for t in CognitiveTarget]}",
        ) from exc
    try:
        with score_write(user_id, True):
            return theta_gamma_service.start_session(target, request.iaf_hz, owner_id=user_id)
    except SessionCapacityError as exc:
        raise HTTPException(
            status_code=429,
            detail="Active session capacity reached",
        ) from exc


@theta_gamma_router.post("/session/state", summary="Get current session state")
async def get_theta_gamma_session_state(
    request: ThetaGammaStateRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Return current phase and parameters for a caller-owned session, or HTTP 404."""
    result = theta_gamma_service.get_session_state(
        request.session_id,
        request.elapsed_seconds,
        owner_id=user_id,
    )
    if result is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return result


@theta_gamma_router.post("/session/adjust", summary="Adjust coupling strength")
async def adjust_theta_gamma_coupling(
    request: ThetaGammaAdjustRequest,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Adjust coupling strength on a caller-owned session, or return HTTP 404."""
    new_strength = theta_gamma_service.manager.adjust_coupling_strength(
        request.session_id,
        request.delta,
        owner_id=user_id,
    )
    if new_strength is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return {
        "session_id": request.session_id,
        "new_coupling_strength": new_strength,
        "adjustment": request.delta,
    }


@theta_gamma_router.post("/session/{session_id}/end", summary="End theta-gamma session")
async def end_theta_gamma_session(
    session_id: str,
    user_id: str = Depends(get_current_user_id),
) -> dict[str, Any]:
    """Complete a caller-owned session and return its summary, or HTTP 404."""
    summary = theta_gamma_service.end_session(session_id, owner_id=user_id)
    if summary is None:
        raise HTTPException(status_code=404, detail="Session not found")
    return summary


@theta_gamma_router.get("/coupling-modes", summary="Get coupling mode info")
async def get_coupling_modes() -> dict[str, Any]:
    """Return reference metadata for all supported cross-frequency coupling modes."""
    return {
        "modes": [
            {
                "mode": mode.value,
                "info": get_coupling_info(mode.value),
            }
            for mode in CouplingMode
        ],
    }


@theta_gamma_router.get("/cognitive-targets", summary="Get cognitive target info")
async def get_cognitive_targets() -> dict[str, Any]:
    """Return reference metadata for all defined cognitive targets."""
    return {
        "targets": [
            {
                "target": target.value,
                "info": get_cognitive_target_info(target.value),
            }
            for target in CognitiveTarget
        ],
    }


@theta_gamma_router.get("/calculate-gamma", summary="Calculate optimal gamma frequency")
async def calc_optimal_gamma(
    theta_freq: float = Query(
        ..., ge=4.0, le=8.0, allow_inf_nan=False, description="Theta frequency in Hz"
    ),
    items: int = Query(7, ge=3, le=12, description="Number of memory items"),
) -> dict[str, Any]:
    """Calculate the optimal nested gamma frequency for a theta rhythm and item count."""
    gamma = calculate_optimal_gamma(theta_freq, items)
    return {
        "theta_frequency": theta_freq,
        "memory_items": items,
        "optimal_gamma": gamma,
        "gamma_to_theta_ratio": round(gamma / theta_freq, 1),
        "explanation": (
            f"For {items} items in working memory, gamma at {gamma:.1f} Hz allows "
            f"{items} gamma cycles per theta cycle."
        ),
    }
