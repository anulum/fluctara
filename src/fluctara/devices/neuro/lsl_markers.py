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
import math
import threading
import time
from collections.abc import Callable
from typing import Any, SupportsInt, cast
from uuid import uuid4

from fluctara.contracts.frames import (
    EventFrame,
    PrivacyClass,
    QualityAnnotation,
    QualitySeverity,
    SourceIdentity,
    TimeOrigin,
    TimePoint,
    TimeRole,
    TypedValue,
)
from fluctara.devices.errors import STREAM_LOST_TRANSPORT_ERROR
from fluctara.devices.neuro.lsl_clock import (
    DEFAULT_TIME_CORRECTION_INTERVAL_S as _DEFAULT_TIME_CORRECTION_INTERVAL_S,
)
from fluctara.devices.neuro.lsl_clock import (
    MIN_CLOCK_UNCERTAINTY_NS,
    LslInletClock,
)
from fluctara.devices.neuro.lsl_discovery import (
    DEFAULT_RESOLVE_TIMEOUT_S as _DEFAULT_RESOLVE_TIMEOUT_S,
)
from fluctara.devices.neuro.lsl_discovery import LslDiscovery
from fluctara.devices.neuro.lsl_runtime import HAS_PYLSL as HAS_PYLSL
from fluctara.devices.neuro.lsl_runtime import TRANSPORT_ERRORS
from fluctara.devices.neuro.lsl_runtime import pylsl as pylsl
from fluctara.devices.neuro.lsl_xml import (
    LSL_XML_FALLBACK_QUALITY_CODE,
    LslStreamMetadata,
    extract_lsl_stream_metadata,
    sanitise_lsl_text,
)
from fluctara.devices.neuro.stream_polling import InletPolling

MarkerEventSink = Callable[[EventFrame], None]
LossSink = Callable[[str], None]

_POLL_INTERVAL_S = 0.01


class LslMarkerSampleError(ValueError):
    """A marker sample contains a value that cannot be emitted."""


def _sample_to_event_fields(sample: list[Any]) -> dict[str, TypedValue]:
    """Convert one LSL marker sample (string or numeric vector) to bounded ``TypedValue`` fields."""
    if len(sample) == 1:
        item = sample[0]
        if isinstance(item, str):
            text = sanitise_lsl_text(item, max_length=256) or "empty"
            return {"marker": TypedValue(kind="text", value=text)}
        if isinstance(item, bool):
            return {"marker": TypedValue(kind="boolean", value=item)}
        if isinstance(item, int):
            return {"marker": TypedValue(kind="integer", value=item)}
        if isinstance(item, float) and math.isfinite(item):
            return {"marker": TypedValue(kind="number", value=item)}
        raise LslMarkerSampleError(
            "marker sample contains a non-finite or unsupported scalar value"
        )

    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in sample):
        floats = [float(v) for v in sample]
        if not all(math.isfinite(v) for v in floats):
            raise LslMarkerSampleError("numeric marker vector contains non-finite values")
        return {"values": TypedValue(kind="number_vector", value=floats)}

    fields: dict[str, TypedValue] = {}
    for idx, item in enumerate(sample):
        text = sanitise_lsl_text(str(item), max_length=256) or "empty"
        fields[f"ch{idx}"] = TypedValue(kind="text", value=text)
    return fields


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
        self._sequence = 0
        self._epoch_id = f"lsl-markers-0-{uuid4().hex}"
        self._resolved_name = name or stream_type
        self._resolved_source_id = f"lsl:{self._resolved_name}"
        self._metadata: LslStreamMetadata | None = None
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
        return f"lsl.markers:{self._resolved_name}"

    @property
    def metadata(self) -> LslStreamMetadata | None:
        """Return parsed stream metadata from the last :meth:`connect`."""
        return self._metadata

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
        inlet = pylsl.StreamInlet(matched, recover=False)
        info = inlet.info()
        rate = float(info.nominal_srate())
        if not (math.isfinite(rate) and rate >= 0.0):
            inlet.close_stream()
            raise RuntimeError(f"LSL marker stream {matched.name()!r} has invalid nominal_srate")
        self._inlet = inlet
        self._resolved_name = (
            sanitise_lsl_text(getattr(matched, "name", lambda: self._resolved_name)())
            or self._resolved_name
        )
        self._resolved_source_id = (
            sanitise_lsl_text(getattr(matched, "source_id", lambda: f"lsl:{self._resolved_name}")())
            or f"lsl:{self._resolved_name}"
        )
        channel_count_fn = getattr(info, "channel_count", None)
        # liblsl reports the count as an int; the resolved info object is untyped here.
        ch_count = int(cast(SupportsInt, channel_count_fn())) if callable(channel_count_fn) else 1
        self._metadata = extract_lsl_stream_metadata(
            info,
            fallback_name=self._resolved_name,
            fallback_type=self._stream_type,
            fallback_source_id=self._resolved_source_id,
            nominal_srate=rate,
            channel_count=max(1, ch_count),
        )
        self._session += 1
        self._sequence = 0
        self._epoch_id = f"lsl-markers-{self._session}-{uuid4().hex}"
        self._lost_reason = None
        with contextlib.suppress(*TRANSPORT_ERRORS):
            self._clock.start(inlet, pylsl)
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
        arrival_ns = time.monotonic_ns() if arrival_mono_ns is None else arrival_mono_ns
        fields = _sample_to_event_fields(sample)
        self._sequence += 1
        quality: list[QualityAnnotation] = []
        if self._metadata is not None and self._metadata.metadata_warning is not None:
            quality.append(
                QualityAnnotation(
                    code=LSL_XML_FALLBACK_QUALITY_CODE,
                    severity=QualitySeverity.WARNING,
                    channel_index=None,
                    detail=self._metadata.metadata_warning[:256],
                )
            )
        extensions: dict[str, Any] = {"arrival_monotonic_ns": arrival_ns}
        clock = self._clock.snapshot
        if (
            remote_timestamp_s is not None
            and clock is not None
            and (corrected_ns := clock.corrected_ns(remote_timestamp_s)) is not None
        ):
            time_point = TimePoint(
                schema="fluctara.scientific-time.v1",
                role=TimeRole.EXPERIMENT_CORRECTED,
                origin=TimeOrigin.CORRECTED_ESTIMATE,
                domain_id="host.monotonic",
                epoch_id=self._epoch_id,
                ticks=corrected_ns,
                sequence=self._sequence,
                uncertainty_ns=clock.uncertainty_ns,
            )
            extensions.update(
                {
                    "source_timestamp_ns": corrected_ns,
                    "clock_drift_ns": corrected_ns - arrival_ns,
                    "lsl_remote_timestamp_s": float(remote_timestamp_s),
                    "lsl_time_correction_s": clock.offset_s,
                    "lsl_clock_uncertainty_ns": clock.uncertainty_ns,
                }
            )
        else:
            time_point = TimePoint(
                schema="fluctara.scientific-time.v1",
                role=TimeRole.HOST_RECEIVE,
                origin=TimeOrigin.HOST_OBSERVED,
                domain_id="host.monotonic",
                epoch_id=self._epoch_id,
                ticks=arrival_ns,
                sequence=self._sequence,
                uncertainty_ns=MIN_CLOCK_UNCERTAINTY_NS,
            )
            quality.append(
                QualityAnnotation(
                    code="lsl_source_clock_unverified",
                    severity=QualitySeverity.WARNING,
                    channel_index=None,
                    detail="LSL marker timestamp retained outside device-time authority",
                )
            )

        return EventFrame(
            schema="fluctara.frame.v1",
            frame_type="event",
            frame_id=f"{self._epoch_id}:{self._sequence}",
            stream_id=self.stream_id,
            source=SourceIdentity(
                source_id=self._resolved_source_id,
                source_kind=f"lsl.{self._stream_type.lower()}",
                simulated=False,
                manufacturer=self._metadata.manufacturer if self._metadata else None,
                model=self._metadata.model if self._metadata else self._resolved_name,
            ),
            time=time_point,
            privacy_class=PrivacyClass.HEALTH,
            authorization_refs=[],
            quality=quality,
            calibration_refs=[],
            transformation_refs=[],
            event_type="lsl.marker",
            duration_ns=None,
            fields=fields,
            **extensions,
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
                if not sample:
                    self._events_rejected += 1
                    continue
                remote_ts = float(timestamps[idx]) if idx < len(timestamps) else None
                try:
                    event = self.build_marker_event(list(sample), remote_ts)
                except LslMarkerSampleError:
                    self._events_rejected += 1
                    continue
                self._events_received += 1
                callback(event)
            stopped.wait(_POLL_INTERVAL_S)
        return None
