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
        """Modulation index, preferred phase, strength, band powers and raw MVL agree."""
        native = _measured(monkeypatch, True, SIGNALS[name])
        python = _measured(monkeypatch, False, SIGNALS[name])
        assert python.modulation_index == pytest.approx(native.modulation_index, abs=1e-5)
        assert python.preferred_phase == pytest.approx(native.preferred_phase, abs=1e-4)
        assert python.coupling_strength == pytest.approx(native.coupling_strength, abs=1e-5)
        assert python.theta_power == pytest.approx(native.theta_power, abs=1e-2)
        assert python.gamma_power == pytest.approx(native.gamma_power, abs=1e-2)
        assert python.raw_mvl == pytest.approx(native.raw_mvl, abs=1e-4)

    def test_both_implementations_match_exact_18bin_tort_mi_ground_truth(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Compiled Rust and NumPy fallback both match exact 18-bin Tort MI to +-2e-4."""
        from fluctara.biometrics.demo_signals import coupled_theta_gamma

        for coupling, expected_mi in ((0.5, 0.002901), (1.0, 0.008348)):
            sig = np.array(coupled_theta_gamma(6.0, 40.0, coupling, RATE, 2048), dtype=float)
            for native in (True, False):
                monkeypatch.setattr(theta_gamma, "_HAS_RUST", native)
                res = measure_pac(sig, RATE, (4.0, 8.0), (30.0, 50.0))
                assert res.modulation_index == pytest.approx(expected_mi, abs=2e-4)
                assert res.coupling_strength == res.modulation_index

    def test_coupling_is_found_only_where_it_was_put(monkeypatch: pytest.MonkeyPatch) -> None:
        """On both implementations the coupled signal scores above the independent one."""
        for native in (True, False):
            coupled = _measured(monkeypatch, native, SIGNALS["theta-coupled gamma"])
            independent = _measured(monkeypatch, native, SIGNALS["independent theta and gamma"])
            assert coupled.modulation_index > 2 * independent.modulation_index

    def test_tort_mi_is_scale_invariant_and_white_noise_never_saturates(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """50 uV EEG and 50 uV white noise match unit-scale Tort MI and never saturate at 1.0."""
        for native in (True, False):
            c_unit = _measured(monkeypatch, native, SIGNALS["theta-coupled gamma"])
            c_uv = _measured(monkeypatch, native, 50.0 * SIGNALS["theta-coupled gamma"])
            c_volts = _measured(monkeypatch, native, 50e-6 * SIGNALS["theta-coupled gamma"])
            assert c_uv.modulation_index == pytest.approx(c_unit.modulation_index, abs=1e-4)
            assert c_volts.modulation_index == pytest.approx(c_unit.modulation_index, abs=1e-4)
            assert c_uv.coupling_strength == c_uv.modulation_index
            assert c_uv.coupling_strength < 0.5
            assert c_uv.raw_mvl == pytest.approx(50.0 * c_unit.raw_mvl, rel=1e-2)

            n_unit = _measured(monkeypatch, native, SIGNALS["noise only"])
            n_uv = _measured(monkeypatch, native, 50.0 * SIGNALS["noise only"])
            assert n_unit.modulation_index < 0.002
            assert n_uv.modulation_index == pytest.approx(n_unit.modulation_index, abs=1e-5)
            assert n_uv.coupling_strength < 0.002
            assert n_uv.raw_mvl > 0.1  # old min(raw_mvl * 10, 1) saturated to 1.0 here

    def test_pure_theta_and_dc_band_edges_agree(monkeypatch: pytest.MonkeyPatch) -> None:
        """Pure theta returns 0 MI (no FFT dust); DC-inclusive bands and short clips match."""
        pure_theta = 50.0 * THETA
        short_eight = SIGNALS["theta-coupled gamma"][:8]
        for sig, tb in ((pure_theta, (4.0, 8.0)), (short_eight, (0.0, 8.0))):
            monkeypatch.setattr(theta_gamma, "_HAS_RUST", True)
            native = measure_pac(sig, RATE, tb, (30.0, 100.0))
            monkeypatch.setattr(theta_gamma, "_HAS_RUST", False)
            python = measure_pac(sig, RATE, tb, (30.0, 100.0))
            assert python.modulation_index == pytest.approx(native.modulation_index, abs=1e-4)
            assert python.coupling_strength == pytest.approx(native.coupling_strength, abs=1e-4)
            assert python.raw_mvl == pytest.approx(native.raw_mvl, abs=1e-4)
        assert _measured(monkeypatch, False, pure_theta).modulation_index == 0.0
        assert _measured(monkeypatch, True, pure_theta).modulation_index == 0.0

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

    def test_volt_scale_powers_and_reversed_band_preserve_precision_and_parity(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Volt-scale EEG preserves quadratic/linear scaling and reversed bands yield zero."""
        base = SIGNALS["theta-coupled gamma"]
        volts = 50e-6 * base
        for native in (True, False):
            r_u = _measured(monkeypatch, native, base)
            r_v = _measured(monkeypatch, native, volts)
            assert r_v.theta_power > 0.0
            assert r_v.gamma_power > 0.0
            assert r_v.raw_mvl > 0.0
            assert r_v.theta_power == pytest.approx(r_u.theta_power * (50e-6**2), rel=1e-9)
            assert r_v.gamma_power == pytest.approx(r_u.gamma_power * (50e-6**2), rel=1e-9)
            assert r_v.raw_mvl == pytest.approx(r_u.raw_mvl * 50e-6, rel=1e-9)

        # Native vs Python agree on Volt-scale outputs to tight relative precision.
        v_native = _measured(monkeypatch, True, volts)
        v_python = _measured(monkeypatch, False, volts)
        assert v_python.theta_power == pytest.approx(v_native.theta_power, rel=1e-9)
        assert v_python.gamma_power == pytest.approx(v_native.gamma_power, rel=1e-9)
        assert v_python.raw_mvl == pytest.approx(v_native.raw_mvl, rel=1e-9)

        # Reversed band edges (hi <= lo) return all-zero on both implementations.
        for native in (True, False):
            monkeypatch.setattr(theta_gamma, "_HAS_RUST", native)
            rev = measure_pac(base, RATE, (8.0, 4.0), (50.0, 30.0))
            assert rev == PACResult(0.0, 0.0, 0.0, 0.0, 0.0)
