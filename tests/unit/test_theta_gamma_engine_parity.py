# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Phase-amplitude coupling with and without the compiled engine
"""Phase-amplitude coupling is measured the same with and without the compiled engine.

Each signal is measured once on the engine and once on the numpy floor; every reported
field must agree to the precision the result is rounded to. Defined only where the engine
is installed.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt
import pytest

import fluctara.protocols.theta_gamma as theta_gamma
from fluctara.protocols.theta_gamma import PACResult, measure_pac

if theta_gamma._HAS_RUST:
    RATE = 256.0
    TIME = np.arange(2048) / RATE
    NOISE = np.random.default_rng(20261121).standard_normal(TIME.size)
    THETA = np.sin(2 * np.pi * 6.0 * TIME)
    SIGNALS: dict[str, npt.NDArray[np.float64]] = {
        "theta-coupled gamma": THETA
        + (1 + THETA) * 0.3 * np.sin(2 * np.pi * 40.0 * TIME)
        + 0.1 * NOISE,
        "independent theta and gamma": THETA + 0.3 * np.sin(2 * np.pi * 43.0 * TIME) + 0.1 * NOISE,
        "noise only": NOISE,
        "silence": np.zeros(TIME.size),
    }

    def _measured(
        monkeypatch: pytest.MonkeyPatch, native: bool, signal: npt.NDArray[np.float64]
    ) -> PACResult:
        """Measure ``signal`` on one implementation."""
        monkeypatch.setattr(theta_gamma, "_HAS_RUST", native)
        return measure_pac(signal, RATE)

    @pytest.mark.parametrize("name", sorted(SIGNALS))
    def test_both_implementations_measure_the_same_coupling(
        monkeypatch: pytest.MonkeyPatch, name: str
    ) -> None:
        """Modulation index, preferred phase, strength and band powers agree."""
        native = _measured(monkeypatch, True, SIGNALS[name])
        python = _measured(monkeypatch, False, SIGNALS[name])
        assert python.modulation_index == pytest.approx(native.modulation_index, abs=1e-4)
        assert python.preferred_phase == pytest.approx(native.preferred_phase, abs=1e-4)
        assert python.coupling_strength == pytest.approx(native.coupling_strength, abs=1e-3)
        assert python.theta_power == pytest.approx(native.theta_power, abs=1e-2)
        assert python.gamma_power == pytest.approx(native.gamma_power, abs=1e-2)

    def test_coupling_is_found_only_where_it_was_put(monkeypatch: pytest.MonkeyPatch) -> None:
        """On both implementations the coupled signal scores above the independent one."""
        for native in (True, False):
            coupled = _measured(monkeypatch, native, SIGNALS["theta-coupled gamma"])
            independent = _measured(monkeypatch, native, SIGNALS["independent theta and gamma"])
            assert coupled.modulation_index > 2 * independent.modulation_index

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
    def test_both_implementations_return_zero_on_short_or_invalid_inputs(
        monkeypatch: pytest.MonkeyPatch,
        signal: npt.NDArray[np.float64],
        sr: float,
        theta: tuple[float, float],
        gamma: tuple[float, float],
    ) -> None:
        """Compiled Rust and NumPy fallback agree on all-zero returns for edge inputs."""
        monkeypatch.setattr(theta_gamma, "_HAS_RUST", True)
        native = measure_pac(signal, sr, theta, gamma)
        monkeypatch.setattr(theta_gamma, "_HAS_RUST", False)
        python = measure_pac(signal, sr, theta, gamma)
        expected = PACResult(0.0, 0.0, 0.0, 0.0, 0.0)
        assert native == expected
        assert python == expected
