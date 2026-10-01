# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Single-neuron simulation API
"""Three stateless LIF model operations, without physiological observations."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import TypedDict

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from fluctara.lif import MAX_SEED, MODEL_VERSION, LIFSimulationRefused
from fluctara.lif import LIFNeuronConfig as LIFNeuronConfig
from fluctara.lif import LIFNeuronEntrainment as LIFNeuronEntrainment

router = APIRouter(prefix="/api/v1/lif", tags=["lif"])
_MODEL_CONTEXT = {
    "basis": "synthetic_single_neuron_model",
    "model_version": MODEL_VERSION,
    "implementation": "python-standard-library",
    "physiological_measurement": False,
}


class LIFEntrainmentRequest(BaseModel):
    """Finite simulation controls; no measured physiological input.

    Attributes
    ----------
    entrainment_freq_hz, duration_s, amplitude : float
        Drive frequency (0.1–100 Hz), duration (0.1–10 s) and peak drive (0–1).
    tau_mem, dt_ms : float
        Time constant (5–100 ms) and step interval, default 0.1 ms.
    noise_std : float
        Synthetic diffusion scale, 0–0.5 model units per sqrt(ms).
    seed : int
        Unsigned 64-bit repeatable noise seed, default 0.
    """

    model_config = ConfigDict(allow_inf_nan=False, strict=True, extra="forbid")
    entrainment_freq_hz: float = Field(ge=0.1, le=100.0)
    duration_s: float = Field(default=1.0, ge=0.1, le=10.0)
    amplitude: float = Field(default=0.5, ge=0.0, le=1.0)
    tau_mem: float = Field(default=20.0, ge=5.0, le=100.0)
    noise_std: float = Field(default=0.0, ge=0.0, le=0.5)
    dt_ms: float = Field(default=0.1, gt=0.0, le=100.0)
    seed: int = Field(default=0, ge=0, le=MAX_SEED)


class LIFFrequencyPoint(TypedDict):
    """One synthetic sweep point; phase locking is a model statistic."""

    frequency_hz: float
    phase_locking_value: float
    firing_rate_hz: float
    entrainment_quality: str


@router.post("/simulate-entrainment")
def simulate_lif_entrainment(request: LIFEntrainmentRequest) -> dict[str, object]:
    """Simulate one normalised neuron with a reproducible, bounded clock.

    Parameters
    ----------
    request : LIFEntrainmentRequest
        Validated drive, timing, noise and seed controls.

    Returns
    -------
    dict[str, object]
        Numerical summary and explicit synthetic basis; no device is actuated.

    Raises
    ------
    HTTPException
        422 for an invalid timestep or excessive step budget.
    """
    try:
        neuron = LIFNeuronEntrainment(
            LIFNeuronConfig(tau_mem=request.tau_mem, noise_std=request.noise_std, seed=request.seed)
        )
        result = neuron.simulate_entrainment(
            request.entrainment_freq_hz,
            duration_s=request.duration_s,
            amplitude=request.amplitude,
            dt_ms=request.dt_ms,
        )
    except LIFSimulationRefused as exc:
        raise HTTPException(422, str(exc)) from None
    quality = result["entrainment_quality"]
    return {
        **_MODEL_CONTEXT,
        "simulation": result,
        "model_config": {
            "tau_mem_ms": request.tau_mem,
            "v_threshold": 1.0,
            "refractory_ms": 2.0,
            "noise_std": request.noise_std,
            "dt_ms": request.dt_ms,
            "seed": request.seed,
            "potential_units": "arbitrary_model_units",
            "drive_units": "model_units_per_millisecond",
        },
        "recommendations": [
            f"The synthetic model has {quality} phase locking under its illustrative thresholds."
        ],
        "interpretation": {
            "phase_locking_value": (
                "Circular alignment of simulated spikes with the drive; "
                "not measured brain synchronisation."
            ),
            "firing_rate": "Simulated threshold crossings per second.",
            "entrainment_quality": (
                "Heuristic model categories at PLV 0.4 and 0.7; "
                "no biological effectiveness or personal advice."
            ),
        },
        "timestamp": datetime.now(UTC).isoformat(),
    }


@router.get("/frequency-response")
def get_lif_frequency_response(
    min_freq: float = Query(1.0, ge=0.1, le=50.0, allow_inf_nan=False),
    max_freq: float = Query(50.0, ge=1.0, le=100.0, allow_inf_nan=False),
    steps: int = Query(10, ge=5, le=50),
) -> dict[str, object]:
    """Compare the same noiseless synthetic neuron over an ascending frequency grid.

    Parameters
    ----------
    min_freq, max_freq : float
        Included endpoints in Hz, with minimum not greater than maximum.
    steps : int
        5 through 50 points; each runs one second at a 0.1 ms timestep.

    Returns
    -------
    dict[str, object]
        Model-only statistics and the first grid point attaining maximum PLV.

    Raises
    ------
    HTTPException
        422 if the maximum is below the minimum.
    """
    if min_freq > max_freq:
        raise HTTPException(422, "The maximum frequency must not be below the minimum")
    frequencies = [min_freq + (max_freq - min_freq) * index / (steps - 1) for index in range(steps)]
    frequencies[0], frequencies[-1] = min_freq, max_freq
    neuron = LIFNeuronEntrainment()
    response_curve: list[LIFFrequencyPoint] = []
    for frequency in frequencies:
        result = neuron.simulate_entrainment(frequency)
        response_curve.append(
            {
                "frequency_hz": frequency,
                "phase_locking_value": result["phase_locking_value"],
                "firing_rate_hz": result["firing_rate_hz"],
                "entrainment_quality": result["entrainment_quality"],
            }
        )
    best = max(response_curve, key=lambda row: row["phase_locking_value"])
    return {
        **_MODEL_CONTEXT,
        "frequency_response": response_curve,
        "frequency_range_hz": {"min": min_freq, "max": max_freq},
        "optimal_frequency_hz": best["frequency_hz"],
        "peak_plv": best["phase_locking_value"],
        "model_info": {
            "type": "Leaky Integrate-and-Fire",
            "tau_mem_ms": 20.0,
            "stimulus_amplitude": 0.5,
            "duration_s": 1.0,
            "dt_ms": 0.1,
            "seed": 0,
            "optimal_frequency_basis": "maximum_on_this_synthetic_model_grid",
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
def analyze_brainwave_entrainment() -> dict[str, object]:
    """Compare five illustrative input frequencies in the same synthetic neuron.

    Returns
    -------
    dict[str, object]
        Existing band/ranking keys with model-only meanings and fixed parameters;
        no physiological measurement, therapeutic ranking or recommended dose.
    """
    bands = {"delta": 2.0, "theta": 6.0, "alpha": 10.0, "beta": 20.0, "gamma": 40.0}
    neuron = LIFNeuronEntrainment()
    results: dict[str, dict[str, object]] = {}
    scores: list[tuple[str, float]] = []
    for band, frequency in bands.items():
        result = neuron.simulate_entrainment(frequency, duration_s=2.0)
        results[band] = {
            "frequency_hz": frequency,
            "phase_locking_value": result["phase_locking_value"],
            "firing_rate_hz": result["firing_rate_hz"],
            "entrainment_quality": result["entrainment_quality"],
            "ccw_applications": f"Illustrative {band} input to the synthetic model.",
        }
        scores.append((band, result["phase_locking_value"]))
    scores.sort(key=lambda row: row[1], reverse=True)
    return {
        **_MODEL_CONTEXT,
        "brainwave_entrainment_analysis": results,
        "effectiveness_ranking": [{"band": band, "plv": score} for band, score in scores],
        "ranking_basis": "synthetic_model_phase_locking",
        "model_insights": {
            "tau_mem_effect": "The time constant sets the leak term in the declared model.",
            "amplitude_effect": "Amplitude scales the synthetic input drive.",
            "noise_effect": "The noise scale controls reproducible synthetic Gaussian diffusion.",
        },
        "timestamp": datetime.now(UTC).isoformat(),
    }
