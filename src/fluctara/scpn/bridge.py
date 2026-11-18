# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bridge
"""SCPN live bridge for the UPDE solver and SEC functional.

Wraps Rust physics crate (via fluctara_engine PyO3 module) into a
single stateful bridge that drives real-time phase dynamics.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final, TypedDict

try:
    from fluctara_engine import (
        RustSECFunctional,
        RustStochasticSCPN,
        RustUPDEStepper,
    )

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False


_SCPN_LAYER_COUNT: Final = 16


class AudioMapping(TypedDict):
    """Audio-control values derived from the current SCPN phase state."""

    entrainment_intensity: float
    beat_hz: float
    brainwave_band: str
    spatial_angle_deg: float
    theurgic_mode: bool


def _require_rust() -> None:
    if not _HAS_RUST:
        raise RuntimeError(
            "fluctara_engine not available. Build with: cd fluctara-rs && maturin develop --release"
        )


@dataclass
class UPDESnapshot:
    """Observable state returned after advancing the UPDE solver.

    Attributes
    ----------
    theta
        Phase of each SCPN layer, in radians.
    t
        Cumulative solver time, in seconds.
    r_global
        Kuramoto order parameter in the closed interval [0, 1].
    step_count
        Cumulative number of integration steps.
    """

    theta: list[float]
    t: float
    r_global: float
    step_count: int


@dataclass
class SECSnapshot:
    """Observable values from the SEC Lyapunov functional.

    Attributes
    ----------
    v
        Current SEC functional value.
    v_normalised
        Functional value normalised to the closed interval [0, 1].
    r_global
        Kuramoto order parameter in the closed interval [0, 1].
    dv_dt
        Estimated temporal derivative of the functional.
    coherence_score
        Coherence score in the closed interval [0, 1].
    """

    v: float
    v_normalised: float
    r_global: float
    dv_dt: float
    coherence_score: float


def classify_brainwave_band(frequency_hz: float) -> str:
    """Classify a non-negative frequency using conventional EEG bands.

    Parameters
    ----------
    frequency_hz
        Frequency in hertz. Values must be finite and non-negative.

    Returns
    -------
    str
        One of ``delta``, ``theta``, ``alpha``, ``beta``, or ``gamma``.

    Raises
    ------
    ValueError
        If the frequency is negative or non-finite.
    """
    if not math.isfinite(frequency_hz) or frequency_hz < 0.0:
        raise ValueError("frequency_hz must be finite and non-negative")
    if frequency_hz < 4.0:
        return "delta"
    if frequency_hz < 8.0:
        return "theta"
    if frequency_hz < 13.0:
        return "alpha"
    if frequency_hz < 30.0:
        return "beta"
    return "gamma"


def _number(value: object, name: str) -> float:
    """Return ``value`` as a float, refusing anything that is not a JSON number.

    Socket clients send raw JSON, so a string, list or boolean can arrive where a
    number belongs; Python's own error text for those must not reach the caller.
    An integer too large for a float reads as infinite, so the finiteness check
    that follows refuses it with the field's sentence.
    """
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number")
    try:
        return float(value)
    except OverflowError:
        return math.inf


def _require_positive_finite(value: object, name: str) -> float:
    number = _number(value, name)
    if not math.isfinite(number) or number <= 0.0:
        raise ValueError(f"{name} must be finite and greater than zero")
    return number


def _require_non_negative_finite(value: object, name: str) -> float:
    number = _number(value, name)
    if not math.isfinite(number) or number < 0.0:
        raise ValueError(f"{name} must be finite and non-negative")
    return number


def _finite_phases(values: object) -> list[float] | None:
    """Return 16 finite phases as floats, or ``None`` when ``values`` is not that."""
    if not isinstance(values, (list, tuple)) or len(values) != _SCPN_LAYER_COUNT:
        return None
    phases: list[float] = []
    for value in values:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return None
        try:
            phase = float(value)
        except OverflowError:
            return None
        if not math.isfinite(phase):
            return None
        phases.append(phase)
    return phases


def _require_positive_integer(value: int, name: str) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError(f"{name} must be a positive integer")


class SCPNBridge:
    """Stateful bridge for compiled UPDE evolution and SEC evaluation.

    Parameters
    ----------
    dt
        Positive UPDE integration interval, in seconds.
    field_pressure
        Finite external field-pressure coefficient.
    noise_amplitude
        Non-negative stochastic-noise amplitude.
    initial_theta
        Optional reproducible 16-layer phase state, in radians. A fresh random
        state is created when omitted.
    """

    def __init__(
        self,
        dt: float = 0.01,
        field_pressure: float = 0.1,
        noise_amplitude: float = 0.05,
        initial_theta: list[float] | None = None,
    ) -> None:
        _require_rust()
        step_dt = _require_positive_finite(dt, "dt")
        pressure = _number(field_pressure, "field_pressure")
        if not math.isfinite(pressure):
            raise ValueError("field_pressure must be finite")
        noise = _require_non_negative_finite(noise_amplitude, "noise_amplitude")
        phases = None if initial_theta is None else _finite_phases(initial_theta)
        if initial_theta is not None and phases is None:
            raise ValueError("initial_theta must contain 16 finite phase values")
        self._stepper = RustUPDEStepper(step_dt, pressure, noise)
        self._sec = RustSECFunctional()
        state = (
            RustUPDEStepper.random_state()
            if phases is None
            else RustUPDEStepper.create_state(phases)
        )
        self._theta: list[float] = state["theta"]
        self._t: float = state["t"]
        self._r_global: float = state["r_global"]
        self._step_count: int = state["step_count"]
        self._prev_theta: list[float] | None = None

    @property
    def theta(self) -> list[float]:
        """Return a copy of the current 16-layer phase state."""
        return list(self._theta)

    @property
    def r_global(self) -> float:
        """Return the current Kuramoto order parameter."""
        return self._r_global

    @property
    def step_count(self) -> int:
        """Return the cumulative number of completed integration steps."""
        return self._step_count

    def step(self, n_steps: int = 1) -> UPDESnapshot:
        """Advance the compiled UPDE solver.

        Parameters
        ----------
        n_steps
            Positive number of integration steps.

        Returns
        -------
        UPDESnapshot
            Cumulative state after the requested steps.

        Raises
        ------
        ValueError
            If ``n_steps`` is not a positive integer.
        """
        _require_positive_integer(n_steps, "n_steps")
        self._prev_theta = list(self._theta)
        result = self._stepper.run(self._theta, n_steps)
        self._theta = result["theta"]
        self._t += result["t"]
        self._r_global = result["r_global"]
        self._step_count += result["step_count"]
        return UPDESnapshot(
            theta=list(self._theta),
            t=self._t,
            r_global=self._r_global,
            step_count=self._step_count,
        )

    def evaluate_sec(self, dt: float = 0.01) -> SECSnapshot:
        """Evaluate the compiled SEC functional on the current state.

        Parameters
        ----------
        dt
            Positive SEC derivative interval, in seconds.

        Returns
        -------
        SECSnapshot
            Current functional and coherence values.

        Raises
        ------
        ValueError
            If ``dt`` is non-finite or not greater than zero.
        """
        sec_dt = _require_positive_finite(dt, "dt")
        result = self._sec.evaluate(self._theta, self._prev_theta, sec_dt)
        return SECSnapshot(
            v=result["v"],
            v_normalised=result["v_normalised"],
            r_global=result["r_global"],
            dv_dt=result["dv_dt"],
            coherence_score=result["coherence_score"],
        )

    def audio_mapping(self) -> AudioMapping:
        """Map current UPDE state to audio parameters.

        Returns
        -------
        AudioMapping
            Beat frequency, entrainment intensity, spatial angle, EEG band,
            and high-coherence mode derived from the current phase state.
        """
        r = self._r_global
        # Layer 2 phase velocity -> beat frequency (0.5-40 Hz)
        if self._prev_theta is not None:
            dphi = abs(self._theta[1] - self._prev_theta[1])
            beat_hz = max(0.5, min(40.0, dphi * 10.0))
        else:
            beat_hz = 10.0

        # Layer 7 phase -> spatial rotation
        spatial_angle = math.degrees(self._theta[6])

        return {
            "entrainment_intensity": r,
            "beat_hz": beat_hz,
            "brainwave_band": classify_brainwave_band(beat_hz),
            "spatial_angle_deg": spatial_angle % 360.0,
            "theurgic_mode": r > 0.95,
        }

    def reset(self) -> None:
        """Reset the bridge to a fresh random 16-layer state."""
        state = RustUPDEStepper.random_state()
        self._theta = state["theta"]
        self._t = state["t"]
        self._r_global = state["r_global"]
        self._step_count = state["step_count"]
        self._prev_theta = None


class StochasticSCPNBridge:
    """Bridge for the compiled bit-stream stochastic SCPN engine.

    Parameters
    ----------
    num_oscillators
        Positive number of phase oscillators.
    bit_len
        Positive stochastic bit-stream length.
    dt
        Positive integration interval, in seconds.
    """

    def __init__(self, num_oscillators: int = 16, bit_len: int = 1024, dt: float = 0.01) -> None:
        _require_rust()
        _require_positive_integer(num_oscillators, "num_oscillators")
        _require_positive_integer(bit_len, "bit_len")
        _require_positive_finite(dt, "dt")
        self._engine = RustStochasticSCPN(num_oscillators, bit_len, dt)
        self._step_count = 0
        self._dt = dt

    @property
    def theta(self) -> list[float]:
        """Return a copy of the stochastic oscillator phases."""
        return list(self._engine.phases)

    @property
    def r_global(self) -> float:
        """Return the Kuramoto order parameter of the oscillator phases."""
        phases = self._engine.phases
        n = len(phases)
        sum_cos = sum(math.cos(p) for p in phases)
        sum_sin = sum(math.sin(p) for p in phases)
        return math.sqrt(sum_cos**2 + sum_sin**2) / n

    @property
    def step_count(self) -> int:
        """Return the cumulative number of stochastic integration steps."""
        return self._step_count

    def step(self, n_steps: int = 1) -> UPDESnapshot:
        """Advance the compiled stochastic SCPN engine.

        Parameters
        ----------
        n_steps
            Positive number of stochastic integration steps.

        Returns
        -------
        UPDESnapshot
            Cumulative stochastic state after the requested steps.

        Raises
        ------
        ValueError
            If ``n_steps`` is not a positive integer.
        """
        _require_positive_integer(n_steps, "n_steps")
        for _ in range(n_steps):
            self._engine.step()
            self._step_count += 1

        return UPDESnapshot(
            theta=self.theta,
            t=self._step_count * self._dt,
            r_global=self.r_global,
            step_count=self._step_count,
        )
