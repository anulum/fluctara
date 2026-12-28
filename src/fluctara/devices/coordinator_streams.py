# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device streams on the closed-loop coordinator
"""Retire a canonical stream when its last contributing connection goes away."""

from __future__ import annotations

import threading
from contextlib import ExitStack
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from fluctara.contracts.frames import SignalFrame
    from fluctara.devices.orchestrator import DeviceConnection


@dataclass(slots=True)
class _Source:
    """Count pending calls separately from ownership established by admission."""

    pending: int = 0
    admitted: bool = False


@dataclass(slots=True)
class _Stream:
    """Serialise delivery and unplug for one stream on one coordinator."""

    target: Any
    name: str
    devices: dict[str, _Source] = field(default_factory=dict)
    projected: bool = False
    delivery: threading.RLock = field(default_factory=threading.RLock)
    depth: int = 0

    def reserve(self, device: str) -> _Source:
        """Register a delivery before it waits behind an earlier frame."""
        source = self.devices.get(device)
        if source is None:
            source = self.devices[device] = _Source()
        source.pending += 1
        return source


class CoordinatorStreams:
    """Track the sources of each projection without locking other streams during analysis."""

    def __init__(self) -> None:
        """Start without an attached coordinator."""
        self._lock = threading.Lock()
        self._target: Any = None
        self._projects = False
        self._streams: dict[tuple[int, str], _Stream] = {}

    def _stream(self, name: str) -> _Stream:
        """Find the current destination for a stream while holding the registry lock."""
        key = (id(self._target), name)
        stream = self._streams.get(key)
        if stream is None:
            stream = self._streams[key] = _Stream(self._target, name)
        return stream

    def attach(self, target: Any) -> None:
        """Release projections on the old coordinator before returning from a change."""
        projects = hasattr(target, "ingest_sensor_frame") and hasattr(
            target, "unplug_sensor_stream"
        )
        with self._lock:
            if self._target is target:
                return
            previous = [s for s in self._streams.values() if s.target is self._target]
            for stream in previous:
                stream.devices.clear()
            self._target = target
            self._projects = projects
        self._release(previous)

    def detach(self, connection: DeviceConnection) -> None:
        """Include the adapter's silent presets as well as external bridge frames."""
        with self._lock:
            if not self._projects:
                return
            adapter = connection.adapter
            names = adapter.stream_ids if adapter is not None else ()
            for name in names:
                self._stream(name).projected = True
            affected = []
            for stream in self._streams.values():
                if stream.target is self._target and (
                    stream.name in names or connection.device_id in stream.devices
                ):
                    stream.devices.pop(connection.device_id, None)
                    affected.append(stream)
        self._release(affected)

    def _release(self, streams: list[_Stream]) -> None:
        """Finish every unplug even if a coordinator reports an error."""
        with ExitStack() as cleanup:
            for stream in streams:
                cleanup.callback(self._unplug, stream)

    def _unplug(self, stream: _Stream) -> None:
        """Wait for delivery or defer a reentrant disconnect to its outermost frame."""
        key = (id(stream.target), stream.name)
        with stream.delivery:
            with self._lock:
                if stream.depth or stream.devices or self._streams.get(key) is not stream:
                    return
            try:
                if stream.projected:
                    stream.projected = False
                    stream.target.unplug_sensor_stream(stream.name)
            finally:
                # A reconnect can have claimed this same stream while unplug was running.
                # Its first delivery waits on this stream's lock until unplug completes.
                with self._lock:
                    if not stream.devices:
                        self._streams.pop(key, None)

    def deliver(
        self,
        connection: DeviceConnection,
        frame: SignalFrame | None,
        projected: dict[str, Any],
    ) -> None:
        """Send a current reading and remember which connection supplied its stream."""
        with self._lock:
            target = self._target
            if target is None or connection.detached:
                return
            reserved = None
            if frame is not None and self._projects:
                stream = self._stream(frame.stream_id)
                reserved = stream, stream.reserve(connection.device_id)
        if frame is None or reserved is None:
            # Older consumers accept on_data without exposing per-stream state.
            target.on_data(projected if frame is None else frame)
            return
        stream, source = reserved
        self._project(stream, connection.device_id, source, frame)

    def _project(self, stream: _Stream, device: str, source: _Source, frame: SignalFrame) -> None:
        """Keep a producer only after admission, including when other calls are queued."""
        with stream.delivery:
            with self._lock:
                if stream.devices.get(device) is not source:
                    return
            stream.depth += 1
            admitted = False
            try:
                if source.admitted:
                    stream.target.on_data(frame)
                else:
                    # on_data returns only the command. For a new source we also
                    # need to distinguish admission without a command from a hold.
                    admitted = stream.target.ingest_sensor_frame(frame)["admitted"]
            finally:
                stream.depth -= 1
                with self._lock:
                    source.pending -= 1
                    source.admitted |= admitted
                    stream.projected |= admitted
                    if (
                        not source.admitted
                        and not source.pending
                        and stream.devices.get(device) is source
                    ):
                        del stream.devices[device]
                    unused = not stream.devices
                if unused:
                    self._unplug(stream)
