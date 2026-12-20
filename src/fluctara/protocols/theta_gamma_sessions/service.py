# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Theta-gamma coupling service
"""Theta-gamma catalogue, personalisation and session service.

The theta-gamma coupling service the routes call: the catalogue, IAF personalisation
and the owner's sessions behind one object.
"""

from __future__ import annotations

from typing import Any

from fluctara.protocols.theta_gamma_sessions.catalogue import (
    MEMORY_ENCODING_PROTOCOL,
    PROTOCOL_REGISTRY,
)
from fluctara.protocols.theta_gamma_sessions.manager import ThetaGammaCouplingManager
from fluctara.protocols.theta_gamma_sessions.model import CognitiveTarget, CouplingParameters
from fluctara.protocols.theta_gamma_sessions.personalisation import IAFPersonalizer


class ThetaGammaCouplingService:
    """High-level façade over the theta-gamma protocol catalogue and session manager."""

    def __init__(self) -> None:
        """Create the service with its own session manager and IAF personaliser."""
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
        """Explain in plain sentences how the IAF moved the theta and gamma frequencies."""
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
