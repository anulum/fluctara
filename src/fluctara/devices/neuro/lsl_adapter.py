# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL Adapter
"""Lab Streaming Layer (LSL) inlet adapter with graceful degradation.

Ingests any LSL stream — Muse via muse-lsl / BlueMuse, OpenBCI, the Neurable
MW75 through the Arctop streamer, and the wider LSL research ecosystem — into
canonical :class:`~fluctara.contracts.frames.SignalFrame` values shared with
BrainFlow and replay. ``pylsl`` wraps the native ``liblsl`` library; when
either is missing the adapter degrades to the same "not installed" contract as
the BrainFlow path, so importing this module never fails.

A stream that dies ends instead of freezing. The inlet is opened without automatic
recovery, so a vanished source raises; that error, or a stream silent for longer than its
stall bound, marks the adapter disconnected and is reported once. A stream without a
nominal sample rate is refused at connect.
Reconnecting is an explicit :meth:`LslAdapter.connect`.
"""

from __future__ import annotations

import contextlib
import math
import threading
import time
from collections.abc import Callable
from typing import Any
from uuid import uuid4

try:
    import pylsl

    HAS_PYLSL = True
except (ImportError, RuntimeError, OSError):
    # pylsl raises RuntimeError/OSError (not ImportError) when the native
    # liblsl shared library cannot be loaded, so catch broadly — an unusable
    # pylsl degrades to the same contract as "not installed".
    HAS_PYLSL = False

from fluctara.contracts.frames import (
    QualityAnnotation,
    QualitySeverity,
    SignalFrame,
)
from fluctara.devices.errors import STREAM_LOST_STALLED, STREAM_LOST_TRANSPORT_ERROR
from fluctara.devices.frames import SignalChannel, SignalFrameFactory

DeviceSink = Callable[[SignalFrame], None]
LossSink = Callable[[str], None]

#: Errors an inlet raises when its source or transport fails; each ends the stream as lost.
_TRANSPORT_ERRORS: tuple[type[Exception], ...] = (
    (pylsl.util.LostError, pylsl.util.InternalError, OSError) if HAS_PYLSL else (OSError,)
)

#: Default seconds to wait for a matching LSL stream to appear.
_DEFAULT_RESOLVE_TIMEOUT_S = 5.0
#: Seconds between inlet polls in the streaming loop.
_POLL_INTERVAL_S = 0.1
#: Non-blocking chunk pull — pacing is handled by the poll interval.
_PULL_TIMEOUT_S = 0.0
#: Default seconds a regular-rate stream may stay silent before it counts as stalled.
_DEFAULT_STALL_TIMEOUT_S = 2.0


class LslAdapter:
    """Resolve an LSL inlet and stream it as batched device-data packets.

    Parameters
    ----------
    stream_type:
        LSL stream ``type`` to resolve (e.g. ``"EEG"``).
    name:
        Optional exact stream ``name`` to disambiguate several streams that
        share a type.
    resolve_timeout:
        Seconds to wait for a matching stream before :meth:`connect` fails.
    stall_timeout:
        Seconds the stream may deliver nothing before it is lost as stalled.
    """

    def __init__(
        self,
        *,
        stream_type: str = "EEG",
        name: str | None = None,
        resolve_timeout: float = _DEFAULT_RESOLVE_TIMEOUT_S,
        stall_timeout: float = _DEFAULT_STALL_TIMEOUT_S,
    ) -> None:
        """Record which stream to resolve; nothing is resolved until :meth:`connect`.

        Raises
        ------
        ValueError
            If ``stall_timeout`` is not a positive, finite number of seconds.
        """
        if not (math.isfinite(stall_timeout) and stall_timeout > 0):
            raise ValueError("stall_timeout must be a positive, finite number of seconds")
        self._stall_timeout = stall_timeout
        self._stream_type = stream_type
        self._name = name
        self._resolve_timeout = resolve_timeout
        self._inlet: Any = None
        self._sample_rate = 0.0
        self._connected = False
        self._streaming = False
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._samples_received = 0
        self._session = 0
        self._sequence = 0
        self._frame_factory: SignalFrameFactory | None = None
        self._resolved_name = name or stream_type
        self._resolved_source_id = f"lsl:{self._resolved_name}"
        self._lost_reason: str | None = None

    @property
    def is_connected(self) -> bool:
        """Return whether an inlet has been resolved."""
        return self._connected

    @property
    def is_streaming(self) -> bool:
        """Return whether the poll thread is active."""
        return self._streaming

    @property
    def samples_received(self) -> int:
        """Return the running count of samples pulled from the inlet."""
        return self._samples_received

    @property
    def sample_rate(self) -> float:
        """Return the resolved stream's nominal sample rate in hertz."""
        return self._sample_rate

    @property
    def lost_reason(self) -> str | None:
        """Why the last stream ended on its own, or ``None`` while none has been lost."""
        return self._lost_reason

    def connect(self) -> None:
        """Resolve a matching LSL stream and open an inlet.

        Raises
        ------
        RuntimeError
            If ``pylsl`` is unavailable, no stream matches ``stream_type`` (and ``name``
            when given) within ``resolve_timeout``, or the matching stream has no positive,
            finite nominal sample rate. Canonical frames need one, and an irregular-rate
            stream would otherwise end the polling thread at its first chunk.
        """
        if not HAS_PYLSL:
            raise RuntimeError("pylsl not installed. Install with: pip install 'fluctara[devices]'")
        streams = pylsl.resolve_streams(self._resolve_timeout)
        matches = [s for s in streams if s.type() == self._stream_type]
        if self._name is not None:
            matches = [s for s in matches if s.name() == self._name]
        if not matches:
            raise RuntimeError(
                f"no LSL stream found for type={self._stream_type!r} name={self._name!r}"
            )
        matched = matches[0]
        # No automatic recovery: a vanished source must surface as a loss, not as a
        # silently empty inlet that a closed loop would read as a quiet signal.
        inlet = pylsl.StreamInlet(matched, recover=False)
        rate = float(inlet.info().nominal_srate())
        if not (math.isfinite(rate) and rate > 0):
            inlet.close_stream()
            raise RuntimeError(
                f"LSL stream {matched.name()!r} has no nominal sample rate; "
                "canonical frames need one"
            )
        self._inlet = inlet
        self._sample_rate = rate
        self._resolved_name = _metadata_text(matched, "name", self._resolved_name)
        self._resolved_source_id = _metadata_text(
            matched,
            "source_id",
            f"lsl:{self._resolved_name}",
        )
        self._session += 1
        self._sequence = 0
        self._frame_factory = None
        self._lost_reason = None
        self._connected = True

    def disconnect(self) -> None:
        """Stop streaming and close the inlet; closing a lost inlet is best effort."""
        self.stop_stream()
        if self._inlet is not None:
            if self._lost_reason is None:
                self._inlet.close_stream()
            else:
                with contextlib.suppress(*_TRANSPORT_ERRORS):
                    self._inlet.close_stream()
        self._connected = False
        self._inlet = None

    def start_stream(self, callback: DeviceSink, on_lost: LossSink | None = None) -> None:
        """Begin pulling chunks on a background daemon thread.

        Parameters
        ----------
        callback:
            Receives every frame.
        on_lost:
            Called once, with the loss reason, when the source vanishes or a regular-rate
            stream stalls. It runs on the polling thread after the adapter has marked
            itself disconnected. A failure that races a deliberate stop is still
            reported, because the transport did fail.

        Raises
        ------
        RuntimeError
            If called before a successful :meth:`connect`.
        """
        if not self._connected or self._inlet is None:
            raise RuntimeError("Not connected")
        self._streaming = True
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._poll_loop, args=(callback, on_lost), daemon=True
        )
        self._thread.start()

    def stop_stream(self) -> None:
        """Signal the poll thread to stop and wait briefly for it to finish.

        Called from ``on_lost`` on the polling thread itself, it does not wait for that
        thread, which is already ending.
        """
        self._stop_event.set()
        if self._thread is not None:
            if self._thread is not threading.current_thread():
                self._thread.join(timeout=2.0)
            self._thread = None
        self._streaming = False

    def _mark_lost(self, reason: str, on_lost: LossSink | None) -> None:
        """End the stream as lost, record why, and report it to ``on_lost`` once."""
        self._lost_reason = reason
        self._connected = False
        self._streaming = False
        if on_lost is not None:
            on_lost(reason)

    def _poll_loop(self, callback: DeviceSink, on_lost: LossSink | None) -> None:
        """Pull chunks and emit each non-empty one; end the stream when it is lost."""
        inlet = self._inlet
        assert inlet is not None
        last_sample = time.monotonic()
        while not self._stop_event.is_set():
            try:
                chunk, _timestamps = inlet.pull_chunk(timeout=_PULL_TIMEOUT_S)
            except _TRANSPORT_ERRORS:
                self._mark_lost(STREAM_LOST_TRANSPORT_ERROR, on_lost)
                return
            now = time.monotonic()
            if not chunk and now - last_sample > self._stall_timeout:
                self._mark_lost(STREAM_LOST_STALLED, on_lost)
                return
            if chunk:
                last_sample = now
                self._samples_received += len(chunk)
                channels = _to_channel_major(chunk)
                factory = self._frame_factory
                if factory is None:
                    factory = SignalFrameFactory(
                        stream_id=f"lsl:{self._resolved_name}",
                        source_id=self._resolved_source_id,
                        source_kind=f"lsl.{self._stream_type.lower()}",
                        channels=[
                            SignalChannel(
                                channel_id=f"lsl.channel.{index}",
                                measure_id=f"{self._stream_type.lower()}.sample",
                                unit_ucum="1",
                            )
                            for index in range(len(channels))
                        ],
                        sample_rate_hz=self._sample_rate,
                        epoch_id=f"lsl-session-{self._session}-{uuid4().hex}",
                        simulated=False,
                        model=self._resolved_name,
                    )
                    self._frame_factory = factory
                self._sequence += 1
                callback(
                    factory.build(
                        channels,
                        ticks=time.monotonic_ns(),
                        sequence=self._sequence,
                        quality=[
                            QualityAnnotation(
                                code="lsl_source_clock_unverified",
                                severity=QualitySeverity.WARNING,
                                channel_index=None,
                                detail="LSL timestamps retained outside device-time authority",
                            )
                        ],
                    )
                )
            self._stop_event.wait(_POLL_INTERVAL_S)


def _to_channel_major(chunk: list[list[float]]) -> list[list[float]]:
    """Transpose an LSL sample-major chunk to the channel-major device shape."""
    return [list(channel) for channel in zip(*chunk, strict=True)]


def _metadata_text(info: Any, accessor: str, fallback: str) -> str:
    """Read bounded stream metadata without trusting optional SDK values."""

    value = getattr(info, accessor, lambda: fallback)()
    if not isinstance(value, str) or not value or len(value) > 96:
        return fallback
    return value
