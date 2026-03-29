# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Init
"""SCPN physics integration — UPDE, SSGF, consciousness bridges, parameters."""

from fluctara.scpn.bridge import SCPNBridge
from fluctara.scpn.knowledge import KnowledgeStore
from fluctara.scpn.parameters import (
    LAYER_NAMES,
    N_LAYERS,
    OMEGA_N,
    build_knm_matrix,
)
from fluctara.scpn.ssgf import SSGFBridge

__all__ = [
    "KnowledgeStore",
    "LAYER_NAMES",
    "N_LAYERS",
    "OMEGA_N",
    "SCPNBridge",
    "SSGFBridge",
    "build_knm_matrix",
]
