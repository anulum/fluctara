# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Theta-gamma protocol catalogue
"""Theta-gamma protocols and cognitive targets.

The six cited theta-gamma protocols, one per cognitive target, and the reference
metadata of the coupling modes and targets.
"""

from __future__ import annotations

from typing import Any

from fluctara.protocols.theta_gamma_sessions.model import (
    CognitiveProtocol,
    CognitiveTarget,
    CouplingMode,
    CouplingParameters,
    CouplingPhase,
)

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
