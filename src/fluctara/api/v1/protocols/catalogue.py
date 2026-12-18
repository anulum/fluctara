# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol information and types routes
"""The built-in protocol types and their metadata."""

from __future__ import annotations

from copy import deepcopy
from typing import Any, Literal

from fastapi import Depends, HTTPException

from fluctara.api.v1.protocols.routing import ProtocolSessionStore, family_router, protocol_engine

router = family_router()

#: Ordered built-in clinical protocol identifiers advertised by ``GET /types``.
BUILTIN_PROTOCOL_TYPES: tuple[str, ...] = (
    "gamma",
    "vagus",
    "hrv",
    "tinnitus",
    "iaf",
    "theta_gamma",
    "ans",
    "breath_pacer",
)


#: Accepted built-in clinical protocol identifier literal.
ProtocolType = Literal[
    "gamma",
    "vagus",
    "hrv",
    "tinnitus",
    "iaf",
    "theta_gamma",
    "ans",
    "breath_pacer",
]


_SUPPLEMENTAL_PROTOCOL_INFO: dict[str, dict[str, Any]] = {
    "iaf": {
        "name": "Individual Alpha Frequency Personalisation",
        "duration_minutes": 20,
        "references": [
            "Klimesch, Brain Res. Rev. 1999",
            "Grandy et al., Psychophysiology 2013",
        ],
    },
    "theta_gamma": {
        "name": "Theta-Gamma Phase-Amplitude Coupling",
        "duration_minutes": 20,
        "references": [
            "Canolty et al., Science 2006",
            "Tort et al., J. Neurophysiol. 2010",
        ],
    },
    "ans": {
        "name": "Autonomic Nervous System Targeting",
        "duration_minutes": 20,
        "references": ["Lehrer & Gevirtz, Front. Psychol. 2014"],
    },
    "breath_pacer": {
        "name": "HRV Resonance Breath Pacer",
        "duration_minutes": 10,
        "references": ["Lehrer et al., Appl. Psychophysiol. Biofeedback 2000"],
    },
}


@router.get("/info/{protocol_type}", summary="Get protocol info")
def protocol_info(
    protocol_type: str,
    eng: ProtocolSessionStore = Depends(protocol_engine),
) -> Any:
    """Return metadata for one built-in protocol type, or 404 if unknown."""
    supplemental = _SUPPLEMENTAL_PROTOCOL_INFO.get(protocol_type)
    if supplemental is not None:
        return deepcopy(supplemental)
    info = eng.get_protocol_info(protocol_type)
    if "error" in info:
        raise HTTPException(404, "Protocol type not found")
    return info


@router.get("/types", summary="List protocol types")
def list_protocol_types() -> Any:
    """List the built-in protocol types."""
    return {"types": list(BUILTIN_PROTOCOL_TYPES)}
