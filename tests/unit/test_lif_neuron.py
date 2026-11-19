# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Single-neuron simulation behaviour
"""Exercise the public LIF model through genuine numerical inputs and outputs."""

from __future__ import annotations

import math
from dataclasses import replace
from typing import cast

import pytest

from fluctara.api.v1.lif import LIFNeuronConfig, LIFNeuronEntrainment
from fluctara.lif import LIFSimulationRefused


@pytest.mark.parametrize("duration", [-1.0, 0.0])
def test_invalid_duration_refused_without_advancing(duration: float) -> None:
    """A nonpositive duration cannot invent a simulated sample or reset state."""
    neuron = LIFNeuronEntrainment()
    neuron.step(0.1)
    before = neuron.v_mem
    with pytest.raises(ValueError):
        neuron.simulate_entrainment(10.0, duration_s=duration)
    assert neuron.v_mem == before


@pytest.mark.parametrize("step", [-0.1, 0.0])
def test_invalid_timestep_refused(step: float) -> None:
    """A nonpositive timestep is refused before division or model iteration."""
    with pytest.raises(ValueError):
        LIFNeuronEntrainment().simulate_entrainment(10.0, duration_s=0.1, dt_ms=step)


def test_zero_time_constant_refused() -> None:
    """A zero membrane time constant fails at configuration admission."""
    with pytest.raises(ValueError):
        LIFNeuronEntrainment(LIFNeuronConfig(tau_mem=0.0))


def test_noisy_default_replay_is_deterministic() -> None:
    """The default declared seed makes a complete noisy simulation repeatable."""
    neuron = LIFNeuronEntrainment(LIFNeuronConfig(noise_std=0.3))
    first = neuron.simulate_entrainment(10.0, duration_s=0.2)
    second = neuron.simulate_entrainment(10.0, duration_s=0.2)
    assert first == second


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("v_rest", True),
        ("v_rest", "0"),
        ("v_rest", float("nan")),
        ("v_rest", float("inf")),
        ("v_rest", 2**4096),
        ("v_rest", -33),
        ("v_threshold", 33),
        ("v_threshold", 0),
        ("tau_mem", 0.09),
        ("tau_mem", 1001),
        ("noise_std", -0.1),
        ("noise_std", 1.01),
        ("refractory_ms", -0.1),
        ("refractory_ms", 1001),
        ("seed", True),
        ("seed", 1.0),
        ("seed", -1),
        ("seed", 2**64),
    ],
)
def test_configuration_admission(field: str, value: object) -> None:
    """Invalid configuration is refused through the public configuration constructor."""
    with pytest.raises(LIFSimulationRefused):
        replace(LIFNeuronConfig(), **{field: cast(int, value)})


def test_constructor_requires_configuration() -> None:
    """An unrelated object cannot become mutable model configuration."""
    with pytest.raises(LIFSimulationRefused, match="validated"):
        LIFNeuronEntrainment(cast(LIFNeuronConfig, {}))


@pytest.mark.parametrize("current", [True, "1", float("nan"), float("inf"), -33, 33, 2**4096])
def test_step_admission_preserves_state(current: object) -> None:
    """Invalid direct currents leave potential and refractory time unchanged."""
    neuron = LIFNeuronEntrainment()
    assert neuron.step(2.0) == 1
    before = (neuron.v_mem, neuron.refractory_counter)
    with pytest.raises(LIFSimulationRefused):
        neuron.step(cast(float, current))
    assert (neuron.v_mem, neuron.refractory_counter) == before


@pytest.mark.parametrize("interval", [0.0, -1.0, 21.0, 101.0, float("nan"), True])
def test_direct_timestep_admission(interval: object) -> None:
    """Direct integration refuses unstable or invalid timesteps before mutation."""
    neuron = LIFNeuronEntrainment()
    with pytest.raises(LIFSimulationRefused):
        neuron.step(0.2, cast(float, interval))
    assert neuron.v_mem == 0.0


def test_constant_drive_euler_and_partial_interval() -> None:
    """A 2.5 ms constant drive integrates its final half-step analytically."""
    neuron = LIFNeuronEntrainment(LIFNeuronConfig(tau_mem=10.0, v_threshold=32.0))
    result = neuron.simulate_entrainment(0.0, duration_s=0.0025, amplitude=0.4, dt_ms=1.0)
    assert result["steps"] == 3
    assert neuron.v_mem == pytest.approx(0.461)
    assert result["mean_membrane_potential"] == pytest.approx((0.2 + 0.38 + 0.461) / 3)
    assert result["duration_s"] == 0.0025
    assert result["spike_count"] == 0
    assert result["plv_status"] == "insufficient_cycles"


def test_fractional_grid_does_not_invent_zero_length_step() -> None:
    """Binary rounding of a whole interval never creates an extra clock sample."""
    result = LIFNeuronEntrainment().simulate_entrainment(
        0.0, duration_s=0.0021000000000000003, amplitude=0.0, dt_ms=0.3
    )
    assert result["steps"] == 7
    assert result["mean_membrane_potential"] == 0.0


def test_refractory_hold_and_active_remainder() -> None:
    """A partial hold consumes only its remaining time before integrating drive."""
    neuron = LIFNeuronEntrainment(LIFNeuronConfig(refractory_ms=1.5))
    assert neuron.step(2.0) == 1
    assert neuron.v_mem == 0.0
    assert neuron.step(0.4) == 0
    assert neuron.v_mem == 0.0
    assert neuron.refractory_counter == 0.5
    assert neuron.step(0.4) == 0
    assert neuron.v_mem == pytest.approx(0.2)
    assert neuron.refractory_counter == 0.0
    assert neuron.step(0.0) == 0
    assert neuron.v_mem == pytest.approx(0.19)
    neuron.reset()
    assert (neuron.v_mem, neuron.refractory_counter) == (0.0, 0.0)


def test_noisy_step_scales_with_active_time_and_resets() -> None:
    """The same first random draw scales as sqrt(dt), and reset restores it."""
    config = LIFNeuronConfig(noise_std=0.2, v_threshold=32.0, seed=17)
    short = LIFNeuronEntrainment(config)
    long = LIFNeuronEntrainment(config)
    short.step(0.0, 1.0)
    long.step(0.0, 4.0)
    assert long.v_mem == pytest.approx(short.v_mem * 2.0)
    first = short.v_mem
    short.step(0.0)
    short.reset()
    short.step(0.0)
    assert short.v_mem == first


def test_spike_clock_and_constant_drive_has_no_phase() -> None:
    """A known constant-drive train has an exact crossing count but no drive phase to lock to.

    At 0 Hz every spike used to read phase 0, so a constant drive scored PLV 1.0, "strong".
    """
    neuron = LIFNeuronEntrainment(LIFNeuronConfig(refractory_ms=0.0))
    result = neuron.simulate_entrainment(0.0, duration_s=0.01, amplitude=1.0, dt_ms=1.0)
    assert result["spike_count"] == 3
    assert result["firing_rate_hz"] == 300.0
    assert result["phase_locking_value"] == 0.0
    assert result["entrainment_quality"] == "weak"
    assert result["plv_status"] == "insufficient_cycles"


@pytest.mark.parametrize(("frequency", "duration"), [(0.1, 0.1), (0.1, 1.0), (0.5, 1.0)])
def test_less_than_one_drive_cycle_has_no_phase_locking(frequency: float, duration: float) -> None:
    """Within part of a cycle every spike shares nearly one phase: 0.1 Hz over 1 s read 0.98."""
    result = LIFNeuronEntrainment().simulate_entrainment(frequency, duration, 1.0, 0.1)
    assert result["spike_count"] > 1
    assert (result["phase_locking_value"], result["plv_status"]) == (0.0, "insufficient_cycles")


def test_phase_locking_uses_only_whole_cycles() -> None:
    """Spikes after the last whole cycle do not enter the phase-locking value."""
    neuron = LIFNeuronEntrainment(LIFNeuronConfig(refractory_ms=0.0))
    whole = neuron.simulate_entrainment(100.0, 0.01, 1.0, 1.0)
    longer = neuron.simulate_entrainment(100.0, 0.015, 1.0, 1.0)
    assert longer["spike_count"] > whole["spike_count"]
    assert longer["phase_locking_value"] == whole["phase_locking_value"]


@pytest.mark.parametrize(
    ("frequency", "duration", "amplitude", "interval"),
    [
        (-1.0, 0.1, 0.5, 0.1),
        (101.0, 0.1, 0.5, 0.1),
        (10.0, 10.1, 0.5, 0.1),
        (10.0, 0.1, -0.1, 0.1),
        (10.0, 0.1, 1.1, 0.1),
        (10.0, 0.1, 0.5, 21.0),
        (10.0, 0.1, 0.5, 0.00001),
        (10.0, 0.1, 0.5, 5e-324),
    ],
)
def test_simulation_limits_preserve_existing_state(
    frequency: float, duration: float, amplitude: float, interval: float
) -> None:
    """Unstable or excessive simulations refuse before resetting an existing neuron."""
    neuron = LIFNeuronEntrainment()
    neuron.step(0.1)
    with pytest.raises(LIFSimulationRefused):
        neuron.simulate_entrainment(frequency, duration, amplitude, interval)
    assert neuron.v_mem == 0.1


def test_seed_changes_noisy_results() -> None:
    """Distinct declared seeds control genuine synthetic trajectories."""
    a = LIFNeuronEntrainment(LIFNeuronConfig(noise_std=0.3, seed=1))
    b = LIFNeuronEntrainment(LIFNeuronConfig(noise_std=0.3, seed=2))
    assert a.simulate_entrainment(10.0, 0.2) != b.simulate_entrainment(10.0, 0.2)


def test_maximum_budget_is_admitted() -> None:
    """The documented maximum integrates exactly 100000 zero-drive intervals."""
    result = LIFNeuronEntrainment().simulate_entrainment(0.0, 10.0, 0.0)
    assert result["steps"] == 100_000
    assert result["spike_count"] == 0


def test_sinusoidal_drive_uses_interval_start_and_end_spike_clock() -> None:
    """A six-step sinusoid crosses at 2, 4 and 6 ms; 0.6 of a cycle has no PLV."""
    neuron = LIFNeuronEntrainment(LIFNeuronConfig(refractory_ms=0.0))
    result = neuron.simulate_entrainment(100.0, 0.006, 1.0, 1.0)
    assert result["spike_count"] == 3
    assert result["firing_rate_hz"] == 500.0
    assert result["plv_status"] == "insufficient_cycles"
    assert result["mean_membrane_potential"] == pytest.approx(
        (0.5 + (1 + math.sin(0.4 * math.pi)) / 2 + (1 + math.sin(0.8 * math.pi)) / 2) / 6
    )


def test_one_whole_cycle_has_independently_known_plv() -> None:
    """Over one 10 ms cycle the spikes at 2, 4 and 6 ms have phases 0.4π, 0.8π and 1.2π."""
    neuron = LIFNeuronEntrainment(LIFNeuronConfig(refractory_ms=0.0))
    result = neuron.simulate_entrainment(100.0, 0.01, 1.0, 1.0)
    assert result["spike_count"] == 3
    assert result["phase_locking_value"] == pytest.approx((1 + 2 * math.cos(0.4 * math.pi)) / 3)
    assert result["entrainment_quality"] == "moderate"
    assert result["plv_status"] == "available"
