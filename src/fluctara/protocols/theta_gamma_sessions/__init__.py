# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Theta-gamma coupling sessions
"""Theta-gamma coupling sessions for memory and cognition: model, catalogue and service.

The routes of :mod:`fluctara.api.v1.thetagamma` call :class:`ThetaGammaCouplingService`.
The package imports nothing heavy: the phase-amplitude coupling estimator lives apart in
:mod:`fluctara.protocols.theta_gamma`.
"""

from __future__ import annotations

from fluctara.protocols.theta_gamma_sessions.catalogue import (
    ATTENTION_PROTOCOL,
    CREATIVITY_PROTOCOL,
    GENUS_PROTOCOL,
    MEMORY_ENCODING_PROTOCOL,
    MEMORY_RETRIEVAL_PROTOCOL,
    PROTOCOL_REGISTRY,
    WORKING_MEMORY_PROTOCOL,
    calculate_optimal_gamma,
    get_cognitive_target_info,
    get_coupling_info,
)
from fluctara.protocols.theta_gamma_sessions.manager import (
    MAX_ACTIVE_SESSIONS,
    MAX_ACTIVE_SESSIONS_PER_OWNER,
    SessionCapacityError,
    ThetaGammaCouplingManager,
)
from fluctara.protocols.theta_gamma_sessions.model import (
    CognitiveProtocol,
    CognitiveTarget,
    CouplingMode,
    CouplingParameters,
    CouplingPhase,
    CouplingSession,
    IAFPersonalization,
)
from fluctara.protocols.theta_gamma_sessions.personalisation import IAFPersonalizer
from fluctara.protocols.theta_gamma_sessions.service import ThetaGammaCouplingService

__all__ = [
    "ATTENTION_PROTOCOL",
    "CREATIVITY_PROTOCOL",
    "CognitiveProtocol",
    "CognitiveTarget",
    "CouplingMode",
    "CouplingParameters",
    "CouplingPhase",
    "CouplingSession",
    "GENUS_PROTOCOL",
    "IAFPersonalization",
    "IAFPersonalizer",
    "MAX_ACTIVE_SESSIONS",
    "MAX_ACTIVE_SESSIONS_PER_OWNER",
    "MEMORY_ENCODING_PROTOCOL",
    "MEMORY_RETRIEVAL_PROTOCOL",
    "PROTOCOL_REGISTRY",
    "SessionCapacityError",
    "ThetaGammaCouplingManager",
    "ThetaGammaCouplingService",
    "WORKING_MEMORY_PROTOCOL",
    "calculate_optimal_gamma",
    "get_cognitive_target_info",
    "get_coupling_info",
]
