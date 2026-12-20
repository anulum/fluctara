# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — EDF Replay Source
"""Replay an EDF recording as a live-shaped device source.

The offline validators in :mod:`fluctara.replay` drive the entrainment
controller directly from a recording. This source instead reproduces the
*device ingestion* contract — canonical
:class:`~fluctara.contracts.frames.SignalFrame` values — so the whole
ingestion path (EVS sampling, band-power extraction, closed-loop rules) can be
exercised end-to-end against a real recording without hardware. The packets are
delivered to any sink, so a recording can drive the closed-loop coordinator::

    from fluctara.replay.edf import EdfReader

    with EdfReader(path) as reader:
        ReplayDevice(reader).drain(coordinator.on_data)

:meth:`ReplayDevice.drain` emits every batch synchronously (deterministic, for
validation and tests); :meth:`ReplayDevice.start` emits on a background thread
paced to the recording's own timeline (for live-like demos).
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from typing import TYPE_CHECKING

from fluctara.contracts.frames import SignalFrame
from fluctara.devices.frames import SignalChannel, SignalFrameFactory

if TYPE_CHECKING:
    from fluctara.replay.edf import EdfReader

#: Seconds :meth:`ReplayDevice.stop` waits for the paced thread to finish.
_JOIN_TIMEOUT_S = 2.0

DeviceSink = Callable[[SignalFrame], object]


class ReplayDevice:
    """Emit an EDF recording as batched device-data packets."""

    def __init__(
        self,
        reader: EdfReader,
        *,
        channels: tuple[int, ...] | None = None,
        batch_seconds: float = 0.1,
        speed: float = 1.0,
    ) -> None:
        """Select the channels and batch size and prepare the frame factory; see the class.

        Parameters
        ----------
        reader : EdfReader
            An open :class:`~fluctara.replay.edf.EdfReader` for the recording.
        channels : tuple[int, ...] | None
            Signal indices to replay. When ``None``, every signal sharing signal
            ``0``'s sample rate is selected, which skips a differently-sampled
            EDF+ annotations channel.
        batch_seconds : float
            Duration of each emitted packet in seconds. Governs both the batch size
            and, for :meth:`start`, the pacing interval.
        speed : float
            Playback rate multiplier for :meth:`start`. ``1.0`` replays in real
            time, ``2.0`` twice as fast, ``0.0`` as fast as the thread allows.
            Ignored by :meth:`drain`.

        Raises
        ------
        ValueError
            If ``batch_seconds`` is not positive, ``speed`` is negative, no channel
            is selected, or the selected channels do not share a sample rate.
        """
        if batch_seconds <= 0.0:
            raise ValueError(f"batch_seconds must be positive, got {batch_seconds}")
        if speed < 0.0:
            raise ValueError(f"speed must be non-negative, got {speed}")
        self._reader = reader
        self._channels, self._sample_rate = _resolve_channels(reader, channels)
        self._batch_seconds = batch_seconds
        self._batch_size = max(1, int(round(self._sample_rate * batch_seconds)))
        self._speed = speed
        self._n_samples = min(reader.n_samples(ch) for ch in self._channels)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._frame_factory = SignalFrameFactory(
            stream_id="replay:edf",
            source_id="replay:edf",
            source_kind="replay.edf",
            channels=[
                SignalChannel(
                    channel_id=reader.header.signals[channel].label or f"edf.channel.{channel}",
                    measure_id="eeg.potential",
                    unit_ucum=reader.header.signals[channel].physical_dimension or "1",
                )
                for channel in self._channels
            ],
            sample_rate_hz=self._sample_rate,
            epoch_id="replay-epoch-1",
            simulated=True,
            model="EDF recording",
            uncertainty_ns=0,
        )

    @property
    def sample_rate(self) -> float:
        """Return the shared sample rate of the replayed channels in hertz."""
        return self._sample_rate

    @property
    def channels(self) -> tuple[int, ...]:
        """Return the replayed signal indices."""
        return self._channels

    @property
    def batch_count(self) -> int:
        """Return how many packets a full replay emits."""
        return (self._n_samples + self._batch_size - 1) // self._batch_size

    @property
    def is_running(self) -> bool:
        """Return whether a paced :meth:`start` thread is alive."""
        return self._thread is not None and self._thread.is_alive()

    def drain(self, sink: DeviceSink) -> int:
        """Emit every packet synchronously and return how many were sent.

        Parameters
        ----------
        sink : DeviceSink
            Callable receiving each device-data packet, e.g.
            ``coordinator.on_data``.

        Returns
        -------
        int
            Number of packets emitted synchronously.
        """
        count = 0
        for packet in self._packets():
            sink(packet)
            count += 1
        return count

    def start(self, sink: DeviceSink) -> None:
        """Begin paced replay on a background daemon thread.

        A second call while already running is a no-op. Packets stop early if
        :meth:`stop` is called mid-replay.
        """
        if self.is_running:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, args=(sink,), daemon=True)
        self._thread.start()

    def stop(self) -> None:
        """Signal the paced thread to stop and wait briefly for it to finish."""
        self._stop.set()
        thread = self._thread
        if thread is not None:
            thread.join(timeout=_JOIN_TIMEOUT_S)
        self._thread = None

    def _run(self, sink: DeviceSink) -> None:
        """Paced replay loop: emit each packet then wait one interval.

        ``Event.wait`` with a zero interval (``speed == 0``) returns
        immediately, so the same loop covers both paced and as-fast-as-possible
        replay; a truthy return means :meth:`stop` fired and the loop ends.
        """
        interval = self._batch_seconds / self._speed if self._speed > 0.0 else 0.0
        for packet in self._packets():
            sink(packet)
            if self._stop.wait(interval):
                break

    def _packets(self) -> Iterator[SignalFrame]:
        """Yield the recording as canonical signal frames."""
        for index, start in enumerate(range(0, self._n_samples, self._batch_size)):
            count = min(self._batch_size, self._n_samples - start)
            channels = [
                self._reader.read_physical(ch, start=start, count=count).tolist()
                for ch in self._channels
            ]
            yield self._frame_factory.build(
                channels,
                ticks=round(start * 1_000_000_000 / self._sample_rate),
                sequence=index + 1,
            )


def _resolve_channels(
    reader: EdfReader, channels: tuple[int, ...] | None
) -> tuple[tuple[int, ...], float]:
    """Resolve the replay channel set and assert it shares one sample rate."""
    if channels is None:
        base_rate = reader.sample_rate(0)
        channels = tuple(s for s in range(reader.n_signals) if reader.sample_rate(s) == base_rate)
    if not channels:
        raise ValueError("no channels selected for replay")
    rates = {reader.sample_rate(ch) for ch in channels}
    if len(rates) != 1:
        raise ValueError(f"replay channels must share a sample rate, got {sorted(rates)}")
    return tuple(channels), rates.pop()
