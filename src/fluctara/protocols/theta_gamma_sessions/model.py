# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Theta-gamma session model
"""Types and records for theta-gamma sessions.

The theta-gamma session vocabulary: coupling modes, cognitive targets and phases, and
the parameter, protocol, session and personalisation records.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any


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
