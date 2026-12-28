# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Irregular LSL Markers Inlet Adapter
"""Lab Streaming Layer (LSL) irregular-rate ``Markers`` event inlet adapter.

Ingests irregular (``nominal_srate == 0.0``) string or numeric LSL marker
streams (PsychoPy, LabRecorder, OpenSesame, hardware stimulus triggers) on a
user-local runtime and emits canonical :class:`~fluctara.contracts.frames.EventFrame`
records with host-monotonic clock-corrected timestamps. Unlike regular-rate
biosignal streams, quiet inter-event intervals are valid and never treated as a
stream stall; only transport failures report loss.
"""

from __future__ import annotations

import contextlib
import threading
import time
from collections.abc import Callable
from typing import Any, SupportsInt, cast
from uuid import uuid4

from fluctara.contracts.frames import EventFrame
from fluctara.devices.errors import STREAM_LOST_TRANSPORT_ERROR
from fluctara.devices.neuro.lsl_clock import (
    DEFAULT_TIME_CORRECTION_INTERVAL_S as _DEFAULT_TIME_CORRECTION_INTERVAL_S,
)
from fluctara.devices.neuro.lsl_clock import LslInletClock
from fluctara.devices.neuro.lsl_discovery import (
    DEFAULT_RESOLVE_TIMEOUT_S as _DEFAULT_RESOLVE_TIMEOUT_S,
)
from fluctara.devices.neuro.lsl_discovery import LslDiscovery
from fluctara.devices.neuro.lsl_marker_events import LslMarkerEventFactory
from fluctara.devices.neuro.lsl_marker_events import LslMarkerSampleError as LslMarkerSampleError
from fluctara.devices.neuro.lsl_runtime import HAS_PYLSL as HAS_PYLSL
from fluctara.devices.neuro.lsl_runtime import TRANSPORT_ERRORS
from fluctara.devices.neuro.lsl_runtime import pylsl as pylsl
from fluctara.devices.neuro.lsl_xml import (
    LslStreamMetadata,
    extract_lsl_stream_metadata,
    sanitise_lsl_text,
)
from fluctara.devices.neuro.stream_polling import InletPolling

MarkerEventSink = Callable[[EventFrame], None]
LossSink = Callable[[str], None]

_POLL_INTERVAL_S = 0.01


class LslMarkersAdapter:
    """Resolve irregular LSL ``Markers`` stream and emit canonical :class:`EventFrame` records."""

    def __init__(
        self,
        *,
        stream_type: str = "Markers",
        name: str | None = None,
        resolve_timeout: float = _DEFAULT_RESOLVE_TIMEOUT_S,
        time_correction_interval_s: float = _DEFAULT_TIME_CORRECTION_INTERVAL_S,
    ) -> None:
        """Configure irregular marker inlet parameters without resolving yet.

        Parameters
        ----------
        stream_type : str
            LSL stream ``type`` to resolve (default ``"Markers"``).
        name : str | None
            Optional exact stream ``name`` filter.
        resolve_timeout : float
            Maximum seconds to search for a matching stream. A non-positive or non-finite
            interval raises ``ValueError``.
        time_correction_interval_s : float
            Seconds between periodic ``inlet.time_correction()`` refreshes.
            A non-positive or non-finite interval raises ``ValueError``.
        """
        self._clock = LslInletClock(time_correction_interval_s)
        self._stream_type = stream_type
        self._name = name
        self._discovery = LslDiscovery(resolve_timeout)
        self._inlet: Any = None
        self._connected = False
        self._polling = InletPolling()
        self._events_received = 0
        self._events_rejected = 0
        self._session = 0
        initial_name = name or stream_type
        self._events = LslMarkerEventFactory(
            LslStreamMetadata(
                name=initial_name,
                stream_type=stream_type,
                source_id=f"lsl:{initial_name}",
                nominal_srate=0.0,
                channel_count=1,
                model=initial_name,
            ),
            epoch_id=f"lsl-markers-0-{uuid4().hex}",
        )
        self._lost_reason: str | None = None

    @property
    def is_connected(self) -> bool:
        """Return whether an irregular marker inlet is open."""
        return self._connected

    @property
    def is_streaming(self) -> bool:
        """Return whether the background marker polling thread is active."""
        return self._polling.active

    @property
    def events_received(self) -> int:
        """Return the number of marker events emitted on this adapter."""
        return self._events_received

    @property
    def events_rejected(self) -> int:
        """Return the number of invalid samples skipped by the live receiver."""
        return self._events_rejected

    @property
    def stream_id(self) -> str:
        """Return the canonical ``stream_id`` for emitted marker event frames."""
        return self._events.stream_id

    @property
    def metadata(self) -> LslStreamMetadata | None:
        """Return parsed stream metadata from the last :meth:`connect`."""
        return self._events.metadata if self._session else None

    @property
    def lost_reason(self) -> str | None:
        """Return the transport loss reason, or ``None`` when healthy."""
        return self._lost_reason

    def connect(self) -> None:
        """Resolve a matching irregular LSL marker stream on a user-local runtime."""
        matched = self._discovery.resolve(self._stream_type, self._name)
        if matched is None:
            raise RuntimeError(
                f"no LSL marker stream found for type={self._stream_type!r} name={self._name!r}"
            )
        with contextlib.ExitStack() as opening:
            inlet = pylsl.StreamInlet(matched, recover=False)
            opening.callback(inlet.close_stream)
            info = inlet.info()
            previous = self._events.metadata.name
            name = sanitise_lsl_text(getattr(matched, "name", lambda: previous)()) or previous
            source_id = (
                sanitise_lsl_text(getattr(matched, "source_id", lambda: None)()) or f"lsl:{name}"
            )
            channel_count = getattr(info, "channel_count", None)
            width = int(cast(SupportsInt, channel_count())) if callable(channel_count) else 1
            metadata = extract_lsl_stream_metadata(
                info,
                fallback_name=name,
                fallback_type=self._stream_type,
                fallback_source_id=source_id,
                nominal_srate=float(info.nominal_srate()),
                channel_count=max(1, width),
            )
            events = LslMarkerEventFactory(
                metadata, epoch_id=f"lsl-markers-{self._session + 1}-{uuid4().hex}"
            )
            with contextlib.suppress(*TRANSPORT_ERRORS):
                self._clock.start(inlet, pylsl)
            opening.pop_all()
        self._inlet = inlet
        self._events = events
        self._session += 1
        self._lost_reason = None
        self._connected = True

    def disconnect(self) -> None:
        """Stop polling and close the marker inlet cleanly."""
        self.stop_stream()
        if self._inlet is not None:
            if self._lost_reason is None:
                self._inlet.close_stream()
            else:
                with contextlib.suppress(*TRANSPORT_ERRORS):
                    self._inlet.close_stream()
        self._connected = False
        self._inlet = None

    def start_stream(self, callback: MarkerEventSink, on_lost: LossSink | None = None) -> None:
        """Start a marker receiver and discard the previous receiver's pending events."""
        inlet = self._inlet
        if not self._connected or inlet is None:
            raise RuntimeError("Not connected")
        self._polling.start(
            lambda stopped: self._poll_loop(inlet, stopped, callback),
            lambda reason: self._mark_lost(reason, on_lost),
        )

    def stop_stream(self) -> None:
        """Signal the marker poll thread to stop and join it."""
        self._polling.stop()

    def build_marker_event(
        self,
        sample: list[Any],
        remote_timestamp_s: float | None,
        *,
        arrival_mono_ns: int | None = None,
    ) -> EventFrame:
        """Construct one canonical :class:`EventFrame` for an LSL marker sample."""
        return self._events.build(
            sample,
            remote_timestamp_s,
            arrival_mono_ns=time.monotonic_ns() if arrival_mono_ns is None else arrival_mono_ns,
            clock_state=self._clock.snapshot,
        )

    def _mark_lost(self, reason: str, on_lost: LossSink | None) -> None:
        """Mark the marker stream lost and invoke ``on_lost`` once."""
        self._lost_reason = reason
        self._connected = False
        if on_lost is not None:
            on_lost(reason)

    def _poll_loop(
        self,
        inlet: Any,
        stopped: threading.Event,
        callback: MarkerEventSink,
    ) -> str | None:
        """Poll irregular marker samples without stalling on quiet intervals."""
        while not stopped.is_set():
            try:
                self._clock.refresh_if_due(inlet, timeout_s=0.1)
                chunk, timestamps = inlet.pull_chunk(timeout=0.0)
            except TRANSPORT_ERRORS:
                return STREAM_LOST_TRANSPORT_ERROR
            for idx, sample in enumerate(chunk):
                if stopped.is_set():
                    return None
                remote_ts = float(timestamps[idx]) if idx < len(timestamps) else None
                try:
                    event = self.build_marker_event(sample, remote_ts)
                except LslMarkerSampleError:
                    self._events_rejected += 1
                    continue
                self._events_received += 1
                callback(event)
            stopped.wait(_POLL_INTERVAL_S)
        return None
