# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Signal Replay
"""Replay a recorded biosignal as a windowed stream — a device substitute.

With no live hardware, a recorded channel replayed window-by-window drives the
same framing the closed loop would receive from a sensor. :func:`window_starts`
gives the deterministic frame offsets (shared with multi-channel alignment in the
DSP-validation harness); :class:`SignalReplay` wraps a lazy reader so a long
recording streams without being fully materialised.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Sequence

import numpy as np
import numpy.typing as npt

from fluctara.contracts.frames import SignalFrame
from fluctara.devices.frames import SignalChannel, SignalFrameFactory
from fluctara.replay.edf import EdfReader

ReadWindow = Callable[[int, int], npt.NDArray[np.float64]]


def window_starts(n_samples: int, window_size: int, hop: int) -> range:
    """Frame start offsets for full (non-partial) windows.

    Parameters
    ----------
    n_samples : int
        Length of the signal.
    window_size : int
        Samples per window (must be positive).
    hop : int
        Advance between consecutive window starts (must be positive).

    Returns
    -------
    range
        Start offsets ``0, hop, 2·hop, …`` for which a full ``window_size`` window
        fits within ``n_samples``. Empty when the signal is shorter than one window.

    Raises
    ------
    ValueError
        If ``window_size`` or ``hop`` is not positive.
    """
    if window_size <= 0:
        raise ValueError(f"window_size must be positive, got {window_size}")
    if hop <= 0:
        raise ValueError(f"hop must be positive, got {hop}")
    if n_samples < window_size:
        return range(0)
    return range(0, n_samples - window_size + 1, hop)


class SignalReplay:
    """Stream a recorded signal as fixed-size windows."""

    def __init__(
        self,
        read: ReadWindow,
        n_samples: int,
        sample_rate: float,
        window_size: int,
        hop: int | None = None,
        *,
        channel_id: str = "recorded.signal",
        measure_id: str = "biosignal.sample",
        unit_ucum: str = "1",
    ) -> None:
        """Set up the recording reader and fixed-size sample windows.

        Parameters
        ----------
        read : ReadWindow
            Lazy reader ``read(start, count) -> ndarray`` returning the requested window.
        n_samples : int
            Total length of the signal.
        sample_rate : float
            Sampling rate in hertz (carried for downstream DSP configuration).
        window_size : int
            Samples per emitted window.
        hop : int | None
            Advance between windows; defaults to ``window_size`` (non-overlapping).
        channel_id : str
            Channel assigned to the replayed signal.
        measure_id : str
            Measurement represented by the replay channel.
        unit_ucum : str
            UCUM unit for the replayed measurement.
        """
        self._read = read
        self._n_samples = n_samples
        self._sample_rate = sample_rate
        self._window_size = window_size
        self._hop = window_size if hop is None else hop
        self._starts = window_starts(n_samples, self._window_size, self._hop)
        self._frame_factory = SignalFrameFactory(
            stream_id="replay:signal",
            source_id="replay:signal",
            source_kind="replay.recorded_signal",
            channels=[
                SignalChannel(
                    channel_id=channel_id,
                    measure_id=measure_id,
                    unit_ucum=unit_ucum,
                )
            ],
            sample_rate_hz=sample_rate,
            epoch_id="replay-epoch-1",
            simulated=True,
            uncertainty_ns=0,
        )

    @classmethod
    def from_array(
        cls,
        samples: Sequence[float] | npt.NDArray[np.float64],
        sample_rate: float,
        window_size: int,
        hop: int | None = None,
    ) -> SignalReplay:
        """Build a replay over an in-memory signal (used mainly by tests)."""
        data = np.asarray(samples, dtype=np.float64)

        def _read(start: int, count: int) -> npt.NDArray[np.float64]:
            return data[start : start + count]

        return cls(_read, len(data), sample_rate, window_size, hop)

    @classmethod
    def from_edf(
        cls,
        reader: EdfReader,
        signal: int,
        window_size: int,
        hop: int | None = None,
    ) -> SignalReplay:
        """Build a replay that streams ``signal`` lazily from an :class:`EdfReader`."""

        def _read(start: int, count: int) -> npt.NDArray[np.float64]:
            return reader.read_physical(signal, start, count)

        return cls(
            _read,
            reader.n_samples(signal),
            reader.sample_rate(signal),
            window_size,
            hop,
            channel_id=reader.header.signals[signal].label or f"edf.channel.{signal}",
            measure_id="biosignal.sample",
            unit_ucum=reader.header.signals[signal].physical_dimension or "1",
        )

    @property
    def sample_rate(self) -> float:
        """Sampling rate in hertz."""
        return self._sample_rate

    @property
    def window_size(self) -> int:
        """Samples per window."""
        return self._window_size

    def window_count(self) -> int:
        """Return number of full windows this replay will emit."""
        return len(self._starts)

    def frames(self) -> Iterator[SignalFrame]:
        """Yield each full window as a canonical replay frame."""
        for sequence, start in enumerate(self._starts, start=1):
            yield self._frame_factory.build(
                [self._read(start, self._window_size).tolist()],
                ticks=round(start * 1_000_000_000 / self._sample_rate),
                sequence=sequence,
            )

    def windows(self) -> Iterator[npt.NDArray[np.float64]]:
        """Yield raw windows for low-level DSP compatibility."""
        for start in self._starts:
            yield self._read(start, self._window_size)
