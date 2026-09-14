# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wavetable binaural oscillator
"""The compiled engine's wavetable binaural oscillator, computed for any sample range.

``fluctara_engine.RustBinauralGenerator`` advances a 32-bit phase accumulator per ear
(``2^32 · frequency / sample rate``, truncated) and reads an 8 192-entry sine table with
linear interpolation over the low 19 bits, all in 32-bit float. Because the phase of
sample ``k`` is ``(phase₀ + k · increment) mod 2^32``, any range of samples can be computed
directly, so a render can be produced block by block and still equal the compiled
generator's one-shot output sample for sample, with or without the extension.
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


def phase_increment(frequency_hz: float, sample_rate: int) -> int:
    """Return the engine's 32-bit phase increment, saturating like a Rust ``as u32`` cast."""
    raw = frequency_hz / sample_rate * _PHASE_SCALE
    if not raw > 0.0:
        return 0
    return min(int(raw), 0xFFFF_FFFF)


def initial_phase(phase_offset: float) -> int:
    """Return the engine's starting 32-bit phase for an offset in radians (``rem_euclid``)."""
    remainder = math.fmod(phase_offset, math.tau)
    if remainder < 0.0:
        remainder += math.tau
    return min(int(remainder / math.tau * _PHASE_SCALE), 0xFFFF_FFFF)


def _tone(
    start_phase: int, increment: int, amplitude: np.float32, start: int, stop: int
) -> npt.NDArray[np.float32]:
    """Return samples ``start`` to ``stop`` of one ear."""
    index = np.arange(start, stop, dtype=np.uint64)
    phase = (np.uint64(start_phase) + index * np.uint64(increment)) & _PHASE_MASK
    lookup = (phase >> _FRACTION_BITS).astype(np.intp) * 2
    fraction = (phase & _FRACTION_MASK).astype(np.float32)
    interpolated = SIN_LUT[lookup] + SIN_LUT[lookup + 1] * fraction
    return np.asarray(amplitude * interpolated, dtype=np.float32)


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
    if sample_rate <= 0:
        raise ValueError("sample_rate must be positive")
    if not 0 <= start <= stop:
        raise ValueError("sample range must satisfy 0 <= start <= stop")
    level = np.float32(amplitude)
    origin = initial_phase(phase_offset)
    left = _tone(origin, phase_increment(carrier_hz, sample_rate), level, start, stop)
    right = _tone(origin, phase_increment(carrier_hz + beat_hz, sample_rate), level, start, stop)
    return left, right


__all__ = ["SIN_LUT", "SIN_LUT_SIZE", "initial_phase", "lut_binaural", "phase_increment"]
