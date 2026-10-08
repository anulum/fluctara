# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Procedural Studio stream parity boundary
"""Run the existing player's arithmetic through native kernels or an explicit reference.

The Python lane is a declared numerical reference, never a silent substitute for
required compiled execution. Consecutive calls retain per-frame phase/random
state. Scene scheduling and amplitude automation remain outside these kernels.
"""

from __future__ import annotations

import importlib
import math
from collections.abc import Callable
from typing import Annotated, Literal, Protocol, Self, cast

import numpy as np
import numpy.typing as npt
from pydantic import BaseModel, ConfigDict, Field, model_validator

MAX_STREAM_FRAMES = 65536
StreamBackend = Literal["native", "python"]
NoiseColour = Literal["white", "pink", "brown", "blue", "violet"]
Phase = tuple[float, float, float]


class StudioNativeUnavailable(RuntimeError):
    """The installed extension does not expose the required qualified Studio kernels."""


class TonalConfiguration(BaseModel):
    """Frozen Hz rates, clock, amplitude and envelope with wrapped initial radians."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    sample_rate: Annotated[int, Field(ge=8000, le=192000)]
    left_hz: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    right_hz: Annotated[float, Field(gt=0, allow_inf_nan=False)]
    pulse_hz: Annotated[float, Field(ge=0, allow_inf_nan=False)]
    amplitude: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
    isochronic: bool
    duty_cycle: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
    edge_samples: Annotated[int, Field(ge=0, le=0xFFFFFFFF)] = 220
    initial_phase: Phase = (0.0, 0.0, 0.0)

    @model_validator(mode="after")
    def supported_domain(self) -> Self:
        """Match native Nyquist, finite wrapped phase and isochronic duty refusals."""
        if (
            max(self.left_hz, self.right_hz, self.pulse_hz) > self.sample_rate / 2
            or any(
                not math.isfinite(value) or not 0 <= value < math.tau
                for value in self.initial_phase
            )
            or (self.isochronic and self.duty_cycle in (0.0, 1.0))
        ):
            raise ValueError("Invalid Studio tonal configuration")
        return self


class NoiseConfiguration(BaseModel):
    """Frozen existing worklet colour, uint32 seed and full-scale amplitude."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    seed: Annotated[int, Field(ge=0, le=0xFFFFFFFF)] = 42
    color: NoiseColour
    amplitude: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]


class _NativeTonal(Protocol):
    """Typed compiled interface qualified through actual PyO3 calls."""

    def generate(self, frames: int) -> tuple[list[float], list[float]]:
        """Return consecutive left and right samples without an unbounded allocation."""
        ...

    def phase(self) -> Phase:
        """Return wrapped left, right and pulse phases in radians."""
        ...

    def reset(self) -> None:
        """Restore construction phase."""
        ...


class _NativeNoise(Protocol):
    """Typed compiled source preserving its actual random and filter state."""

    def generate(self, frames: int) -> list[float]:
        """Return one bounded consecutive mono block."""
        ...

    def reset(self) -> None:
        """Restore construction random/filter state."""
        ...


def _native_class(name: str) -> object:
    """Resolve the actual extension without treating an old or missing kernel as success."""
    try:
        module = importlib.import_module("fluctara_engine")
    except ImportError as exc:
        raise StudioNativeUnavailable("Compiled Studio streams are unavailable") from exc
    constructor = getattr(module, name, None)
    if constructor is None:
        raise StudioNativeUnavailable("Installed audio engine lacks the Studio stream interface")
    return constructor


def _frames(value: int) -> None:
    """Refuse ambiguous or oversized block lengths before either backend advances state."""
    if type(value) is not int or not 0 <= value <= MAX_STREAM_FRAMES:
        raise ValueError("Studio stream block must contain zero to 65536 integer frames")


class TonalStream:
    """Bounded stereo procedural source using a declared native or reference backend."""

    def __init__(self, config: TonalConfiguration, *, backend: StreamBackend = "native") -> None:
        """Freeze validated input; required native execution refuses unavailable bindings."""
        if backend not in ("native", "python"):
            raise ValueError("Unsupported Studio stream backend")
        self._config = config
        self._phase = list(config.initial_phase)
        self._native: _NativeTonal | None = None
        if backend == "native":
            constructor = cast(
                Callable[[int, Phase, float, tuple[bool, float, int], Phase], _NativeTonal],
                _native_class("RustStudioTonalStream"),
            )
            self._native = constructor(
                config.sample_rate,
                (config.left_hz, config.right_hz, config.pulse_hz),
                config.amplitude,
                (config.isochronic, config.duty_cycle, config.edge_samples),
                config.initial_phase,
            )

    def reset(self) -> None:
        """Restore the declared initial phase on the selected backend."""
        self._phase = list(self._config.initial_phase)
        if self._native is not None:
            self._native.reset()

    def phase(self) -> Phase:
        """Inspect wrapped left, right and pulse phase after previously emitted frames."""
        if self._native is not None:
            return self._native.phase()
        return self._phase[0], self._phase[1], self._phase[2]

    def generate(self, frames: int) -> npt.NDArray[np.float32]:
        """Emit consecutive ``(2, frames)`` float32 PCM, preserving state on refusal."""
        _frames(frames)
        if self._native is not None:
            return np.asarray(self._native.generate(frames), dtype=np.float32)
        config = self._config
        output = np.empty((2, frames), dtype=np.float32)
        for index in range(frames):
            envelope = 1.0
            if config.isochronic:
                cycle = ((self._phase[2] / math.tau) % 1 + 1) % 1
                edge = min(
                    config.edge_samples / config.sample_rate * config.pulse_hz,
                    config.duty_cycle * 0.5,
                )
                if cycle >= config.duty_cycle:
                    envelope = 0.0
                elif edge > 0 and cycle < edge:
                    envelope = 0.5 * (1 - math.cos(math.pi * cycle / edge))
                elif edge > 0 and cycle > config.duty_cycle - edge:
                    envelope = 0.5 * (1 - math.cos(math.pi * (config.duty_cycle - cycle) / edge))
            output[0, index] = math.sin(self._phase[0]) * config.amplitude * envelope
            output[1, index] = math.sin(self._phase[1]) * config.amplitude * envelope
            self._phase[0] = (
                self._phase[0] + math.tau * config.left_hz / config.sample_rate
            ) % math.tau
            self._phase[1] = (
                self._phase[1] + math.tau * config.right_hz / config.sample_rate
            ) % math.tau
            self._phase[2] = (
                self._phase[2] + math.tau * config.pulse_hz / config.sample_rate
            ) % math.tau
        return output


class NoiseStream:
    """Bounded xorshift32 noise matching the original worklet's float64 filters."""

    def __init__(self, config: NoiseConfiguration, *, backend: StreamBackend = "native") -> None:
        """Freeze colour/seed/amplitude, requiring actual native bindings when selected."""
        if backend not in ("native", "python"):
            raise ValueError("Unsupported Studio stream backend")
        self._config = config
        self._native: _NativeNoise | None = None
        if backend == "native":
            constructor = cast(
                Callable[[int, str, float], _NativeNoise], _native_class("RustStudioNoiseStream")
            )
            self._native = constructor(config.seed, config.color, config.amplitude)
        self.reset()

    def reset(self) -> None:
        """Restore seed and every filter state so a new pass replays construction exactly."""
        self._state = self._config.seed or 0x6D2B79F5
        self._pink = [0.0, 0.0, 0.0]
        self._brown = 0.0
        self._previous_white = 0.0
        self._previous_blue = 0.0
        if self._native is not None:
            self._native.reset()

    def generate(self, frames: int) -> npt.NDArray[np.float32]:
        """Emit ``(frames,)`` mono PCM; callers duplicate it into the same stereo route."""
        _frames(frames)
        if self._native is not None:
            return np.asarray(self._native.generate(frames), dtype=np.float32)
        config = self._config
        output = np.empty(frames, dtype=np.float32)
        for index in range(frames):
            state = self._state
            state = (state ^ (state << 13)) & 0xFFFFFFFF
            state = (state ^ (state >> 17)) & 0xFFFFFFFF
            state = (state ^ (state << 5)) & 0xFFFFFFFF
            self._state = state
            white = state / 2147483648 - 1
            if config.color == "white":
                shaped = white
            elif config.color == "pink":
                self._pink[0] = 0.99765 * self._pink[0] + white * 0.099046
                self._pink[1] = 0.963 * self._pink[1] + white * 0.2965164
                self._pink[2] = 0.57 * self._pink[2] + white * 1.0526913
                shaped = (self._pink[0] + self._pink[1] + self._pink[2] + white * 0.1848) * 0.11
            elif config.color == "brown":
                self._brown = min(1, max(-1, self._brown + white * 0.02))
                shaped = self._brown
            elif config.color == "blue":
                shaped = (white - self._previous_white) * 0.5
                self._previous_white = white
            else:
                blue = white - self._previous_white
                shaped = (blue - self._previous_blue) * 0.25
                self._previous_white = white
                self._previous_blue = blue
            output[index] = shaped * config.amplitude
        return output
