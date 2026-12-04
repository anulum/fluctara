# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Cross-modal synchronisation with and without the compiled engine
"""Phase locking, frequency tracking and the locking value agree with and without the engine.

Each piece runs once on the engine and once on the Python floor over the same inputs and
must produce the same corrections, estimate and locking value to floating-point rounding.
Defined only where the engine is installed.
"""

from __future__ import annotations

import math
import random

import pytest

import fluctara.protocols.cross_modal as cross_modal
from fluctara.protocols.cross_modal import (
    CrossModalSynchronizer,
    FrequencyTracker,
    PhaseLockLoop,
)

if cross_modal._HAS_RUST:
    PHASES = [random.Random(3).uniform(-3.0, 3.0) for _ in range(40)]

    def _implementation(monkeypatch: pytest.MonkeyPatch, native: bool) -> None:
        """Select one implementation for objects created after this call."""
        monkeypatch.setattr(cross_modal, "_HAS_RUST", native)

    def test_the_phase_lock_loop_applies_the_same_corrections(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Fifty updates of a drifting phase give the same corrections on both."""
        runs = []
        for native in (True, False):
            _implementation(monkeypatch, native)
            loop = PhaseLockLoop(kp=0.3, ki=0.05, bandwidth=1.0)
            runs.append([loop.update(0.1 * step, 0.08 * step, 0.01) for step in range(50)])
        assert runs[1] == pytest.approx(runs[0], rel=1e-12, abs=1e-15)

    def test_the_frequency_tracker_estimates_the_same_frequency(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """A 7.83 Hz phase sequence gives the same estimate, and none before enough phases."""
        estimates = []
        for native in (True, False):
            _implementation(monkeypatch, native)
            tracker = FrequencyTracker(window=20)
            assert tracker.estimate() is None
            for step in range(30):
                tracker.add((2 * math.pi * 7.83 * step * 0.01) % (2 * math.pi), step * 0.01)
            estimates.append(tracker.estimate())
        assert estimates[0] is not None and estimates[1] is not None
        assert estimates[1] == pytest.approx(estimates[0], rel=1e-12)

    @pytest.mark.parametrize(
        ("stimulus", "response"),
        [
            pytest.param(PHASES, [phase + 0.3 for phase in PHASES], id="constant offset"),
            pytest.param(
                [0.1 * k for k in range(40)], [(-0.2) * k for k in range(40)], id="opposed drift"
            ),
            pytest.param([], [], id="no samples"),
            pytest.param([0.1], [0.2, 0.3], id="unequal lengths"),
        ],
    )
    def test_the_phase_locking_value_is_the_same(
        monkeypatch: pytest.MonkeyPatch, stimulus: list[float], response: list[float]
    ) -> None:
        """The locking value agrees for locked, drifting, empty and unequal inputs."""
        values = []
        for native in (True, False):
            _implementation(monkeypatch, native)
            values.append(CrossModalSynchronizer.phase_locking_value(stimulus, response))
        assert values[1] == pytest.approx(values[0], rel=1e-12, abs=1e-15)

    def test_pll_and_tracker_refuse_invalid_inputs_identically_across_rust_and_python(
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        """Rust, PyO3, and pure-Python raise identical ValueError messages cleanly."""
        import fluctara_engine

        bad_inits: list[tuple[tuple[float, float, float], str]] = [
            ((math.nan, 0.05, 1.0), "kp must be finite"),
            ((0.3, math.inf, 1.0), "ki must be finite"),
            ((0.3, 0.05, -0.5), "bandwidth must be finite and non-negative"),
            ((0.3, 0.05, math.nan), "bandwidth must be finite and non-negative"),
        ]
        for args, expected_msg in bad_inits:
            with pytest.raises(ValueError, match=f"^{expected_msg}$"):
                fluctara_engine.RustPhaseLockLoop(*args)
            for native in (True, False):
                _implementation(monkeypatch, native)
                with pytest.raises(ValueError, match=f"^{expected_msg}$"):
                    PhaseLockLoop(*args)

        bad_updates: list[tuple[tuple[float, float, float], str]] = [
            ((math.nan, 0.5, 0.1), "target_phase must be finite"),
            ((1.0, math.inf, 0.1), "actual_phase must be finite"),
            ((1.0, 0.5, -0.01), "dt must be finite and non-negative"),
            ((1.0, 0.5, math.nan), "dt must be finite and non-negative"),
        ]
        # Verify direct PyO3, wrapped native, and pure-Python refuse identically
        # while keeping the integral intact.
        direct_pll = fluctara_engine.RustPhaseLockLoop(0.3, 0.5, 1.0)
        direct_pll.update(1.0, 0.5, 0.2)
        direct_saved = direct_pll.integral
        for args, expected_msg in bad_updates:
            with pytest.raises(ValueError, match=f"^{expected_msg}$"):
                direct_pll.update(*args)
            assert direct_pll.integral == pytest.approx(direct_saved, abs=1e-15)

        recovered_outputs = []
        for native in (True, False):
            _implementation(monkeypatch, native)
            loop = PhaseLockLoop(kp=0.3, ki=0.5, bandwidth=1.0)
            loop.update(1.0, 0.5, 0.2)
            saved = loop._integral
            for args, expected_msg in bad_updates:
                with pytest.raises(ValueError, match=f"^{expected_msg}$"):
                    loop.update(*args)
                assert loop._integral == pytest.approx(saved, abs=1e-15)
            recovered_outputs.append(loop.update(1.0, 0.5, 0.2))
        assert recovered_outputs[1] == pytest.approx(recovered_outputs[0], rel=1e-12, abs=1e-15)

        # Extreme finite overflow clamping parity across Rust and Python.
        for target, actual, dt, kp in [
            (2.0, 0.0, 1e308, 0.0),
            (0.0, 2.0, 1e308, 0.0),
            (2.0, 0.0, 0.0, 1e308),
            (0.0, 2.0, 0.0, 1e308),
        ]:
            vals = []
            for native in (True, False):
                _implementation(monkeypatch, native)
                loop = PhaseLockLoop(kp=kp, ki=1.0, bandwidth=0.75)
                vals.append(loop.update(target, actual, dt))
            assert vals[1] == pytest.approx(vals[0], rel=1e-12, abs=1e-15)

        # FrequencyTracker constructor and add() parity.
        with pytest.raises(ValueError, match="^window must be >= 1$"):
            fluctara_engine.RustFrequencyTracker(0)
        for native in (True, False):
            _implementation(monkeypatch, native)
            with pytest.raises(ValueError, match="^window must be >= 1$"):
                FrequencyTracker(window=0)
            tracker = FrequencyTracker(window=10)
            for i in range(5):
                tracker.add(i * 0.5, i * 0.05)
            with pytest.raises(ValueError, match="^phase must be finite$"):
                tracker.add(math.nan, 0.30)
            with pytest.raises(ValueError, match="^timestamp must be finite$"):
                tracker.add(0.5, math.inf)
            est = tracker.estimate()
            assert est is not None and math.isfinite(est)
        direct_ft = fluctara_engine.RustFrequencyTracker(10)
        with pytest.raises(ValueError, match="^phase must be finite$"):
            direct_ft.add(math.nan, 0.0)
        with pytest.raises(ValueError, match="^timestamp must be finite$"):
            direct_ft.add(0.0, math.inf)
