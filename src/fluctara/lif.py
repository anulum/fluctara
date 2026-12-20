# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Reproducible single-neuron simulation
"""Bounded normalised forward-Euler LIF simulation, without measured brain data.

The drift is ``dV/dt = (Vrest - V)/tau + I``, with time in milliseconds,
potential in arbitrary model units and current in model units per millisecond.
Threshold/reset follows the integrate-and-fire definition in Gerstner et al.,
*Neuronal Dynamics*, section 1.3. FLUCTARA's normalisation and parameter bounds
are product choices; this model has no biological calibration.
"""

from __future__ import annotations

import cmath
import math
import random
from dataclasses import dataclass
from statistics import mean
from typing import Literal, TypedDict

MODEL_VERSION = "fluctara.lif.v1"
MAX_STEPS = 100_000
MAX_SEED = 2**64 - 1


class LIFSimulationRefused(ValueError):
    """An authored refusal of invalid or excessive single-neuron simulation input."""


def _real(value: float, lower: float, upper: float, *, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise LIFSimulationRefused("Simulation parameters must be finite real numbers")
    if isinstance(value, float) and not math.isfinite(value):
        raise LIFSimulationRefused("Simulation parameters must be finite real numbers")
    if not lower <= value <= upper or (positive and value == 0.0):
        raise LIFSimulationRefused("Simulation parameter is outside its documented range")
    return float(value)


@dataclass(frozen=True)
class LIFNeuronConfig:
    """Normalised single-neuron parameters and reproducible noise seed.

    Attributes
    ----------
    v_rest : float
        Arbitrary potential units in [-32, 32]; threshold must exceed rest.
    v_threshold : float
        Arbitrary potential units in [-32, 32]; threshold must exceed rest.
    tau_mem : float
        Membrane time constant in milliseconds, 0.1 through 1000.
    noise_std : float
        Synthetic diffusion scale in model units per sqrt(ms), 0 through 1.
    refractory_ms : float
        Reset-potential hold time in milliseconds, 0 through 1000.
    seed : int
        Unsigned 64-bit seed, restored by every reset; default 0.
    """

    v_rest: float = 0.0
    v_threshold: float = 1.0
    tau_mem: float = 20.0
    noise_std: float = 0.0
    refractory_ms: float = 2.0
    seed: int = 0

    def __post_init__(self) -> None:
        """Refuse invalid configuration before any model state is allocated."""
        _real(self.v_rest, -32.0, 32.0)
        _real(self.v_threshold, -32.0, 32.0)
        _real(self.tau_mem, 0.1, 1000.0)
        _real(self.noise_std, 0.0, 1.0)
        _real(self.refractory_ms, 0.0, 1000.0)
        if self.v_threshold <= self.v_rest:
            raise LIFSimulationRefused("The model threshold must exceed its resting potential")
        if isinstance(self.seed, bool) or not isinstance(self.seed, int):
            raise LIFSimulationRefused("The simulation seed must be an unsigned 64-bit integer")
        if not 0 <= self.seed <= MAX_SEED:
            raise LIFSimulationRefused("The simulation seed must be an unsigned 64-bit integer")


#: Whether a phase-locking value was computed: ``insufficient_cycles`` when the run spans
#: less than one full drive cycle (phase is then undefined, so locking cannot be judged),
#: ``insufficient_spikes`` when fewer than two spikes fall within the whole cycles.
PLVStatus = Literal["available", "insufficient_spikes", "insufficient_cycles"]


class LIFSimulationResult(TypedDict):
    """Numerical model summary with clock, seed and synthetic PLV provenance."""

    firing_rate_hz: float
    spike_count: int
    phase_locking_value: float
    entrainment_quality: Literal["weak", "moderate", "strong"]
    mean_membrane_potential: float
    entrainment_freq_hz: float
    model_version: str
    implementation: str
    seed: int
    seed_decimal: str
    duration_s: float
    dt_ms: float
    steps: int
    plv_status: PLVStatus


class LIFNeuronEntrainment:
    """One synthetic neuron with reset, refractory hold and seeded diffusion.

    The instance holds the current membrane potential in ``v_mem`` after reset.
    Its ``refractory_counter`` tracks the non-negative time in milliseconds
    remaining at the reset potential.
    """

    def __init__(self, config: LIFNeuronConfig | None = None) -> None:
        """Validate ``config`` and initialise resting membrane potential and RNG state.

        Parameters
        ----------
        config : LIFNeuronConfig | None
            Validated immutable model parameters; defaults to the declared model.
            Optional.

        Raises
        ------
        LIFSimulationRefused
            If the configuration is not a validated LIFNeuronConfig.
        """
        if config is not None and not isinstance(config, LIFNeuronConfig):
            raise LIFSimulationRefused("A validated single-neuron configuration is required")
        self.config = config if config is not None else LIFNeuronConfig()
        self._rng = random.Random(self.config.seed)
        self.v_mem = self.config.v_rest
        self.refractory_counter = 0.0

    def reset(self) -> None:
        """Restore resting potential, refractory state and the declared noise seed."""
        self.v_mem = self.config.v_rest
        self.refractory_counter = 0.0
        self._rng.seed(self.config.seed)

    def _advance(self, input_current: float, dt_ms: float) -> int:
        if self.refractory_counter >= dt_ms:
            self.refractory_counter -= dt_ms
            return 0
        active = dt_ms - self.refractory_counter
        self.refractory_counter = 0.0
        leak = (self.config.v_rest - self.v_mem) / self.config.tau_mem
        self.v_mem += (leak + input_current) * active
        if self.config.noise_std > 0.0:
            self.v_mem += self._rng.gauss(0.0, self.config.noise_std * math.sqrt(active))
        if self.v_mem >= self.config.v_threshold:
            self.v_mem = self.config.v_rest
            self.refractory_counter = self.config.refractory_ms
            return 1
        return 0

    def step(self, input_current: float, dt_ms: float = 1.0) -> int:
        """Advance one interval, integrating only its non-refractory remainder.

        Parameters
        ----------
        input_current : float
            Constant model drive in [-32, 32] potential units per millisecond.
        dt_ms : float
            Positive interval up to min(tau_mem, 100) milliseconds.

        Returns
        -------
        int
            1 if a threshold crossing is detected at the interval end, else 0.

        Raises
        ------
        LIFSimulationRefused
            If the input or interval is invalid; model state stays unchanged.
        """
        current = _real(input_current, -32.0, 32.0)
        interval = _real(dt_ms, 0.0, 100.0, positive=True)
        if interval > self.config.tau_mem:
            raise LIFSimulationRefused("The timestep must not exceed the membrane time constant")
        return self._advance(current, interval)

    def plan_entrainment(
        self,
        entrainment_freq_hz: float,
        duration_s: float = 1.0,
        amplitude: float = 0.5,
        dt_ms: float = 0.1,
    ) -> tuple[float, float, float, float, int]:
        """Validate a complete request without resetting or advancing the neuron.

        Parameters
        ----------
        entrainment_freq_hz : float
            Synthetic drive frequency in [0, 100] Hz.
        duration_s : float
            Positive duration up to 10 seconds.
        amplitude : float
            Peak drive in [0, 1] model units per millisecond.
        dt_ms : float
            Positive interval up to min(tau_mem, 100) ms.

        Returns
        -------
        tuple[float, float, float, float, int]
            Normalised frequency, duration, amplitude, interval and step count.

        Raises
        ------
        LIFSimulationRefused
            For invalid controls, an unstable clock or more than 100000 steps.
        """
        frequency = _real(entrainment_freq_hz, 0.0, 100.0)
        duration = _real(duration_s, 0.0, 10.0, positive=True)
        level = _real(amplitude, 0.0, 1.0)
        interval = _real(dt_ms, 0.0, 100.0, positive=True)
        if interval > self.config.tau_mem:
            raise LIFSimulationRefused("The timestep must not exceed the membrane time constant")
        total_ms = duration * 1000.0
        if total_ms > MAX_STEPS * interval:
            raise LIFSimulationRefused("The simulation exceeds the 100000-step budget")
        count = min(MAX_STEPS, math.ceil(total_ms / interval))
        return frequency, duration, level, interval, count

    def simulate_entrainment(
        self,
        entrainment_freq_hz: float,
        duration_s: float = 1.0,
        amplitude: float = 0.5,
        dt_ms: float = 0.1,
    ) -> LIFSimulationResult:
        """Reset and simulate the complete bounded duration with sinusoidal drive.

        Parameters
        ----------
        entrainment_freq_hz : float
            Synthetic drive frequency in [0, 100] Hz; zero gives constant drive.
        duration_s : float
            Positive duration up to 10 seconds, including a final partial step.
        amplitude : float
            Peak drive in [0, 1] model units/ms; zero is a true zero input.
        dt_ms : float
            Positive interval up to min(tau_mem, 100) ms. At most 100000 steps.

        Returns
        -------
        LIFSimulationResult
            Post-reset potential mean, end-of-interval spike statistics and
            declared seed/clock. PLV is computed over the spikes within the whole
            drive cycles the run spans; under one full cycle (including a 0 Hz
            constant drive), or with fewer than two spikes in them, it is
            unavailable and represented by zero. Quality tiers are illustrative
            heuristics.

        Notes
        -----
        Drive is sampled at interval starts; spikes are detected at interval
        ends. Gaussian noise replays within the same Python Random runtime,
        without promising bit-identical sequences across Python versions.

        ``LIFSimulationRefused`` — If any parameter or step budget is invalid, before
        resetting state.
        """
        frequency, duration, level, interval, count = self.plan_entrainment(
            entrainment_freq_hz, duration_s, amplitude, dt_ms
        )
        total_ms = duration * 1000.0
        self.reset()
        spikes: list[float] = []
        potentials: list[float] = []
        for index in range(count):
            start = index * interval
            stop = total_ms if index == count - 1 else (index + 1) * interval
            if stop <= start:
                continue
            phase = 2.0 * math.pi * frequency * start / 1000.0
            current = level * (1.0 + math.sin(phase)) / 2.0
            if self._advance(current, stop - start):
                spikes.append(stop / 1000.0)
            potentials.append(self.v_mem)
        # Phase locking is judged over whole drive cycles only: within part of a cycle
        # every spike shares nearly the same phase, so any firing would read as locked.
        cycles = math.floor(frequency * duration)
        locked = [t for t in spikes if t * frequency <= cycles] if cycles >= 1 else []
        plv = 0.0
        plv_status: PLVStatus = "insufficient_cycles" if cycles < 1 else "insufficient_spikes"
        if len(locked) > 1:
            plv = min(
                1.0, abs(sum(cmath.exp(2j * math.pi * frequency * t) for t in locked)) / len(locked)
            )
            plv_status = "available"
        quality: Literal["weak", "moderate", "strong"]
        if plv > 0.7:
            quality = "strong"
        elif plv > 0.4:
            quality = "moderate"
        else:
            quality = "weak"
        return {
            "firing_rate_hz": len(spikes) / duration,
            "spike_count": len(spikes),
            "phase_locking_value": plv,
            "entrainment_quality": quality,
            "mean_membrane_potential": mean(potentials),
            "entrainment_freq_hz": frequency,
            "model_version": MODEL_VERSION,
            "implementation": "python-standard-library",
            "seed": self.config.seed,
            "seed_decimal": str(self.config.seed),
            "duration_s": duration,
            "dt_ms": interval,
            "steps": len(potentials),
            "plv_status": plv_status,
        }
