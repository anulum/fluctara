# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Theta-Gamma Coupling
"""Tests for theta-gamma phase-amplitude coupling.

Covers PAC measurement over a synthetic theta-modulated-gamma signal in both the
compiled and NumPy runtimes, plus the coupling-mode configuration table and the
copy-returning ``get_config`` lookup.
"""

from __future__ import annotations

import numpy as np
import pytest

from fluctara.protocols import theta_gamma as theta_gamma_module
from fluctara.protocols.theta_gamma import (
    CONFIGS,
    CouplingMode,
    PACResult,
    get_config,
    measure_pac,
)


def test_pac_synthetic_signal_contract() -> None:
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


@pytest.mark.parametrize(
    ("signal", "sr", "theta", "gamma"),
    [
        (np.array([], dtype=float), 256.0, (4.0, 8.0), (30.0, 100.0)),
        (np.zeros(4, dtype=float), 256.0, (4.0, 8.0), (30.0, 100.0)),
        (np.ones(64, dtype=float), 0.0, (4.0, 8.0), (30.0, 100.0)),
        (np.ones(64, dtype=float), -256.0, (4.0, 8.0), (30.0, 100.0)),
        (np.ones(64, dtype=float), float("nan"), (4.0, 8.0), (30.0, 100.0)),
        (np.ones(64, dtype=float), float("inf"), (4.0, 8.0), (30.0, 100.0)),
        (np.array([0.1, float("nan")] + [0.1] * 14), 256.0, (4.0, 8.0), (30.0, 100.0)),
        (np.ones(64, dtype=float), 256.0, (float("nan"), 8.0), (30.0, 100.0)),
    ],
)
def test_numpy_pac_guards_short_non_positive_and_non_finite_inputs(
    monkeypatch: pytest.MonkeyPatch,
    signal: np.ndarray,
    sr: float,
    theta: tuple[float, float],
    gamma: tuple[float, float],
) -> None:
    """NumPy PAC fallback returns all zeros on short, non-positive, or non-finite inputs."""
    monkeypatch.setattr(theta_gamma_module, "_HAS_RUST", False)
    assert measure_pac(signal, sr, theta, gamma) == PACResult(0.0, 0.0, 0.0, 0.0, 0.0)
