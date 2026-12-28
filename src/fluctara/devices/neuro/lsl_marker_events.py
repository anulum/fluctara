# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — LSL marker event conversion
"""Build canonical events from LSL marker samples, metadata and clock measurements."""

from __future__ import annotations

import math
import threading
from collections.abc import Sequence
from typing import Any

from fluctara.contracts.frames import (
    MAX_EVENT_FIELDS,
    MAX_VECTOR_VALUES,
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
from fluctara.devices.neuro.lsl_clock import MIN_CLOCK_UNCERTAINTY_NS
from fluctara.devices.neuro.lsl_frames import LslChunkClockState
from fluctara.devices.neuro.lsl_xml import (
    LSL_XML_FALLBACK_QUALITY_CODE,
    LslStreamMetadata,
    sanitise_lsl_text,
)


class LslMarkerSampleError(ValueError):
    """One marker sample cannot be represented by the event field contract."""


def _scalar_marker(item: object) -> TypedValue:
    """Retain the wire type of a single marker channel."""
    if isinstance(item, str):
        return TypedValue(kind="text", value=sanitise_lsl_text(item, max_length=256) or "empty")
    if isinstance(item, bool):
        return TypedValue(kind="boolean", value=item)
    if isinstance(item, int):
        return TypedValue(kind="integer", value=item)
    if isinstance(item, float) and math.isfinite(item):
        return TypedValue(kind="number", value=item)
    raise LslMarkerSampleError("marker sample contains a non-finite or unsupported scalar value")


def _sample_to_event_fields(sample: Sequence[Any]) -> dict[str, TypedValue]:
    """Keep channel order and reject values that cannot fit a marker field."""
    if len(sample) == 1:
        return {"marker": _scalar_marker(sample[0])}
    if len(sample) > MAX_VECTOR_VALUES:
        raise LslMarkerSampleError("marker vector exceeds the event size limit")
    if any(isinstance(v, float) and not math.isfinite(v) for v in sample):
        raise LslMarkerSampleError("marker vector contains non-finite values")
    if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in sample):
        try:
            floats = [float(v) for v in sample]
        except OverflowError as exc:
            raise LslMarkerSampleError("numeric marker value out of range") from exc
        return {"values": TypedValue(kind="number_vector", value=floats)}
    if len(sample) > MAX_EVENT_FIELDS:
        raise LslMarkerSampleError("too many marker fields")
    fields: dict[str, TypedValue] = {}
    for idx, item in enumerate(sample):
        text = sanitise_lsl_text(str(item), max_length=256) or "empty"
        fields[f"ch{idx}"] = TypedValue(kind="text", value=text)
    return fields


class LslMarkerEventFactory:
    """Assign consecutive event numbers within one LSL marker clock epoch."""

    def __init__(self, metadata: LslStreamMetadata, *, epoch_id: str) -> None:
        """Bind the event source and reject negative or non-finite sample rates."""
        rate = metadata.nominal_srate
        if not (math.isfinite(rate) and rate >= 0.0):
            raise RuntimeError(f"LSL marker stream {metadata.name!r} has invalid nominal_srate")
        self._metadata = metadata
        self._epoch_id = epoch_id
        self._sequence = 0
        self._lock = threading.Lock()

    @property
    def metadata(self) -> LslStreamMetadata:
        """Return the stream header used by all events in this epoch."""
        return self._metadata

    @property
    def stream_id(self) -> str:
        """Return the stream identifier used in emitted events."""
        return f"lsl.markers:{self._metadata.name}"

    def build(
        self,
        sample: Sequence[Any],
        remote_timestamp_s: float | None,
        *,
        arrival_mono_ns: int,
        clock_state: LslChunkClockState | None = None,
    ) -> EventFrame:
        """Build a marker using the clock estimate that accompanied the sample.

        Parameters
        ----------
        sample : Sequence[Any]
            The marker channels from one LSL sample.
        remote_timestamp_s : float | None
            Source timestamp in seconds, if present.
        arrival_mono_ns : int
            Observed host arrival time in monotonic nanoseconds.
        clock_state : LslChunkClockState | None
            Clock measurement for this inlet and epoch, if available.

        Returns
        -------
        EventFrame
            A numbered event with corrected time or the observed host arrival.

        Raises
        ------
        LslMarkerSampleError
            When the marker cannot be represented by the event field contract.
        """
        if not sample:
            raise LslMarkerSampleError("empty marker sample")
        fields = _sample_to_event_fields(sample)
        with self._lock:
            event = self._event(
                fields, remote_timestamp_s, arrival_mono_ns, clock_state, self._sequence + 1
            )
            self._sequence += 1
            return event

    def _event(
        self,
        fields: dict[str, TypedValue],
        remote_timestamp_s: float | None,
        arrival_ns: int,
        clock: LslChunkClockState | None,
        sequence: int,
    ) -> EventFrame:
        """Validate the complete event before committing its sequence number."""
        quality: list[QualityAnnotation] = []
        if self._metadata.metadata_warning is not None:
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
                sequence=sequence,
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
                sequence=sequence,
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
            frame_id=f"{self._epoch_id}:{sequence}",
            stream_id=self.stream_id,
            source=SourceIdentity(
                source_id=self._metadata.source_id,
                source_kind=f"lsl.{self._metadata.stream_type.lower()}",
                simulated=False,
                manufacturer=self._metadata.manufacturer,
                model=self._metadata.model,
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
