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
from typing import TYPE_CHECKING, Any, SupportsInt, cast
from uuid import uuid4

from fluctara.config import local_hardware_transports_enabled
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
from fluctara.devices.errors import (
    STREAM_LOST_TRANSPORT_ERROR,
    LocalHardwareRuntimeRequiredError,
)
from fluctara.devices.extras import INSTALL_DEVICE_PACKAGES
from fluctara.devices.neuro.lsl_xml import (
    LSL_XML_FALLBACK_QUALITY_CODE,
    LslStreamMetadata,
    extract_lsl_stream_metadata,
    sanitise_lsl_text,
)

if TYPE_CHECKING:
    import pylsl
else:
    try:
        import pylsl
    except ImportError, RuntimeError, OSError:
        pylsl = None

HAS_PYLSL = pylsl is not None

MarkerEventSink = Callable[[EventFrame], None]
LossSink = Callable[[str], None]

_TRANSPORT_ERRORS: tuple[type[Exception], ...] = (
    (pylsl.util.LostError, pylsl.util.InternalError, OSError) if HAS_PYLSL else (OSError,)
)
_TIME_CORRECTION_TIMEOUT_ERRORS: tuple[type[Exception], ...] = (
    (pylsl.util.TimeoutError, TimeoutError) if HAS_PYLSL else (TimeoutError,)
)

_DEFAULT_RESOLVE_TIMEOUT_S = 5.0
_POLL_INTERVAL_S = 0.01
_DEFAULT_TIME_CORRECTION_INTERVAL_S = 5.0
_DEFAULT_TIME_CORRECTION_TIMEOUT_S = 2.0
_MIN_CLOCK_UNCERTAINTY_NS = 1_000_000


def _sample_marker_time_correction(
    inlet: Any,
    timeout_s: float,
    previous_offset_s: float | None,
) -> tuple[float, float, int, int] | None:
    """Sample ``inlet.time_correction()`` and bracket ``pylsl.local_clock()``."""
    tc_fn = getattr(inlet, "time_correction", None)
    local_clock_fn = getattr(pylsl, "local_clock", None) if HAS_PYLSL else None
    if not callable(tc_fn) or not callable(local_clock_fn):
        return None
    try:
        raw_offset = tc_fn(timeout=timeout_s)
    except _TIME_CORRECTION_TIMEOUT_ERRORS:
        return None
    mono_before = time.monotonic_ns()
    raw_lsl_now = local_clock_fn()
    mono_after = time.monotonic_ns()
    if (
        isinstance(raw_offset, bool)
        or not isinstance(raw_offset, (int, float))
        or not math.isfinite(float(raw_offset))
        or isinstance(raw_lsl_now, bool)
        or not isinstance(raw_lsl_now, (int, float))
        or not math.isfinite(float(raw_lsl_now))
    ):
        return None
    offset_s = float(raw_offset)
    lsl_now_s = float(raw_lsl_now)
    anchor_mono_ns = (mono_before + mono_after) // 2
    anchor_bracket_ns = (mono_after - mono_before) // 2
    step_ns = (
        abs(int(round((offset_s - previous_offset_s) * 1_000_000_000)))
        if previous_offset_s is not None
        else 0
    )
    return (
        offset_s,
        lsl_now_s,
        anchor_mono_ns,
        _MIN_CLOCK_UNCERTAINTY_NS + anchor_bracket_ns + step_ns,
    )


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
        raise ValueError("marker sample contains a non-finite or unsupported scalar value")

    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in sample):
        floats = [float(v) for v in sample]
        if not all(math.isfinite(v) for v in floats):
            raise ValueError("numeric marker vector contains non-finite values")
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
            Seconds to wait for a matching LSL stream in :meth:`connect`.
        time_correction_interval_s : float
            Seconds between periodic ``inlet.time_correction()`` refreshes.

        Raises
        ------
        ValueError
            The time correction interval is not finite and positive.
        """
        if not (math.isfinite(time_correction_interval_s) and time_correction_interval_s > 0):
            raise ValueError(
                "time_correction_interval_s must be a positive, finite number of seconds"
            )
        self._stream_type = stream_type
        self._name = name
        self._resolve_timeout = resolve_timeout
        self._time_correction_interval_s = time_correction_interval_s
        self._inlet: Any = None
        self._connected = False
        self._streaming = False
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._events_received = 0
        self._session = 0
        self._sequence = 0
        self._epoch_id = f"lsl-markers-0-{uuid4().hex}"
        self._resolved_name = name or stream_type
        self._resolved_source_id = f"lsl:{self._resolved_name}"
        self._metadata: LslStreamMetadata | None = None
        self._lost_reason: str | None = None
        self._clock_offset_s: float | None = None
        self._anchor_lsl_s: float | None = None
        self._anchor_mono_ns: int | None = None
        self._clock_uncertainty_ns: int | None = None
        self._last_clock_sync_mono = 0.0

    @property
    def is_connected(self) -> bool:
        """Return whether an irregular marker inlet is open."""
        return self._connected

    @property
    def is_streaming(self) -> bool:
        """Return whether the background marker polling thread is active."""
        return self._streaming

    @property
    def events_received(self) -> int:
        """Return the number of marker events emitted on this adapter."""
        return self._events_received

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

    def _refresh_time_correction(self, inlet: Any, *, timeout_s: float) -> None:
        """Sample ``inlet.time_correction()`` and store the monotonic clock anchor."""
        self._last_clock_sync_mono = time.monotonic()
        synced = _sample_marker_time_correction(inlet, timeout_s, self._clock_offset_s)
        if synced is not None:
            offset_s, anchor_lsl_s, anchor_mono_ns, uncertainty_ns = synced
            self._clock_offset_s = offset_s
            self._anchor_lsl_s = anchor_lsl_s
            self._anchor_mono_ns = anchor_mono_ns
            self._clock_uncertainty_ns = uncertainty_ns

    def connect(self) -> None:
        """Resolve a matching irregular LSL marker stream on a user-local runtime."""
        if not local_hardware_transports_enabled():
            raise LocalHardwareRuntimeRequiredError()
        if not HAS_PYLSL:
            raise RuntimeError(f"pylsl not installed. {INSTALL_DEVICE_PACKAGES}")
        streams = pylsl.resolve_streams(self._resolve_timeout)
        matches = [s for s in streams if s.type() == self._stream_type]
        if self._name is not None:
            matches = [s for s in matches if s.name() == self._name]
        if not matches:
            raise RuntimeError(
                f"no LSL marker stream found for type={self._stream_type!r} name={self._name!r}"
            )
        matched = matches[0]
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
        self._clock_offset_s = None
        self._anchor_lsl_s = None
        self._anchor_mono_ns = None
        self._clock_uncertainty_ns = None
        with contextlib.suppress(*_TRANSPORT_ERRORS):
            self._refresh_time_correction(
                inlet,
                timeout_s=_DEFAULT_TIME_CORRECTION_TIMEOUT_S,
            )
        self._connected = True

    def disconnect(self) -> None:
        """Stop polling and close the marker inlet cleanly."""
        self.stop_stream()
        if self._inlet is not None:
            if self._lost_reason is None:
                self._inlet.close_stream()
            else:
                with contextlib.suppress(*_TRANSPORT_ERRORS):
                    self._inlet.close_stream()
        self._connected = False
        self._inlet = None

    def start_stream(self, callback: MarkerEventSink, on_lost: LossSink | None = None) -> None:
        """Start pulling irregular LSL marker events on a background daemon thread."""
        if not self._connected or self._inlet is None:
            raise RuntimeError("Not connected")
        self._streaming = True
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._poll_loop, args=(callback, on_lost), daemon=True
        )
        self._thread.start()

    def stop_stream(self) -> None:
        """Signal the marker poll thread to stop and join it."""
        self._stop_event.set()
        if self._thread is not None:
            if self._thread is not threading.current_thread():
                self._thread.join(timeout=2.0)
            self._thread = None
        self._streaming = False

    def build_marker_event(
        self,
        sample: list[Any],
        remote_timestamp_s: float | None,
        *,
        arrival_mono_ns: int | None = None,
    ) -> EventFrame:
        """Construct one canonical :class:`EventFrame` for an LSL marker sample."""
        arrival_ns = time.monotonic_ns() if arrival_mono_ns is None else arrival_mono_ns
        self._sequence += 1
        fields = _sample_to_event_fields(sample)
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
        if (
            remote_timestamp_s is not None
            and math.isfinite(remote_timestamp_s)
            and self._clock_offset_s is not None
            and self._anchor_lsl_s is not None
            and self._anchor_mono_ns is not None
            and self._clock_uncertainty_ns is not None
        ):
            local_s = float(remote_timestamp_s) + self._clock_offset_s
            corrected_ns = max(
                0,
                self._anchor_mono_ns + int(round((local_s - self._anchor_lsl_s) * 1e9)),
            )
            time_point = TimePoint(
                schema="fluctara.scientific-time.v1",
                role=TimeRole.EXPERIMENT_CORRECTED,
                origin=TimeOrigin.CORRECTED_ESTIMATE,
                domain_id="host.monotonic",
                epoch_id=self._epoch_id,
                ticks=corrected_ns,
                sequence=self._sequence,
                uncertainty_ns=self._clock_uncertainty_ns,
            )
            extensions.update(
                {
                    "source_timestamp_ns": corrected_ns,
                    "clock_drift_ns": corrected_ns - arrival_ns,
                    "lsl_remote_timestamp_s": float(remote_timestamp_s),
                    "lsl_time_correction_s": self._clock_offset_s,
                    "lsl_clock_uncertainty_ns": self._clock_uncertainty_ns,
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
                uncertainty_ns=_MIN_CLOCK_UNCERTAINTY_NS,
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
        self._streaming = False
        if on_lost is not None:
            on_lost(reason)

    def _poll_loop(self, callback: MarkerEventSink, on_lost: LossSink | None) -> None:
        """Poll irregular marker samples without stalling on quiet intervals."""
        inlet = self._inlet
        assert inlet is not None
        while not self._stop_event.is_set():
            try:
                now = time.monotonic()
                if now - self._last_clock_sync_mono >= self._time_correction_interval_s:
                    self._refresh_time_correction(inlet, timeout_s=0.1)
                chunk, timestamps = inlet.pull_chunk(timeout=0.0)
            except _TRANSPORT_ERRORS:
                self._mark_lost(STREAM_LOST_TRANSPORT_ERROR, on_lost)
                return
            for idx, sample in enumerate(chunk):
                if not sample:
                    continue
                remote_ts = float(timestamps[idx]) if idx < len(timestamps) else None
                self._events_received += 1
                callback(self.build_marker_event(list(sample), remote_ts))
            self._stop_event.wait(_POLL_INTERVAL_S)
