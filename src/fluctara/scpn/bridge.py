# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bridge
"""SCPN Live Bridge — UPDE solver + SEC functional + L16 controller.

Wraps Rust physics crate (via fluctara_engine PyO3 module) into a
single stateful bridge that drives real-time phase dynamics.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

try:
    from fluctara_engine import (
        RustL16Controller,
        RustSECFunctional,
        RustStochasticSCPN,
        RustUPDEStepper,
    )

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False


def _require_rust() -> None:
    if not _HAS_RUST:
        raise RuntimeError(
            "fluctara_engine not available. Build with: cd fluctara-rs && maturin develop --release"
        )


@dataclass
class UPDESnapshot:
    theta: list[float]
    t: float
    r_global: float
    step_count: int


@dataclass
class SECSnapshot:
    v: float
    v_normalised: float
    r_global: float
    dv_dt: float
    coherence_score: float


class SCPNBridge:
    """Stateful SCPN physics bridge: UPDE + SEC + L16.

    Maintains the 16-layer phase state and advances it via the Rust
    Euler-Maruyama stepper. Evaluates the SEC Lyapunov functional on demand.
    """

    def __init__(
        self,
        dt: float = 0.01,
        field_pressure: float = 0.1,
        noise_amplitude: float = 0.05,
    ) -> None:
        _require_rust()
        self._stepper = RustUPDEStepper(dt, field_pressure, noise_amplitude)
        self._sec = RustSECFunctional()
        self._l16 = RustL16Controller()
        state = RustUPDEStepper.random_state()
        self._theta: list[float] = state["theta"]
        self._t: float = state["t"]
        self._r_global: float = state["r_global"]
        self._step_count: int = state["step_count"]
        self._prev_theta: list[float] | None = None

    @property
    def theta(self) -> list[float]:
        return list(self._theta)

    @property
    def r_global(self) -> float:
        return self._r_global

    @property
    def step_count(self) -> int:
        return self._step_count

    def step(self, n_steps: int = 1) -> UPDESnapshot:
        self._prev_theta = list(self._theta)
        result = self._stepper.run(self._theta, n_steps)
        self._theta = result["theta"]
        self._t = result["t"]
        self._r_global = result["r_global"]
        self._step_count = result["step_count"]
        return UPDESnapshot(
            theta=list(self._theta),
            t=self._t,
            r_global=self._r_global,
            step_count=self._step_count,
        )

    def evaluate_sec(self, dt: float = 0.01) -> SECSnapshot:
        result = self._sec.evaluate(self._theta, self._prev_theta, dt)
        return SECSnapshot(
            v=result["v"],
            v_normalised=result["v_normalised"],
            r_global=result["r_global"],
            dv_dt=result["dv_dt"],
            coherence_score=result["coherence_score"],
        )

    def audio_mapping(self) -> dict[str, Any]:
        """Map current UPDE state to audio parameters.

        Returns dict with keys: beat_hz, entrainment_intensity,
        spatial_angle_deg, brainwave_band.
        """
        r = self._r_global
        # Layer 2 phase velocity -> beat frequency (0.5-40 Hz)
        if len(self._theta) > 1 and self._prev_theta and len(self._prev_theta) > 1:
            dphi = abs(self._theta[1] - self._prev_theta[1])
            beat_hz = max(0.5, min(40.0, dphi * 10.0))
        else:
            beat_hz = 10.0

        # Brainwave band from beat_hz
        if beat_hz < 4:
            band = "delta"
        elif beat_hz < 8:
            band = "theta"
        elif beat_hz < 13:
            band = "alpha"
        elif beat_hz < 30:
            band = "beta"
        else:
            band = "gamma"

        # Layer 7 phase -> spatial rotation
        spatial_angle = self._theta[6] * 57.2958 if len(self._theta) > 6 else 0.0

        return {
            "entrainment_intensity": r,
            "beat_hz": beat_hz,
            "brainwave_band": band,
            "spatial_angle_deg": spatial_angle % 360.0,
            "theurgic_mode": r > 0.95,
        }

    def reset(self) -> None:
        state = RustUPDEStepper.random_state()
        self._theta = state["theta"]
        self._t = state["t"]
        self._r_global = state["r_global"]
        self._step_count = state["step_count"]
        self._prev_theta = None


class StochasticSCPNBridge:
    """Ultra-dense SCPN bridge utilizing bit-stream Stochastic Computing."""

    def __init__(self, num_oscillators: int = 16, bit_len: int = 1024, dt: float = 0.01) -> None:
        _require_rust()
        self._engine = RustStochasticSCPN(num_oscillators, bit_len, dt)
        self._step_count = 0
        self._dt = dt

    @property
    def theta(self) -> list[float]:
        return list(self._engine.phases)

    @property
    def r_global(self) -> float:
        import math

        # Calculate Kuramoto order parameter r
        phases = self._engine.phases
        if not phases:
            return 0.0
        n = len(phases)
        sum_cos = sum(math.cos(p) for p in phases)
        sum_sin = sum(math.sin(p) for p in phases)
        return math.sqrt(sum_cos**2 + sum_sin**2) / n

    @property
    def step_count(self) -> int:
        return self._step_count

    def step(self, n_steps: int = 1) -> UPDESnapshot:
        for _ in range(n_steps):
            self._engine.step()
            self._step_count += 1

        return UPDESnapshot(
            theta=self.theta,
            t=self._step_count * self._dt,
            r_global=self.r_global,
            step_count=self._step_count,
        )
