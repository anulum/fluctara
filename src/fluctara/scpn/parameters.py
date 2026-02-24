# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Canonical SCPN parameters for the 16-layer hierarchy.

Data sources:
  - Omega_n: parameter_catalogue_full.yaml lines 542-925
  - K_nm: HolonomicAtlas/src/knm_tools/knm_matrix_calculator.py

These values mirror the Rust constants in fluctara-physics::params.
Pure Python — no Rust dependency required.
"""

from __future__ import annotations

import math

N_LAYERS = 16

# Natural frequencies (rad/s) for each SCPN layer.
OMEGA_N: tuple[float, ...] = (
    1.329,  # L1  Quantum Biological
    251.327,  # L2  Neurochemical (~40 Hz * 2pi)
    0.628,  # L3  Genomic-Epigenetic
    31.416,  # L4  Cellular Synchrony (~5 Hz * 2pi)
    6.283,  # L5  Intentional Frame (~1 Hz * 2pi)
    49.199,  # L6  Gaian / Schumann (~7.83 Hz * 2pi)
    3.142,  # L7  Geometrical-Symbolic
    0.105,  # L8  Cosmic Information
    1.571,  # L9  Memory Manifold
    0.942,  # L10 Identity Manifold
    0.209,  # L11 Noospheric-Cultural
    0.042,  # L12 Ecological-Gaian
    0.013,  # L13 Source-Field
    0.006,  # L14 Transdimensional
    0.003,  # L15 Consilium
    0.991,  # L16 The Director
)

LAYER_NAMES: tuple[str, ...] = (
    "Quantum Biological",
    "Neurochemical",
    "Genomic-Epigenetic",
    "Cellular Synchrony",
    "Intentional Frame",
    "Gaian Embodiment",
    "Geometrical-Symbolic",
    "Cosmic Information",
    "Memory Manifold",
    "Identity Manifold",
    "Noospheric-Cultural",
    "Ecological-Gaian",
    "Source-Field",
    "Transdimensional",
    "Consilium",
    "The Director",
)

_K_BASE = 0.45
_DECAY_ALPHA = 0.3

# Calibration anchors: (i, j, value) with 0-indexed layer pairs.
_CALIBRATION_ANCHORS = (
    (0, 1, 0.302),  # L1-L2
    (1, 2, 0.201),  # L2-L3
    (2, 3, 0.252),  # L3-L4
    (3, 4, 0.154),  # L4-L5
)

# Cross-hierarchy coupling boosts.
_CROSS_BOOSTS = (
    (0, 15, 0.05),  # L1-L16: quantum-director bridge
    (4, 6, 0.15),  # L5-L7: intentional-symbolic bridge
)


def build_knm_matrix() -> list[list[float]]:
    """Build the 16x16 inter-layer coupling matrix.

    Construction:
      1. Exponential decay baseline: K_nm = K_base * exp(-alpha * |n-m|)
      2. Overwrite calibration anchors
      3. Apply cross-hierarchy boosts
      4. Symmetrise and zero diagonal
    """
    k = [[0.0] * N_LAYERS for _ in range(N_LAYERS)]

    for n in range(N_LAYERS):
        for m in range(N_LAYERS):
            if n != m:
                k[n][m] = _K_BASE * math.exp(-_DECAY_ALPHA * abs(n - m))

    for i, j, val in _CALIBRATION_ANCHORS:
        k[i][j] = val
        k[j][i] = val

    for i, j, val in _CROSS_BOOSTS:
        k[i][j] = val
        k[j][i] = val

    for n in range(N_LAYERS):
        for m in range(n + 1, N_LAYERS):
            avg = 0.5 * (k[n][m] + k[m][n])
            k[n][m] = avg
            k[m][n] = avg
        k[n][n] = 0.0

    return k
