# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Bounded cymatics request contracts
"""Shared finite generation inputs for Python, HTTP and WebSocket callers."""

from __future__ import annotations

from typing import Annotated, Self

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, model_validator

MODEL_VERSION = "fluctara.cymatics.v2"
"""Deterministic signed-grid and exact sample-time model identifier."""

Frequency = Annotated[float, Field(strict=True, ge=0, le=20000, allow_inf_nan=False)]
Phase = Annotated[float, Field(strict=True, ge=-1e6, le=1e6, allow_inf_nan=False)]
Amplitude = Annotated[float, Field(strict=True, ge=-1, le=1, allow_inf_nan=False)]
Sample = Annotated[float, Field(strict=True, ge=-32, le=32, allow_inf_nan=False)]


class ResolutionRequest(BaseModel):
    """A bounded grid shared with direct generation and connection configuration."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    resolution: int = Field(default=128, ge=8, le=256, strict=True)


class ChladniRequest(ResolutionRequest):
    """Signed modal grid; frequency is a retained annotation rather than dispersion."""

    m: int = Field(default=3, ge=1, le=20, strict=True)
    n: int = Field(default=5, ge=1, le=20, strict=True)
    frequency: Frequency = 440.0


class FaradayRequest(ResolutionRequest):
    """Polar artistic J0 field with unitless damping and a real amplitude multiplier."""

    frequency: Frequency = 80.0
    amplitude: float = Field(default=0.8, ge=0, le=1, strict=True)
    viscosity: float = Field(default=0.1, ge=0, le=100, strict=True)


class LissajousRequest(BaseModel):
    """Inclusive parameter turn with phase on x and bounded point count."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    freq_x: float = Field(default=3.0, gt=0, le=20000, strict=True)
    freq_y: float = Field(default=4.0, gt=0, le=20000, strict=True)
    phase: Phase = Field(default=0.0, validation_alias=AliasChoices("phase", "phase_offset"))
    n_points: int = Field(default=1000, ge=2, le=4096, strict=True)


def validate_tones(frequencies: list[float], sample_rate: int) -> None:
    """Refuse tones at or above Nyquist instead of returning an aliased example.

    Parameters
    ----------
    frequencies : list of float
        Already bounded finite tone frequencies in hertz.
    sample_rate : int
        Validated positive integer samples per second.

    Raises
    ------
    ValueError
        If any tone reaches or exceeds half the sample rate.
    """
    if any(frequency >= sample_rate / 2 for frequency in frequencies):
        raise ValueError("Frequencies must be below the Nyquist frequency")


class OscilloscopeRequest(BaseModel):
    """Explicit tones sampled at exact i/sample_rate times within a bounded duration."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    frequencies: list[Frequency] = Field(min_length=1, max_length=32)
    amplitudes: list[Amplitude] | None = Field(default=None, min_length=1, max_length=32)
    duration_ms: float = Field(default=50.0, gt=0, le=1000, strict=True)
    sample_rate: int = Field(default=44100, ge=2, le=192000, strict=True)

    @model_validator(mode="after")
    def validate_sampling(self) -> Self:
        """Require matching tone weights and at least two exactly timed samples."""
        validate_tones(self.frequencies, self.sample_rate)
        if self.amplitudes is not None and len(self.amplitudes) != len(self.frequencies):
            raise ValueError("Amplitude count must equal frequency count")
        if int(self.sample_rate * self.duration_ms / 1000) < 2:
            raise ValueError("Duration must contain at least two samples")
        return self


class SpectrumRequest(BaseModel):
    """Exactly one supplied signal or declared one-second generated-tone example."""

    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    signal: list[Sample] | None = Field(default=None, min_length=2, max_length=192000)
    frequencies: list[Frequency] | None = Field(default=None, min_length=1, max_length=32)
    sample_rate: int = Field(default=44100, ge=2, le=192000, strict=True)

    @model_validator(mode="after")
    def validate_source(self) -> Self:
        """Reject missing/ambiguous sources and aliasing before generating or FFT allocation."""
        if (self.signal is None) == (self.frequencies is None):
            raise ValueError("Supply exactly one signal or frequency list")
        if self.frequencies is not None:
            validate_tones(self.frequencies, self.sample_rate)
        return self
