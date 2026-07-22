# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Scpn Parameters
"""Tests for canonical SCPN parameters.

These mirror the Rust tests in fluctara-physics::params::tests,
ensuring Python and Rust agree on all canonical values.
"""

from __future__ import annotations

from fluctara.scpn.parameters import (
    LAYER_NAMES,
    N_LAYERS,
    OMEGA_N,
    build_knm_matrix,
)


def test_n_layers() -> None:
    assert N_LAYERS == 16


def test_omega_n_length() -> None:
    assert len(OMEGA_N) == N_LAYERS


def test_omega_n_positive() -> None:
    assert all(w > 0.0 for w in OMEGA_N)


def test_omega_n_l2_neurochemical() -> None:
    # L2 ~40 Hz * 2pi = 251.327
    assert abs(OMEGA_N[1] - 251.327) < 0.001


def test_layer_names_length() -> None:
    assert len(LAYER_NAMES) == N_LAYERS


def test_layer_names_first_last() -> None:
    assert LAYER_NAMES[0] == "Quantum Biological"
    assert LAYER_NAMES[15] == "The Director"


def test_knm_shape() -> None:
    k = build_knm_matrix()
    assert len(k) == N_LAYERS
    assert all(len(row) == N_LAYERS for row in k)


def test_knm_symmetric() -> None:
    k = build_knm_matrix()
    for n in range(N_LAYERS):
        for m in range(N_LAYERS):
            assert abs(k[n][m] - k[m][n]) < 1e-12, f"K[{n},{m}] != K[{m},{n}]"


def test_knm_zero_diagonal() -> None:
    k = build_knm_matrix()
    for n in range(N_LAYERS):
        assert k[n][n] == 0.0


def test_knm_non_negative() -> None:
    k = build_knm_matrix()
    for n in range(N_LAYERS):
        for m in range(N_LAYERS):
            assert k[n][m] >= 0.0


def test_calibration_anchor_l1_l2() -> None:
    k = build_knm_matrix()
    assert abs(k[0][1] - 0.302) < 1e-9


def test_cross_boost_l1_l16() -> None:
    k = build_knm_matrix()
    assert abs(k[0][15] - 0.05) < 1e-9


def test_cross_boost_l5_l7() -> None:
    k = build_knm_matrix()
    assert abs(k[4][6] - 0.15) < 1e-9
