# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wavetable oscillators
"""The compiled engine's wavetable oscillators, computed for any sample range.

``fluctara_engine.RustBinauralGenerator`` advances a 32-bit phase accumulator per ear
(``2^32 · frequency / sample rate``, truncated) and reads an 8 192-entry sine table with
linear interpolation over the low 19 bits, all in 32-bit float. Because the phase of
sample ``k`` is ``(phase₀ + k · increment) mod 2^32``, any range of samples can be computed
directly, so a render can be produced block by block and still equal the compiled
generator's one-shot output sample for sample, with or without the extension.

``fluctara_engine.RustIsochronicGenerator`` reads the same table through the engine's
``fast_sin`` at time ``k / sample rate`` and shapes each pulse with a raised cosine whose
edges are clamped to half the on-time; :func:`lut_isochronic` repeats that arithmetic.
Envelope cosines use NumPy's ``cos``, which equals the platform libm the engine calls
on the platforms FLUCTARA runs on; the parity tests against the installed engine would
show any platform where it does not.
"""

from __future__ import annotations

import math

import numpy as np
import numpy.typing as npt

SIN_LUT_SIZE = 8192
_PHASE_SCALE = 4294967296.0
_PHASE_MASK = np.uint64(0xFFFF_FFFF)
_FRACTION_BITS = np.uint64(19)
_FRACTION_MASK = np.uint64(0x7FFFF)
_FRACTION_STEPS = np.float32(524288.0)
_TABLE_STEPS_PER_RADIAN = SIN_LUT_SIZE / math.tau


def _sine_table() -> npt.NDArray[np.float32]:
    """Build the engine's table: each entry's sine and its slope per fractional step."""
    inverse_step = np.float32(1.0 / 524288.0)
    table = np.empty(2 * (SIN_LUT_SIZE + 1), dtype=np.float32)
    for index in range(SIN_LUT_SIZE + 1):
        # math.sin is the platform libm the compiled engine uses; NumPy's own sine may
        # differ in the last bit of float64 before the conversion to float32.
        start = np.float32(math.sin(index * math.tau / SIN_LUT_SIZE))
        end = np.float32(math.sin(((index + 1) % SIN_LUT_SIZE) * math.tau / SIN_LUT_SIZE))
        table[2 * index] = start
        table[2 * index + 1] = (end - start) * inverse_step
    return table


SIN_LUT = _sine_table()


def saturating_u32(value: float) -> int:
    """Return ``value`` converted like a Rust ``as u32`` cast: truncated, NaN to 0, clamped."""
    if not value > 0.0:
        return 0
    return min(int(value), 0xFFFF_FFFF) if math.isfinite(value) else 0xFFFF_FFFF


def phase_increment(frequency_hz: float, sample_rate: int) -> int:
    """Return the engine's 32-bit phase increment, saturating like a Rust ``as u32`` cast."""
    return saturating_u32(frequency_hz / sample_rate * _PHASE_SCALE)


def initial_phase(phase_offset: float) -> int:
    """Return the engine's starting 32-bit phase for an offset in radians (``rem_euclid``)."""
    remainder = math.fmod(phase_offset, math.tau)
    if remainder < 0.0:
        remainder += math.tau
    return min(int(remainder / math.tau * _PHASE_SCALE), 0xFFFF_FFFF)


def fast_sin(angle: npt.NDArray[np.float64]) -> npt.NDArray[np.float32]:
    """Return the engine's ``fast_sin`` of each angle in radians.

    The angle is wrapped into one turn with ``rem_euclid``, scaled to a fractional table
    position whose integer part is clamped to the last entry, and interpolated in 32-bit
    float. A non-finite angle yields NaN, as in the engine.
    """
    with np.errstate(invalid="ignore"):
        wrapped = np.fmod(angle, math.tau)
        wrapped = np.where(wrapped < 0.0, wrapped + math.tau, wrapped)
        position = wrapped * _TABLE_STEPS_PER_RADIAN
        entry = np.minimum(np.nan_to_num(position, nan=0.0), SIN_LUT_SIZE - 1).astype(np.intp)
    fraction = (position - entry).astype(np.float32)
    return np.asarray(
        SIN_LUT[2 * entry] + SIN_LUT[2 * entry + 1] * (fraction * _FRACTION_STEPS),
        dtype=np.float32,
    )


def lut_tone(
    start_phase: int, increment: int, amplitude: np.float32, start: int, stop: int
) -> npt.NDArray[np.float32]:
    """Return samples ``start`` to ``stop`` of one phase-accumulator tone at ``amplitude``."""
    index = np.arange(start, stop, dtype=np.uint64)
    # Products wrap modulo 2^64, a multiple of 2^32, so the masked phase stays exact.
    phase = (np.uint64(start_phase) + index * np.uint64(increment)) & _PHASE_MASK
    lookup = (phase >> _FRACTION_BITS).astype(np.intp) * 2
    fraction = (phase & _FRACTION_MASK).astype(np.float32)
    interpolated = SIN_LUT[lookup] + SIN_LUT[lookup + 1] * fraction
    return np.asarray(amplitude * interpolated, dtype=np.float32)


def _check_range(sample_rate: int, start: int, stop: int) -> None:
    """Refuse a non-positive sample rate or an unordered or negative sample range."""
    if sample_rate <= 0:
        raise ValueError("sample_rate must be positive")
    if not 0 <= start <= stop:
        raise ValueError("sample range must satisfy 0 <= start <= stop")


def lut_binaural(
    *,
    carrier_hz: float,
    beat_hz: float,
    amplitude: float,
    phase_offset: float,
    sample_rate: int,
    start: int,
    stop: int,
) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]:
    """Return samples ``start`` to ``stop`` of the engine's binaural pair (left, right)."""
    _check_range(sample_rate, start, stop)
    with np.errstate(over="ignore"):
        level = np.float32(amplitude)
    origin = initial_phase(phase_offset)
    left = lut_tone(origin, phase_increment(carrier_hz, sample_rate), level, start, stop)
    right = lut_tone(origin, phase_increment(carrier_hz + beat_hz, sample_rate), level, start, stop)
    return left, right


def lut_isochronic(
    *,
    carrier_hz: float,
    pulse_hz: float,
    amplitude: float,
    duty_cycle: float,
    edge_samples: int,
    sample_rate: int,
    start: int,
    stop: int,
) -> npt.NDArray[np.float32]:
    """Return samples ``start`` to ``stop`` of the engine's isochronic generator.

    Sample ``k`` is ``amplitude · envelope · fast_sin(2π · carrier · t)`` with
    ``t = k / sample_rate``. The pulse is on for ``duty_cycle`` of each period; its
    raised-cosine edges last ``edge_samples`` samples, at most half the on-time.
    """
    _check_range(sample_rate, start, stop)
    with np.errstate(over="ignore"):
        level = float(np.float32(amplitude))
    step = 1.0 / sample_rate
    with np.errstate(divide="ignore", invalid="ignore"):
        period = float(np.float64(1.0) / np.float64(pulse_hz))
        on_time = period * float(np.clip(np.float64(duty_cycle), 0.0, 1.0))
        half_edge = float(np.fmin(float(edge_samples) * step, on_time * 0.5))
        t = np.arange(start, stop, dtype=np.float64) * step
        position = np.fmod(t, period)
        envelope = np.ones(stop - start, dtype=np.float64)
        off = position >= on_time
        rise = ~off & (position < half_edge)
        fall = ~off & ~rise & (position > on_time - half_edge)
        envelope[off] = 0.0
        envelope[rise] = 0.5 * (1.0 - np.cos(np.pi * position[rise] / half_edge))
        envelope[fall] = 0.5 * (1.0 - np.cos(np.pi * (on_time - position[fall]) / half_edge))
        carrier = fast_sin(math.tau * carrier_hz * t).astype(np.float64)
        return np.asarray(level * envelope * carrier, dtype=np.float64).astype(np.float32)


__all__ = [
    "SIN_LUT",
    "SIN_LUT_SIZE",
    "fast_sin",
    "initial_phase",
    "lut_binaural",
    "lut_isochronic",
    "lut_tone",
    "phase_increment",
    "saturating_u32",
]
