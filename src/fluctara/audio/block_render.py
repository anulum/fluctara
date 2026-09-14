# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Block rendering primitives
"""Sample-range primitives for renderers that never hold a whole signal.

Renderers built on these helpers produce consecutive blocks of at most
:data:`fluctara.audio.pcm_stream.BLOCK_FRAMES` samples for
:class:`fluctara.audio.pcm_stream.PcmWavStream`. Time is always computed in float64 from
the integer sample index, so phase stays exact however long the render is.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from fluctara.audio.pcm_stream import BLOCK_FRAMES, BlockFactory

Signal = npt.NDArray[np.float64]
BlockRenderer = Callable[[int, int], Signal]
"""Stateless renderer of samples ``start`` to ``stop`` as a ``(channels, frames)`` array."""

#: Short-time frame of the spectral shaping filter: 8 192 samples, 50 % overlap.
SHAPING_FRAME = 8192


def frame_count(duration_seconds: float, sample_rate: int) -> int:
    """Return the number of frames rendered for ``duration_seconds`` (at least one)."""
    if not (math.isfinite(duration_seconds) and duration_seconds > 0.0):
        raise ValueError("duration must be a positive finite number")
    if sample_rate <= 0:
        raise ValueError("sample_rate must be positive")
    return max(1, int(sample_rate * duration_seconds))


def sample_times(start: int, stop: int, sample_rate: int) -> Signal:
    """Return the float64 times in seconds of samples ``start`` to ``stop``."""
    return np.arange(start, stop, dtype=np.float64) / sample_rate


SampleIndex = npt.NDArray[np.int64]


def sample_indices(start: int, stop: int) -> SampleIndex:
    """Return the int64 indices of samples ``start`` to ``stop``."""
    return np.arange(start, stop, dtype=np.int64)


def linear_running_sum(index: SampleIndex, first: float, last: float, count: int) -> Signal:
    """Return the running sum through each index of ``count`` values from ``first`` to ``last``.

    The values are those of ``numpy.linspace(first, last, count)``; the running sum
    through index ``k`` is ``(k + 1) first + (last − first) k (k + 1) / (2 (count − 1))``,
    computed in int64 before conversion so it stays exact for billions of samples.
    """
    taken = (index + 1).astype(np.float64)
    if count == 1:
        return taken * first
    pairs = (index * (index + 1)).astype(np.float64)
    return taken * first + (last - first) * pairs / (2.0 * (count - 1))


def block_ranges(frames: int, size: int = BLOCK_FRAMES) -> Iterator[tuple[int, int]]:
    """Yield consecutive ``(start, stop)`` sample ranges of at most ``size`` frames."""
    for start in range(0, frames, size):
        yield start, min(start + size, frames)


def fade_gain(start: int, stop: int, frames: int, ramp: int) -> Signal:
    """Return a linear fade-in and fade-out of ``ramp`` samples for samples ``start`` to ``stop``.

    The ramp is clamped to half the render, so a short render still starts and ends in
    silence; a single-sample render is not faded.
    """
    gain = np.ones(stop - start, dtype=np.float64)
    ramp = min(frames // 2, ramp)
    if ramp <= 0:
        return gain
    denominator = float(ramp - 1) if ramp > 1 else 1.0
    index = np.arange(start, stop, dtype=np.float64)
    head = index < ramp
    gain[head] = index[head] / denominator
    tail = index >= frames - ramp
    gain[tail] = (frames - 1 - index[tail]) / denominator
    return gain


def faded_closed_form(render: BlockRenderer, frames: int, ramp: int) -> BlockFactory:
    """Build a block factory from a stateless renderer of sample ranges, with linear fades."""

    def blocks() -> Iterator[Signal]:
        """Yield faded blocks rendered independently from their sample ranges."""
        for start, stop in block_ranges(frames):
            yield render(start, stop) * fade_gain(start, stop, frames, ramp)

    return blocks


def faded(raw: Iterator[Signal], frames: int, ramp: int) -> Iterator[Signal]:
    """Fade consecutive raw mono blocks and shape them as ``(1, frames)`` arrays."""
    start = 0
    for block in raw:
        stop = start + block.size
        yield (block * fade_gain(start, stop, frames, ramp))[np.newaxis, :]
        start = stop


def shaped_noise(
    frames: int,
    rng: np.random.Generator,
    gains: Signal,
) -> Iterator[Signal]:
    """Yield Gaussian noise filtered by per-bin spectral ``gains``, one hop at a time.

    ``gains`` has one value per bin of a :data:`SHAPING_FRAME`-sample real FFT. The
    noise is filtered by short-time spectral weighting: square-root periodic Hann frames
    at 50 % overlap are transformed, weighted, transformed back and windowed again.
    Squared square-root Hann windows at this overlap sum to one, so a unit gain
    reconstructs the noise exactly, a zero gain removes its bin and memory stays at one
    frame.
    """
    size = SHAPING_FRAME
    hop = size // 2
    if gains.shape != (hop + 1,):
        raise ValueError(f"gains must have {hop + 1} bins")
    window = np.sqrt(0.5 - 0.5 * np.cos(2 * np.pi * np.arange(size) / size))
    previous = np.zeros(hop, dtype=np.float64)
    overlap = np.zeros(hop, dtype=np.float64)
    drawn = 0
    emitted = -hop
    while emitted < frames:
        fresh = np.zeros(hop, dtype=np.float64)
        take = min(hop, frames - drawn)
        if take > 0:
            fresh[:take] = rng.normal(0.0, 1.0, take)
            drawn += take
        spectrum = np.fft.rfft(window * np.concatenate((previous, fresh))) * gains
        synthesis = window * np.fft.irfft(spectrum, size)
        completed = overlap + synthesis[:hop]
        overlap = synthesis[hop:]
        previous = fresh
        if emitted >= 0:
            yield completed[: min(hop, frames - emitted)]
        emitted += hop


@dataclass(frozen=True)
class ScheduledWaveforms:
    """Short waveforms and the sample positions at which each one is added to a signal.

    ``waveforms`` has one row per kind; each row is one waveform, or one per channel,
    along its last axis. ``starts`` must be sorted and ``kinds`` names the row placed at
    each start. A waveform that runs past the end of a block continues in the next.
    """

    waveforms: npt.NDArray[np.float64]
    starts: npt.NDArray[np.int64]
    kinds: npt.NDArray[np.int64]

    def add_to(self, out: Signal, start: int, stop: int) -> None:
        """Add every waveform that overlaps samples ``start`` to ``stop`` into ``out``."""
        length = self.waveforms.shape[-1]
        first = int(np.searchsorted(self.starts, start - length, side="right"))
        last = int(np.searchsorted(self.starts, stop, side="left"))
        for index in range(first, last):
            origin = int(self.starts[index])
            low, high = max(origin, start), min(origin + length, stop)
            out[..., low - start : high - start] += self.waveforms[self.kinds[index]][
                ..., low - origin : high - origin
            ]


class EventTrain:
    """Short events rendered only when a block reaches them.

    ``starts`` must be sorted and ``lengths`` gives each event's length in samples.
    ``render`` returns event ``index``'s full waveform along its last axis; it must return
    the same samples every time it is called, so an event split across blocks is whole.
    """

    def __init__(
        self,
        starts: npt.NDArray[np.int64],
        lengths: npt.NDArray[np.int64],
        render: Callable[[int], Signal],
    ) -> None:
        """Keep the event positions and the renderer of each event."""
        if starts.shape != lengths.shape:
            raise ValueError("starts and lengths must have the same shape")
        if starts.size and np.any(np.diff(starts) < 0):
            raise ValueError("starts must be sorted")
        self.starts = starts
        self.lengths = lengths
        self._render = render
        self._longest = int(lengths.max()) if lengths.size else 0

    def add_to(self, out: Signal, start: int, stop: int) -> None:
        """Add every event overlapping samples ``start`` to ``stop`` into ``out``."""
        first = int(np.searchsorted(self.starts, start - self._longest, side="right"))
        last = int(np.searchsorted(self.starts, stop, side="left"))
        for index in range(first, last):
            origin = int(self.starts[index])
            high = min(origin + int(self.lengths[index]), stop)
            low = max(origin, start)
            if low >= high:
                continue
            waveform = self._render(index)
            out[..., low - start : high - start] += waveform[..., low - origin : high - origin]


def shaping_bins(sample_rate: int) -> Signal:
    """Return the centre frequency in hertz of every spectral shaping bin."""
    return np.fft.rfftfreq(SHAPING_FRAME, d=1.0 / sample_rate)


__all__ = [
    "SHAPING_FRAME",
    "BlockRenderer",
    "EventTrain",
    "SampleIndex",
    "ScheduledWaveforms",
    "Signal",
    "block_ranges",
    "fade_gain",
    "faded",
    "faded_closed_form",
    "frame_count",
    "linear_running_sum",
    "sample_indices",
    "sample_times",
    "shaped_noise",
    "shaping_bins",
]
