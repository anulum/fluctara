# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LIF
"""REST endpoints for leaky integrate-and-fire entrainment analysis."""

from __future__ import annotations

import cmath
import math
import random
from dataclasses import dataclass
from datetime import UTC, datetime
from statistics import mean
from typing import Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/v1/lif", tags=["lif"])


@dataclass
class LIFNeuronConfig:
    """Configuration for the LIF neuron model."""

    v_rest: float = 0.0
    v_threshold: float = 1.0
    tau_mem: float = 20.0
    noise_std: float = 0.0
    refractory_ms: float = 2.0


class LIFNeuronEntrainment:
    """Leaky integrate-and-fire model for rhythmic entrainment dynamics."""

    def __init__(self, config: LIFNeuronConfig | None = None) -> None:
        self.config = config or LIFNeuronConfig()
        self.v_mem = self.config.v_rest
        self.refractory_counter = 0.0
        self._rng = random.Random()

    def reset(self) -> None:
        """Reset the neuron state."""

        self.v_mem = self.config.v_rest
        self.refractory_counter = 0.0

    def step(self, input_current: float, dt_ms: float = 1.0) -> int:
        """Advance the model by one time step."""

        if self.refractory_counter > 0:
            self.refractory_counter -= dt_ms
            return 0

        leak = (self.config.v_rest - self.v_mem) / self.config.tau_mem
        self.v_mem += (leak + input_current) * dt_ms

        if self.config.noise_std > 0:
            self.v_mem += self._rng.gauss(0.0, self.config.noise_std * math.sqrt(dt_ms))

        if self.v_mem >= self.config.v_threshold:
            self.v_mem = self.config.v_rest
            self.refractory_counter = self.config.refractory_ms
            return 1

        return 0

    def simulate_entrainment(
        self,
        entrainment_freq_hz: float,
        duration_s: float = 1.0,
        amplitude: float = 0.5,
        dt_ms: float = 0.1,
    ) -> dict[str, Any]:
        """Simulate neural response to rhythmic entrainment stimulus."""

        self.reset()

        n_steps = max(1, int(duration_s * 1000.0 / dt_ms))
        spikes: list[int] = []
        v_trace: list[float] = []

        for i in range(n_steps):
            t_ms = i * dt_ms
            phase = 2.0 * math.pi * entrainment_freq_hz * (t_ms / 1000.0)
            input_current = amplitude * (1.0 + math.sin(phase)) / 2.0

            spike = self.step(input_current, dt_ms)
            spikes.append(spike)
            v_trace.append(self.v_mem)

        spike_times = [i * dt_ms for i, spike in enumerate(spikes) if spike == 1]
        firing_rate = len(spike_times) / duration_s if duration_s > 0 else 0.0

        plv = 0.0
        if len(spike_times) > 1:
            phases = [2.0 * math.pi * entrainment_freq_hz * (t / 1000.0) for t in spike_times]
            phase_vectors = [cmath.exp(1j * phase) for phase in phases]
            plv = abs(sum(phase_vectors) / len(phase_vectors))

        if plv > 0.7:
            quality = "strong"
        elif plv > 0.4:
            quality = "moderate"
        else:
            quality = "weak"

        return {
            "firing_rate_hz": firing_rate,
            "spike_count": sum(spikes),
            "phase_locking_value": plv,
            "entrainment_quality": quality,
            "mean_membrane_potential": mean(v_trace) if v_trace else self.v_mem,
            "entrainment_freq_hz": entrainment_freq_hz,
        }


class LIFEntrainmentRequest(BaseModel):
    """Request for LIF neuron entrainment simulation."""

    entrainment_freq_hz: float = Field(..., ge=0.1, le=100.0, description="Entrainment frequency")
    duration_s: float = Field(1.0, ge=0.1, le=10.0, description="Simulation duration in seconds")
    amplitude: float = Field(0.5, ge=0.1, le=1.0, description="Stimulus amplitude")
    tau_mem: float = Field(20.0, ge=5.0, le=100.0, description="Membrane time constant (ms)")
    noise_std: float = Field(0.0, ge=0.0, le=0.5, description="Noise standard deviation")


@router.post("/simulate-entrainment")
def simulate_lif_entrainment(request: LIFEntrainmentRequest) -> dict[str, Any]:
    """Simulate neural entrainment using a leaky integrate-and-fire model."""

    neuron = LIFNeuronEntrainment(
        LIFNeuronConfig(
            tau_mem=request.tau_mem,
            noise_std=request.noise_std,
        )
    )
    result = neuron.simulate_entrainment(
        entrainment_freq_hz=request.entrainment_freq_hz,
        duration_s=request.duration_s,
        amplitude=request.amplitude,
    )

    plv = result["phase_locking_value"]
    if plv < 0.4:
        recommendations = [
            "Increase stimulus amplitude for stronger entrainment",
            "Consider longer exposure duration",
        ]
    elif plv < 0.7:
        recommendations = ["Entrainment is moderate - maintain current parameters"]
    else:
        recommendations = ["Strong entrainment achieved - excellent phase-locking"]

    return {
        "simulation": result,
        "model_config": {
            "tau_mem_ms": request.tau_mem,
            "v_threshold": 1.0,
            "refractory_ms": 2.0,
            "noise_std": request.noise_std,
        },
        "recommendations": recommendations,
        "interpretation": {
            "phase_locking_value": "Measures how well spikes align with stimulus phase (0-1)",
            "firing_rate": "Number of action potentials per second",
            "entrainment_quality": "Overall assessment based on PLV thresholds",
        },
        "timestamp": datetime.now(UTC).isoformat(),
    }


@router.get("/frequency-response")
def get_lif_frequency_response(
    min_freq: float = Query(1.0, ge=0.1, le=50.0, description="Minimum frequency"),
    max_freq: float = Query(50.0, ge=1.0, le=100.0, description="Maximum frequency"),
    steps: int = Query(10, ge=5, le=50, description="Number of frequency steps"),
) -> dict[str, Any]:
    """Generate a frequency response curve for the LIF neuron model."""

    if steps == 1:
        frequencies = [float(min_freq)]
    else:
        interval = (max_freq - min_freq) / float(steps - 1)
        frequencies = [float(min_freq + (interval * idx)) for idx in range(steps)]

    neuron = LIFNeuronEntrainment()
    response_curve: list[dict[str, Any]] = []

    for freq in frequencies:
        result = neuron.simulate_entrainment(
            entrainment_freq_hz=float(freq),
            duration_s=1.0,
            amplitude=0.5,
        )
        response_curve.append(
            {
                "frequency_hz": float(freq),
                "phase_locking_value": result["phase_locking_value"],
                "firing_rate_hz": result["firing_rate_hz"],
                "entrainment_quality": result["entrainment_quality"],
            }
        )

    best_idx = max(
        range(len(response_curve)),
        key=lambda idx: response_curve[idx]["phase_locking_value"],
    )
    optimal_freq = response_curve[best_idx]["frequency_hz"]

    return {
        "frequency_response": response_curve,
        "frequency_range_hz": {"min": min_freq, "max": max_freq},
        "optimal_frequency_hz": optimal_freq,
        "peak_plv": response_curve[best_idx]["phase_locking_value"],
        "model_info": {
            "type": "Leaky Integrate-and-Fire",
            "tau_mem_ms": 20.0,
            "stimulus_amplitude": 0.5,
        },
        "brainwave_bands_in_range": {
            "delta": (0.5, 4.0),
            "theta": (4.0, 8.0),
            "alpha": (8.0, 13.0),
            "beta": (13.0, 30.0),
            "gamma": (30.0, 100.0),
        },
        "timestamp": datetime.now(UTC).isoformat(),
    }


@router.get("/brainwave-entrainment")
def analyze_brainwave_entrainment() -> dict[str, Any]:
    """Analyse entrainment effectiveness for standard brainwave bands."""

    brainwave_bands = {
        "delta": 2.0,
        "theta": 6.0,
        "alpha": 10.0,
        "beta": 20.0,
        "gamma": 40.0,
    }

    neuron = LIFNeuronEntrainment()
    results: dict[str, dict[str, Any]] = {}

    for band, freq in brainwave_bands.items():
        result = neuron.simulate_entrainment(
            entrainment_freq_hz=freq,
            duration_s=2.0,
            amplitude=0.5,
        )
        results[band] = {
            "frequency_hz": freq,
            "phase_locking_value": result["phase_locking_value"],
            "firing_rate_hz": result["firing_rate_hz"],
            "entrainment_quality": result["entrainment_quality"],
            "ccw_applications": {
                "delta": "Sleep induction, deep relaxation",
                "theta": "Meditation, creativity, memory",
                "alpha": "Relaxation, focus, learning",
                "beta": "Concentration, alertness, cognition",
                "gamma": "Cognitive enhancement, binding, consciousness",
            }.get(band, ""),
        }

    ranked = sorted(results.items(), key=lambda item: item[1]["phase_locking_value"], reverse=True)

    return {
        "brainwave_entrainment_analysis": results,
        "effectiveness_ranking": [
            {"band": band, "plv": data["phase_locking_value"]} for band, data in ranked
        ],
        "model_insights": {
            "tau_mem_effect": "Longer time constants favour lower frequencies",
            "amplitude_effect": "Higher amplitude improves phase-locking",
            "noise_effect": "Moderate noise can enhance stochastic resonance",
        },
        "timestamp": datetime.now(UTC).isoformat(),
    }
