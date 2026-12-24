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
into blocks. Both noise streams draw from the engine's xorshift64 generator and use the
compiled generator when the extension is installed; otherwise they run the same
generator and shaping in Python, which yields identical samples:

* :class:`PinkNoiseStream` is ``RustNoiseGenerator`` pink noise: uniform samples on a
  2²⁴ grid, shaped by Paul Kellet's three one-pole filters in 32-bit float and scaled
  by 0.11.
* :class:`BrownNoiseStream` is ``RustNoiseGenerator`` brown noise: uniform samples on a
  2⁵³ grid integrated through a 16 Hz leaky high-pass pole (step gain 0.02 at 44.1 kHz)
  and bounded to [-1, 1] after every step.
* :class:`BiquadLowpass` is the engine's ``BiquadFilter`` lowpass (Robert
  Bristow-Johnson's cookbook design, transposed direct form II, zero initial state),
  filtered with SciPy. Its output agrees with the compiled filter to within 1e-15.
* :class:`ButterworthFilter` applies a SciPy Butterworth design forward in second-order
  sections. Two passes, the default, give the squared magnitude response of the
  zero-phase ``filtfilt`` the original engines used, which cannot stream because it
  runs backwards over the whole signal.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any, Literal

import numpy as np
import numpy.typing as npt

if TYPE_CHECKING:
    from fluctara_engine import RustNoiseGenerator
else:
    try:
        from fluctara_engine import RustNoiseGenerator
    except ImportError:
        RustNoiseGenerator = None

_HAS_RUST = RustNoiseGenerator is not None

#: Seed the compiled generator substitutes for zero, which xorshift cannot leave.
ZERO_SEED_SUBSTITUTE = 0xDEAD_BEEF_CAFE_BABE
_MASK64 = (1 << 64) - 1
_GRID_24 = np.float32(16_777_216.0)
_GRID_53 = float(1 << 53)
#: Kellet's one-pole feedback and input coefficients, then the direct white term.
_KELLET_POLES = ((0.99765, 0.0990460), (0.96300, 0.2965164), (0.57000, 1.0526913))
_KELLET_DIRECT = np.float32(0.1848)
_PINK_SCALE = np.float32(0.11)
_BROWN_HPF_CUTOFF_HZ = 16.0
_BROWN_POLE_44K1 = math.exp(-math.tau * _BROWN_HPF_CUTOFF_HZ / 44_100.0)
_BROWN_STEP = 0.02
_BROWN_B = np.array([_BROWN_STEP], dtype=np.float64)
_BROWN_A = np.array([1.0, -_BROWN_POLE_44K1], dtype=np.float64)
#: Steps filtered at once between clamp checks of the leaky brown level.
_BROWN_WINDOW = 1024


class _EngineNoiseStream(ABC):
    """Seed handling and xorshift64 draws shared by the engine's noise colours."""

    _colour = ""

    def __init__(self, seed: int) -> None:
        """Start the stream of ``seed``, an unsigned 64-bit integer."""
        if not 0 <= seed <= _MASK64:
            raise ValueError("seed must be an unsigned 64-bit integer")
        self._compiled: Any = RustNoiseGenerator(seed=seed) if _HAS_RUST else None
        self._state = seed if seed != 0 else ZERO_SEED_SUBSTITUTE

    def take(self, frames: int) -> npt.NDArray[np.float32]:
        """Return the next ``frames`` samples of the stream."""
        if frames < 0:
            raise ValueError("frames must not be negative")
        if self._compiled is not None:
            return np.asarray(self._compiled.generate(self._colour, 1.0, frames), dtype=np.float32)
        if frames == 0:
            # SciPy's lfilter does not hand back the given state for an empty input; keep ours.
            return np.zeros(0, dtype=np.float32)
        return self._shape(self._draw(frames))

    def _draw(self, frames: int) -> npt.NDArray[np.uint64]:
        """Advance the xorshift64 generator ``frames`` times and return every state."""
        state = self._state
        states = [0] * frames
        for index in range(frames):
            state ^= (state << 13) & _MASK64
            state ^= state >> 7
            state ^= (state << 17) & _MASK64
            states[index] = state
        self._state = state
        return np.array(states, dtype=np.uint64)

    @abstractmethod
    def _shape(self, states: npt.NDArray[np.uint64]) -> npt.NDArray[np.float32]:
        """Turn consecutive generator states into samples of this colour."""


class PinkNoiseStream(_EngineNoiseStream):
    """Pink noise equal to the compiled engine's, drawn in consecutive blocks."""

    _colour = "pink"

    def __init__(self, seed: int) -> None:
        """Start the stream of ``seed`` with silent Kellet filters."""
        super().__init__(seed)
        self._poles = [np.zeros(1, dtype=np.float32) for _ in _KELLET_POLES]

    def _shape(self, states: npt.NDArray[np.uint64]) -> npt.NDArray[np.float32]:
        """Draw uniform samples on a 2²⁴ grid and shape them with Kellet's filters."""
        from scipy.signal import lfilter

        steps = (states >> np.uint64(40)).astype(np.float32)
        white = np.asarray(steps / _GRID_24 * np.float32(2.0) - np.float32(1.0), dtype=np.float32)
        pink = np.zeros(white.size, dtype=np.float32)
        for index, (feedback, gain) in enumerate(_KELLET_POLES):
            shaped, self._poles[index] = lfilter(
                np.array([gain], dtype=np.float32),
                np.array([1.0, -feedback], dtype=np.float32),
                white,
                zi=self._poles[index],
            )
            pink = pink + shaped
        direct = np.asarray(pink + white * _KELLET_DIRECT, dtype=np.float32)
        return np.asarray(direct * _PINK_SCALE, dtype=np.float32)


class BrownNoiseStream(_EngineNoiseStream):
    """Brown noise equal to the compiled engine's, drawn in consecutive blocks."""

    _colour = "brown"

    def __init__(self, seed: int) -> None:
        """Start the stream of ``seed`` with its level at zero."""
        super().__init__(seed)
        self._level = 0.0

    def _shape(self, states: npt.NDArray[np.uint64]) -> npt.NDArray[np.float32]:
        """Filter 0.02-scaled uniform steps through the 16 Hz leaky pole, clamped to [-1, 1].

        Between safety clamps the level follows ``y[n] = r * y[n-1] + 0.02 * w[n]``,
        computed via ``lfilter`` over a window; if any sample leaves ``[-1, 1]``,
        clamping restarts the leaky recurrence from that sample.
        """
        from scipy.signal import lfilter

        white = (states >> np.uint64(11)).astype(np.float64) / _GRID_53 * 2.0 - 1.0
        levels = np.empty(white.size, dtype=np.float64)
        level = self._level
        start = 0
        while start < white.size:
            window = white[start : start + _BROWN_WINDOW]
            running, _ = lfilter(
                _BROWN_B,
                _BROWN_A,
                window,
                zi=np.array([_BROWN_POLE_44K1 * level], dtype=np.float64),
            )
            outside = np.flatnonzero(np.abs(running) > 1.0)
            if outside.size == 0:
                levels[start : start + window.size] = running
                level = float(running[-1])
                start += window.size
                continue
            first = int(outside[0])
            levels[start : start + first] = running[:first]
            level = float(np.clip(running[first], -1.0, 1.0))
            levels[start + first] = level
            start += first + 1
        self._level = level
        return levels.astype(np.float32)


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
        from scipy.signal import lfilter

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


class ButterworthFilter:
    """Butterworth filter applied forward to consecutive blocks in one or more passes."""

    def __init__(
        self,
        order: int,
        cutoff_hz: float | tuple[float, float],
        btype: Literal["lowpass", "highpass", "bandpass"],
        sample_rate: float,
        passes: int = 2,
    ) -> None:
        """Design the filter; every cutoff must lie strictly between 0 Hz and Nyquist."""
        from scipy.signal import butter

        cutoffs = cutoff_hz if isinstance(cutoff_hz, tuple) else (cutoff_hz,)
        if order < 1 or passes < 1:
            raise ValueError("order and passes must be at least 1")
        if not all(0.0 < cutoff < sample_rate / 2.0 for cutoff in cutoffs):
            raise ValueError("cutoff_hz must lie between 0 Hz and the Nyquist frequency")
        self._sections = np.asarray(
            butter(order, cutoff_hz, btype=btype, fs=sample_rate, output="sos"), dtype=np.float64
        )
        self._states = [np.zeros((self._sections.shape[0], 2)) for _ in range(passes)]

    def apply(self, block: npt.NDArray[np.floating[Any]]) -> npt.NDArray[np.float64]:
        """Filter the next block of the signal through every pass and return it as float64."""
        from scipy.signal import sosfilt

        filtered = np.asarray(block, dtype=np.float64)
        if filtered.size == 0:
            # SciPy's sosfilt refuses an empty input; an empty block changes no state.
            return filtered
        for index, state in enumerate(self._states):
            filtered, self._states[index] = sosfilt(self._sections, filtered, zi=state)
        return np.asarray(filtered, dtype=np.float64)


__all__ = [
    "ZERO_SEED_SUBSTITUTE",
    "BiquadLowpass",
    "BrownNoiseStream",
    "ButterworthFilter",
    "PinkNoiseStream",
]
