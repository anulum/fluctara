# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Theta-Gamma Coupling
"""Tests for theta-gamma phase-amplitude coupling.

Covers the numpy PAC measurement (mean-vector-length modulation index over a
synthetic theta-modulated-gamma signal) and its Rust delegation contract, the
coupling-mode configuration table and the copy-returning ``get_config`` lookup.
The pure-Python path runs because ``fluctara_engine`` ships no ``py_measure_pac``
in this build.

Relocated from the dissolved test_protocols_extended.py bucket (the only cover
of this module — there was no test_theta_gamma.py) and extended to the reachable
ceiling (the Rust-import success block stays uncovered without a compiled build).
"""

from __future__ import annotations

import numpy as np
import pytest

import fluctara.protocols.theta_gamma as tg_mod
from fluctara.protocols.theta_gamma import (
    CONFIGS,
    CouplingMode,
    PACResult,
    get_config,
    measure_pac,
)


def test_pac_synthetic_numpy_path() -> None:
    sr = 256.0
    t = np.arange(0, 2, 1 / sr)
    theta = np.sin(2 * np.pi * 6 * t)
    gamma = (0.5 + 0.5 * theta) * np.sin(2 * np.pi * 40 * t)
    signal = theta + 0.3 * gamma
    result = measure_pac(signal, sr, (4, 8), (30, 50))
    assert isinstance(result, PACResult)
    assert result.modulation_index >= 0
    assert -np.pi <= result.preferred_phase <= np.pi
    assert 0.0 <= result.coupling_strength <= 1.0
    assert result.theta_power >= 0
    assert result.gamma_power >= 0


def test_measure_pac_delegates_to_rust(monkeypatch: pytest.MonkeyPatch) -> None:
    # With the Rust engine present the measurement is delegated to py_measure_pac;
    # force _HAS_RUST and inject a stand-in that pins the returned tuple mapping.
    monkeypatch.setattr(tg_mod, "_HAS_RUST", True)
    monkeypatch.setattr(
        tg_mod,
        "_rust_measure_pac",
        lambda data, sr, tb, gb: (0.5, 1.2, 0.9, 3.0, 4.0),
        raising=False,
    )
    result = measure_pac(np.zeros(256), 256.0)
    assert result.modulation_index == 0.5
    assert result.preferred_phase == 1.2
    assert result.coupling_strength == 0.9
    assert result.theta_power == 3.0
    assert result.gamma_power == 4.0


def test_coupling_configs_defined() -> None:
    # Every coupling mode has a fully specified configuration.
    assert set(CONFIGS) == set(CouplingMode)
    for cfg in CONFIGS.values():
        assert {"theta_hz", "gamma_hz", "strength", "carrier_hz", "duration_min"} <= cfg.keys()
        assert 4.0 <= cfg["theta_hz"] <= 8.0
        assert 30.0 <= cfg["gamma_hz"] <= 100.0


def test_get_config_returns_independent_copy() -> None:
    cfg = get_config(CouplingMode.MEMORY_ENCODING)
    assert cfg["theta_hz"] == 6.0
    cfg["theta_hz"] = 999.0  # mutating the copy must not affect the shared table
    assert CONFIGS[CouplingMode.MEMORY_ENCODING]["theta_hz"] == 6.0
