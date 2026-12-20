# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Single-neuron request and preference contracts
"""Strict finite model controls and one versioned account preference document."""

from __future__ import annotations

from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from fluctara.lif import MAX_SEED, LIFNeuronConfig, LIFNeuronEntrainment


class LIFEntrainmentRequest(BaseModel):
    """Finite simulation controls; no measured physiological input.

    Attributes
    ----------
    model_config
        Pydantic validation settings for the request.
    entrainment_freq_hz : float
        Drive frequency (0.1–100 Hz), duration (0.1–10 s) and peak drive (0–1).
    duration_s : float
        Drive frequency (0.1–100 Hz), duration (0.1–10 s) and peak drive (0–1).
    amplitude : float
        Drive frequency (0.1–100 Hz), duration (0.1–10 s) and peak drive (0–1).
    tau_mem : float
        Time constant (5–100 ms) and step interval, default 0.1 ms.
    noise_std : float
        Synthetic diffusion scale, 0–0.5 model units per sqrt(ms).
    dt_ms : float
        Time constant (5–100 ms) and step interval, default 0.1 ms.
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


class LIFWorkspacePreferences(BaseModel):
    """All single-run and sweep controls saved explicitly by the account.

    Attributes
    ----------
    model_config
        Pydantic validation settings for the request.
    schema_version : Literal['fluctara.lif.workspace.v1']
        Exact supported preference format, fluctara.lif.workspace.v1.
    simulation : LIFEntrainmentRequest
        Complete single-run controls, admitted by the actual numerical owner.
    min_freq : float
        Sweep endpoints in Hz, 0.1–50 and 1–100 respectively, ascending.
    max_freq : float
        Sweep endpoints in Hz, 0.1–50 and 1–100 respectively, ascending.
    steps : int
        Number of sweep samples, 5 through 50.
    """

    model_config = ConfigDict(allow_inf_nan=False, strict=True, extra="forbid")
    schema_version: Literal["fluctara.lif.workspace.v1"] = "fluctara.lif.workspace.v1"
    simulation: LIFEntrainmentRequest
    min_freq: float = Field(default=1.0, ge=0.1, le=50.0)
    max_freq: float = Field(default=50.0, ge=1.0, le=100.0)
    steps: int = Field(default=10, ge=5, le=50)

    @model_validator(mode="after")
    def admit_model_and_sweep(self) -> Self:
        """Refuse unsimulatable clocks and descending grids before persistence."""
        if self.min_freq > self.max_freq:
            raise ValueError("The maximum frequency must not be below the minimum")
        request = self.simulation
        neuron = LIFNeuronEntrainment(
            LIFNeuronConfig(tau_mem=request.tau_mem, noise_std=request.noise_std, seed=request.seed)
        )
        neuron.plan_entrainment(
            request.entrainment_freq_hz, request.duration_s, request.amplitude, request.dt_ms
        )
        return self
