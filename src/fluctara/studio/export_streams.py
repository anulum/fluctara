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
STUDIO_PARAMETER_RAMP_SECONDS = 0.012
DEFAULT_STUDIO_NOISE_RAMP_FRAMES = 576
DEFAULT_STUDIO_NOISE_SAMPLE_RATE = 44100
_KELLET_REF_SR = 44100.0
_KELLET_POLES_44K1 = (0.99765, 0.963, 0.57)
_KELLET_GAINS_44K1 = (0.099046, 0.2965164, 1.0526913)
_BROWN_HPF_CUTOFF_HZ = 16.0
_BROWN_STEP_44K1 = 0.02
StreamBackend = Literal["native", "python"]
NoiseColour = Literal["white", "pink", "brown", "blue", "violet"]
Phase = tuple[float, float, float]


def _kellet_coefficients_f64(
    sample_rate: int,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Map Paul Kellet 44.1 kHz pink poles and variance-preserving gains to ``sample_rate``."""
    if sample_rate == DEFAULT_STUDIO_NOISE_SAMPLE_RATE:
        return _KELLET_POLES_44K1, _KELLET_GAINS_44K1
    ratio = _KELLET_REF_SR / float(sample_rate)
    poles: list[float] = []
    gains: list[float] = []
    for p_ref, g_ref in zip(_KELLET_POLES_44K1, _KELLET_GAINS_44K1, strict=True):
        p_fs = p_ref**ratio
        g_fs = g_ref * math.sqrt((1.0 - p_fs * p_fs) / (1.0 - p_ref * p_ref))
        poles.append(p_fs)
        gains.append(g_fs)
    return (poles[0], poles[1], poles[2]), (gains[0], gains[1], gains[2])


def _brown_coefficients_f64(sample_rate: int) -> tuple[float, float]:
    """Return ``(leak_pole, step_gain)`` for the 16 Hz leaky brown integrator."""
    r_ref = math.exp(-math.tau * _BROWN_HPF_CUTOFF_HZ / _KELLET_REF_SR)
    if sample_rate == DEFAULT_STUDIO_NOISE_SAMPLE_RATE:
        return r_ref, _BROWN_STEP_44K1
    r = math.exp(-math.tau * _BROWN_HPF_CUTOFF_HZ / float(sample_rate))
    g = _BROWN_STEP_44K1 * math.sqrt((1.0 - r * r) / (1.0 - r_ref * r_ref))
    return r, g


def studio_parameter_ramp_frames(sample_rate: int) -> int:
    """Return the default 12 ms per-sample linear ramp length in frames."""
    return max(1, round(STUDIO_PARAMETER_RAMP_SECONDS * sample_rate))


class _LinearRamp:
    """Deterministic per-sample linear smoother matching Rust ``LinearParameterRamp``."""

    def __init__(self, initial: float) -> None:
        self.current = initial
        self.target = initial
        self.step = 0.0
        self.remaining = 0

    def snap(self, value: float) -> None:
        """Settle immediately to ``value`` with no active glide."""
        self.current = value
        self.target = value
        self.step = 0.0
        self.remaining = 0

    def set_target(self, target: float, ramp_frames: int) -> None:
        """Glide linearly to ``target`` across ``ramp_frames`` samples."""
        if target == self.target:
            return
        frames = max(1, ramp_frames)
        self.target = target
        self.remaining = frames
        self.step = (target - self.current) / frames

    def next_sample(self) -> float:
        """Advance by one sample and return the smoothed value."""
        if self.remaining > 0:
            self.remaining -= 1
            if self.remaining == 0:
                self.current = self.target
            else:
                self.current += self.step
        return self.current


def _real(value: float, message: str) -> float:
    """Validate a finite Python real number while refusing booleans."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(message)
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ValueError(message)
    return numeric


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
    """Frozen worklet colour, uint32 seed, full-scale amplitude and optional filter clock."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)
    seed: Annotated[int, Field(ge=0, le=0xFFFFFFFF)] = 42
    color: NoiseColour
    amplitude: Annotated[float, Field(ge=0, le=1, allow_inf_nan=False)]
    sample_rate: Annotated[int, Field(ge=8000, le=192000)] = DEFAULT_STUDIO_NOISE_SAMPLE_RATE


class _NativeTonal(Protocol):
    """Typed compiled interface qualified through actual PyO3 calls."""

    def generate(self, frames: int) -> tuple[list[float], list[float]]:
        """Return consecutive left and right samples without an unbounded allocation."""
        ...

    def phase(self) -> Phase:
        """Return wrapped left, right and pulse phases in radians."""
        ...

    def ramp_frames(self) -> int:
        """Return the per-sample linear parameter ramp length in frames."""
        ...

    def set_frequencies_and_amplitude(
        self, left_hz: float, right_hz: float, pulse_hz: float, amplitude: float
    ) -> None:
        """Smoothly retune left/right/pulse frequencies and amplitude."""
        ...

    def reset(self) -> None:
        """Restore construction phase."""
        ...


class _NativeNoise(Protocol):
    """Typed compiled source preserving its actual random and filter state."""

    def generate(self, frames: int) -> list[float]:
        """Return one bounded consecutive mono block."""
        ...

    def ramp_frames(self) -> int:
        """Return the per-sample amplitude ramp length in frames."""
        ...

    def set_amplitude(self, amplitude: float) -> None:
        """Smoothly glide output amplitude without resetting random or filter state."""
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
        self._ramp_frames = studio_parameter_ramp_frames(config.sample_rate)
        self._left_hz = _LinearRamp(float(config.left_hz))
        self._right_hz = _LinearRamp(float(config.right_hz))
        self._pulse_hz = _LinearRamp(float(config.pulse_hz))
        self._amplitude = _LinearRamp(float(config.amplitude))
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
        """Restore the declared initial phase and settle active parameter ramps."""
        self._phase = list(self._config.initial_phase)
        self._left_hz.snap(self._left_hz.target)
        self._right_hz.snap(self._right_hz.target)
        self._pulse_hz.snap(self._pulse_hz.target)
        self._amplitude.snap(self._amplitude.target)
        if self._native is not None:
            self._native.reset()

    def ramp_frames(self) -> int:
        """Return the configured per-sample linear parameter ramp length in frames."""
        if self._native is not None:
            return self._native.ramp_frames()
        return self._ramp_frames

    def set_frequencies_and_amplitude(
        self, left_hz: float, right_hz: float, pulse_hz: float, amplitude: float
    ) -> None:
        """Smoothly retune rates and amplitude over the 12 ms per-sample ramp."""
        if self._native is not None:
            self._native.set_frequencies_and_amplitude(left_hz, right_hz, pulse_hz, amplitude)
            return
        left = _real(left_hz, "Invalid Studio tonal configuration")
        right = _real(right_hz, "Invalid Studio tonal configuration")
        pulse = _real(pulse_hz, "Invalid Studio tonal configuration")
        amp = _real(amplitude, "Studio amplitude must be finite and within zero to one")
        nyquist = self._config.sample_rate / 2
        if (
            left <= 0
            or right <= 0
            or left > nyquist
            or right > nyquist
            or not 0 <= pulse <= nyquist
        ):
            raise ValueError("Invalid Studio tonal configuration")
        if not 0 <= amp <= 1:
            raise ValueError("Studio amplitude must be finite and within zero to one")
        self._left_hz.set_target(left, self._ramp_frames)
        self._right_hz.set_target(right, self._ramp_frames)
        self._pulse_hz.set_target(pulse, self._ramp_frames)
        self._amplitude.set_target(amp, self._ramp_frames)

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
            left_hz = self._left_hz.next_sample()
            right_hz = self._right_hz.next_sample()
            pulse_hz = self._pulse_hz.next_sample()
            amplitude = self._amplitude.next_sample()
            envelope = 1.0
            if config.isochronic:
                cycle = ((self._phase[2] / math.tau) % 1 + 1) % 1
                edge = min(
                    config.edge_samples / config.sample_rate * pulse_hz,
                    config.duty_cycle * 0.5,
                )
                if cycle >= config.duty_cycle:
                    envelope = 0.0
                elif edge > 0 and cycle < edge:
                    envelope = 0.5 * (1 - math.cos(math.pi * cycle / edge))
                elif edge > 0 and cycle > config.duty_cycle - edge:
                    envelope = 0.5 * (1 - math.cos(math.pi * (config.duty_cycle - cycle) / edge))
            output[0, index] = math.sin(self._phase[0]) * amplitude * envelope
            output[1, index] = math.sin(self._phase[1]) * amplitude * envelope
            self._phase[0] = (self._phase[0] + math.tau * left_hz / config.sample_rate) % math.tau
            self._phase[1] = (self._phase[1] + math.tau * right_hz / config.sample_rate) % math.tau
            self._phase[2] = (self._phase[2] + math.tau * pulse_hz / config.sample_rate) % math.tau
        return output


class NoiseStream:
    """Bounded xorshift32 noise matching the worklet's rate-scaled float64 filters."""

    def __init__(self, config: NoiseConfiguration, *, backend: StreamBackend = "native") -> None:
        """Freeze colour/seed/amplitude/rate, requiring actual native bindings when selected."""
        if backend not in ("native", "python"):
            raise ValueError("Unsupported Studio stream backend")
        self._config = config
        self._ramp_frames = DEFAULT_STUDIO_NOISE_RAMP_FRAMES
        self._amplitude = _LinearRamp(float(config.amplitude))
        self._pink_poles, self._pink_gains = _kellet_coefficients_f64(config.sample_rate)
        self._brown_pole, self._brown_gain = _brown_coefficients_f64(config.sample_rate)
        self._native: _NativeNoise | None = None
        if backend == "native":
            constructor = cast(
                Callable[[int, str, float, int], _NativeNoise],
                _native_class("RustStudioNoiseStream"),
            )
            self._native = constructor(
                config.seed, config.color, config.amplitude, config.sample_rate
            )
        self.reset()

    def reset(self) -> None:
        """Restore seed, filters and settle any active amplitude ramp for exact replay."""
        self._state = self._config.seed or 0x6D2B79F5
        self._amplitude.snap(self._amplitude.target)
        self._pink = [0.0, 0.0, 0.0]
        self._brown = 0.0
        self._previous_white = 0.0
        self._previous_blue = 0.0
        if self._native is not None:
            self._native.reset()

    def ramp_frames(self) -> int:
        """Return the configured per-sample amplitude ramp length in frames."""
        if self._native is not None:
            return self._native.ramp_frames()
        return self._ramp_frames

    def set_amplitude(self, amplitude: float) -> None:
        """Smoothly glide output amplitude over the configured ramp without resetting filters."""
        if self._native is not None:
            self._native.set_amplitude(amplitude)
            return
        amp = _real(amplitude, "Studio amplitude must be finite and within zero to one")
        if not 0 <= amp <= 1:
            raise ValueError("Studio amplitude must be finite and within zero to one")
        self._amplitude.set_target(amp, self._ramp_frames)

    def generate(self, frames: int) -> npt.NDArray[np.float32]:
        """Emit ``(frames,)`` mono PCM; callers duplicate it into the same stereo route."""
        _frames(frames)
        if self._native is not None:
            return np.asarray(self._native.generate(frames), dtype=np.float32)
        config = self._config
        output = np.empty(frames, dtype=np.float32)
        for index in range(frames):
            amplitude = self._amplitude.next_sample()
            state = self._state
            state = (state ^ (state << 13)) & 0xFFFFFFFF
            state = (state ^ (state >> 17)) & 0xFFFFFFFF
            state = (state ^ (state << 5)) & 0xFFFFFFFF
            self._state = state
            white = state / 2147483648 - 1
            if config.color == "white":
                shaped = white
            elif config.color == "pink":
                p0, p1, p2 = self._pink_poles
                g0, g1, g2 = self._pink_gains
                self._pink[0] = p0 * self._pink[0] + white * g0
                self._pink[1] = p1 * self._pink[1] + white * g1
                self._pink[2] = p2 * self._pink[2] + white * g2
                shaped = (self._pink[0] + self._pink[1] + self._pink[2] + white * 0.1848) * 0.11
            elif config.color == "brown":
                self._brown = min(
                    1.0, max(-1.0, self._brown * self._brown_pole + white * self._brown_gain)
                )
                shaped = self._brown
            elif config.color == "blue":
                shaped = (white - self._previous_white) * 0.5
                self._previous_white = white
            else:
                blue = white - self._previous_white
                shaped = (blue - self._previous_blue) * 0.25
                self._previous_white = white
                self._previous_blue = blue
            output[index] = shaped * amplitude
        return output
