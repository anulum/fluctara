# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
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
