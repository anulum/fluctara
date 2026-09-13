# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Stateful block DSP
"""Noise generators and filters that continue exactly from one block to the next.

Block renderers (:mod:`fluctara.audio.block_render`) never hold a whole signal, so any
stage with memory must carry its state between blocks. The stages here reproduce the
compiled engine (``fluctara_engine``) and give the same samples however a signal is cut
into blocks:

* :class:`PinkNoiseStream` is the engine's ``RustNoiseGenerator`` pink noise: an
  xorshift64 generator drawing uniform samples on a 2²⁴ grid, shaped by Paul Kellet's
  three one-pole filters in 32-bit float and scaled by 0.11. It uses the compiled
  generator when the extension is installed; otherwise it runs the same generator in
  Python and the same filters in 32-bit float, which yields identical samples.
* :class:`BiquadLowpass` is the engine's ``BiquadFilter`` lowpass (Robert
  Bristow-Johnson's cookbook design, transposed direct form II, zero initial state),
  filtered with SciPy. Its output agrees with the compiled filter to within 1e-15.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
import numpy.typing as npt
from scipy.signal import lfilter

try:
    from fluctara_engine import RustNoiseGenerator

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False

#: Seed the compiled generator substitutes for zero, which xorshift cannot leave.
ZERO_SEED_SUBSTITUTE = 0xDEAD_BEEF_CAFE_BABE
_MASK64 = (1 << 64) - 1
_GRID = np.float32(16_777_216.0)
#: Kellet's one-pole feedback and input coefficients, then the direct white term.
_KELLET_POLES = ((0.99765, 0.0990460), (0.96300, 0.2965164), (0.57000, 1.0526913))
_KELLET_DIRECT = np.float32(0.1848)
_PINK_SCALE = np.float32(0.11)


class PinkNoiseStream:
    """Pink noise equal to the compiled engine's, drawn in consecutive blocks."""

    def __init__(self, seed: int) -> None:
        """Start the stream of ``seed``, an unsigned 64-bit integer."""
        if not 0 <= seed <= _MASK64:
            raise ValueError("seed must be an unsigned 64-bit integer")
        self._compiled: Any = RustNoiseGenerator(seed=seed) if _HAS_RUST else None
        self._state = seed if seed != 0 else ZERO_SEED_SUBSTITUTE
        self._poles = [np.zeros(1, dtype=np.float32) for _ in _KELLET_POLES]

    def take(self, frames: int) -> npt.NDArray[np.float32]:
        """Return the next ``frames`` samples of the stream."""
        if frames < 0:
            raise ValueError("frames must not be negative")
        if self._compiled is not None:
            return np.asarray(self._compiled.generate("pink", 1.0, frames), dtype=np.float32)
        if frames == 0:
            # SciPy's lfilter does not hand back the given state for an empty input; keep ours.
            return np.zeros(0, dtype=np.float32)
        white = self._white(frames)
        pink = np.zeros(frames, dtype=np.float32)
        for index, (feedback, gain) in enumerate(_KELLET_POLES):
            shaped, self._poles[index] = lfilter(
                np.array([gain], dtype=np.float32),
                np.array([1.0, -feedback], dtype=np.float32),
                white,
                zi=self._poles[index],
            )
            pink = pink + shaped
        pink = pink + white * _KELLET_DIRECT
        return np.asarray(pink * _PINK_SCALE, dtype=np.float32)

    def _white(self, frames: int) -> npt.NDArray[np.float32]:
        """Draw ``frames`` uniform samples in [-1, 1) from the xorshift64 generator."""
        state = self._state
        grid = [0] * frames
        for index in range(frames):
            state ^= (state << 13) & _MASK64
            state ^= state >> 7
            state ^= (state << 17) & _MASK64
            grid[index] = state >> 40
        self._state = state
        steps = np.array(grid, dtype=np.float32)
        return np.asarray(steps / _GRID * np.float32(2.0) - np.float32(1.0), dtype=np.float32)


class BiquadLowpass:
    """Second-order lowpass equal to the compiled engine's, applied to consecutive blocks."""

    def __init__(self, sample_rate: float, cutoff_hz: float, q: float) -> None:
        """Design the filter; the cutoff must lie strictly between 0 Hz and Nyquist."""
        if not (math.isfinite(sample_rate) and sample_rate > 0.0):
            raise ValueError("sample_rate must be positive")
        if not 0.0 < cutoff_hz < sample_rate / 2.0:
            raise ValueError("cutoff_hz must lie between 0 Hz and the Nyquist frequency")
        if not (math.isfinite(q) and q > 0.0):
            raise ValueError("q must be positive")
        w0 = 2.0 * math.pi * cutoff_hz / sample_rate
        cos_w0 = math.cos(w0)
        alpha = math.sin(w0) / (2.0 * q)
        a0 = 1.0 + alpha
        b1 = 1.0 - cos_w0
        b0 = b1 / 2.0
        self._numerator = np.array([b0 / a0, b1 / a0, b0 / a0], dtype=np.float64)
        self._denominator = np.array([1.0, -2.0 * cos_w0 / a0, (1.0 - alpha) / a0])
        self._state = np.zeros(2, dtype=np.float64)

    def apply(self, block: npt.NDArray[np.floating[Any]]) -> npt.NDArray[np.float64]:
        """Filter the next block of the signal and return it as float64."""
        if block.size == 0:
            # SciPy's lfilter does not hand back the given state for an empty input; keep ours.
            return np.zeros(0, dtype=np.float64)
        filtered, self._state = lfilter(
            self._numerator,
            self._denominator,
            np.asarray(block, dtype=np.float64),
            zi=self._state,
        )
        return np.asarray(filtered, dtype=np.float64)


__all__ = ["ZERO_SEED_SUBSTITUTE", "BiquadLowpass", "PinkNoiseStream"]
