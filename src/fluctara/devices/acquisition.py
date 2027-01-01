# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Acquisition provenance and continuity assessment
"""Read-only assessment of canonical sensor frames before physiological inference.

An ordered frame is not proof of a measured device, calibrated sensor, consent,
clinical validity or safe closed-loop output. In particular, host receive time
and simulation time are never relabelled as physical acquisition time.
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field, ValidationError

from fluctara.contracts.frames import (
    AuthorizationReference,
    ChannelDescriptor,
    MissingSpan,
    PrivacyClass,
    QualityAnnotation,
    SignalFrame,
    TimeOrigin,
    TimePoint,
    TimeRole,
)
from fluctara.devices.frames import invalid_channels


class AcquisitionState(StrEnum):
    """One frame's continuity/quality outcome, never a physiological state."""

    CONTIGUOUS = "contiguous"
    NEW_EPOCH = "new_epoch"
    EXPLICIT_MISSING = "explicit_missing"
    SEQUENCE_GAP = "sequence_gap"
    DUPLICATE = "duplicate"
    DUPLICATE_CONFLICT = "duplicate_conflict"
    OUT_OF_ORDER = "out_of_order"
    CLOCK_REGRESSION = "clock_regression"
    UNSEQUENCED = "unsequenced"
    INVALID_QUALITY = "invalid_quality"
    INVALID_FRAME = "invalid_frame"


class ArrivalObservation(BaseModel):
    """Host receipt observation with unknown uncertainty unless measured separately."""

    clock_domain: Literal["host.monotonic"] = "host.monotonic"
    epoch_id: str = Field(min_length=1, max_length=128)
    ticks_ns: int = Field(ge=0, le=2**64 - 1)
    uncertainty_ns: int | None = Field(default=None, ge=0)


class AcquisitionObservation(BaseModel):
    """Bounded, value-free provenance/quality sidecar for a signal frame.

    ``source_time`` retains the producer's declared timeline. Only an actual
    device-measured time point may populate ``acquisition_time``. An absent
    retention reference does not confer storage permission.
    """

    schema_version: Literal["fluctara.acquisition-observation.v1"] = Field(alias="schema")
    state: AcquisitionState
    continuity_ok: bool
    frame_id: str | None
    stream_id: str | None
    source_id: str | None
    source_kind: str | None
    source_simulated: bool | None
    source_time: TimePoint | None
    acquisition_time: TimePoint | None
    arrival_time: ArrivalObservation
    sequence: int | None
    sample_count: int | None
    channels: tuple[ChannelDescriptor, ...]
    missing: tuple[MissingSpan, ...]
    quality: tuple[QualityAnnotation, ...]
    privacy_class: PrivacyClass | None
    authorization_refs: tuple[AuthorizationReference, ...]
    calibration_refs: tuple[str, ...]
    retention_policy_ref: str | None


@dataclass(frozen=True)
class _Cursor:
    """Track the epoch, sequence, ticks and digest of the reference frame."""

    epoch_id: str
    sequence: int
    ticks: int
    digest: str


class AcquisitionMonitor:
    """Track bounded per-stream ordering without changing samples or actuation."""

    def __init__(self, *, max_streams: int = 128) -> None:
        """Track up to ``max_streams`` streams (1–1024, else ``ValueError``), 16 epochs each.

        A device starts a new epoch each time it is paired. The seventeenth epoch of a stream
        replaces the oldest one, so a device can be paired as often as a person wants.

        Parameters
        ----------
        max_streams : int
            Maximum number of distinct stream keys retained. A new key beyond this
            limit is refused; existing keys continue to be assessed.

        Raises
        ------
        ValueError
            The stream limit is outside the range from 1 to 1024.
        """
        if not 1 <= max_streams <= 1024:
            raise ValueError("max_streams must be between 1 and 1024")
        self._max_streams = max_streams
        self._max_epochs_per_stream = 16
        self._cursors: dict[str, _Cursor] = {}
        self._seen_epochs: dict[str, dict[str, None]] = {}

    def observe(
        self,
        frame: object,
        *,
        stream_key: str,
        arrival_ns: int,
        arrival_epoch_id: str,
        retention_policy_ref: str | None,
        spare_channels: frozenset[int] = frozenset(),
    ) -> AcquisitionObservation:
        """Classify a canonical frame and retain only a bounded ordering cursor.

        Invalid values are returned as ``invalid_frame`` without samples or a
        mutation of the prior cursor. Duplicate/reordered frames likewise do
        not advance it. ``arrival_ns`` is a host monotonic observation, not a
        device timestamp; its uncertainty remains unknown.

        ``spare_channels`` are the indices of channels that the caller does without. An invalid
        mark on one of them does not make the frame ``invalid_quality``, unless every channel
        of the frame is invalid. The mark stays in the observation's ``quality``.
        """
        if not stream_key or len(stream_key) > 128:
            raise ValueError("stream_key must contain 1 to 128 characters")
        if retention_policy_ref is not None and (
            not retention_policy_ref or len(retention_policy_ref) > 128
        ):
            raise ValueError("retention_policy_ref must contain 1 to 128 characters")
        arrival = ArrivalObservation(epoch_id=arrival_epoch_id, ticks_ns=arrival_ns)
        if stream_key not in self._cursors and len(self._cursors) >= self._max_streams:
            raise ValueError("acquisition monitor stream capacity exhausted")

        try:
            if isinstance(frame, SignalFrame):
                parsed = SignalFrame.model_validate(frame.model_dump(mode="json", by_alias=True))
            else:
                parsed = SignalFrame.model_validate(frame)
        except ValidationError, TypeError, ValueError:
            return self._observation(
                state=AcquisitionState.INVALID_FRAME,
                frame=None,
                arrival=arrival,
                retention_policy_ref=retention_policy_ref,
            )

        cursor = self._cursors.get(stream_key)
        sequence = parsed.time.sequence
        digest = hashlib.sha256(parsed.model_dump_json(by_alias=True).encode("utf-8")).hexdigest()
        state = self._classify(
            parsed, cursor, self._seen_epochs.get(stream_key, {}), digest, spare_channels
        )
        if (
            state
            in {
                AcquisitionState.CONTIGUOUS,
                AcquisitionState.NEW_EPOCH,
                AcquisitionState.EXPLICIT_MISSING,
                AcquisitionState.SEQUENCE_GAP,
                AcquisitionState.INVALID_QUALITY,
            }
            and sequence is not None
        ):
            seen_epochs = self._seen_epochs.setdefault(stream_key, {})
            if (
                parsed.time.epoch_id not in seen_epochs
                and len(seen_epochs) >= self._max_epochs_per_stream
            ):
                del seen_epochs[next(iter(seen_epochs))]
            self._cursors[stream_key] = _Cursor(
                parsed.time.epoch_id, sequence, parsed.time.ticks, digest
            )
            seen_epochs[parsed.time.epoch_id] = None
        return self._observation(
            state=state,
            frame=parsed,
            arrival=arrival,
            retention_policy_ref=retention_policy_ref,
        )

    @staticmethod
    def _classify(
        frame: SignalFrame,
        cursor: _Cursor | None,
        seen_epochs: dict[str, None],
        digest: str,
        spare_channels: frozenset[int],
    ) -> AcquisitionState:
        """Classify frame continuity against the cursor and previously observed epochs."""
        sequence = frame.time.sequence
        if sequence is None:
            return AcquisitionState.UNSEQUENCED
        if cursor is not None:
            if frame.time.epoch_id != cursor.epoch_id:
                if frame.time.epoch_id in seen_epochs:
                    return AcquisitionState.OUT_OF_ORDER
                return AcquisitionState.NEW_EPOCH
            if sequence == cursor.sequence:
                return (
                    AcquisitionState.DUPLICATE
                    if digest == cursor.digest
                    else AcquisitionState.DUPLICATE_CONFLICT
                )
            if sequence < cursor.sequence:
                return AcquisitionState.OUT_OF_ORDER
            if frame.time.ticks <= cursor.ticks:
                return AcquisitionState.CLOCK_REGRESSION
            if sequence > cursor.sequence + 1:
                return AcquisitionState.SEQUENCE_GAP
        invalid = invalid_channels(frame)
        if invalid and (len(invalid) == len(frame.channels) or not invalid <= spare_channels):
            return AcquisitionState.INVALID_QUALITY
        if frame.missing:
            return AcquisitionState.EXPLICIT_MISSING
        return AcquisitionState.CONTIGUOUS

    @staticmethod
    def _observation(
        *,
        state: AcquisitionState,
        frame: SignalFrame | None,
        arrival: ArrivalObservation,
        retention_policy_ref: str | None,
    ) -> AcquisitionObservation:
        """Build an acquisition observation with timing, provenance and retention information."""
        source_time = frame.time if frame is not None else None
        acquisition_time = (
            source_time
            if source_time is not None
            and source_time.role is TimeRole.SOURCE_DEVICE
            and source_time.origin is TimeOrigin.DEVICE_MEASURED
            else None
        )
        return AcquisitionObservation(
            schema="fluctara.acquisition-observation.v1",
            state=state,
            continuity_ok=state is AcquisitionState.CONTIGUOUS,
            frame_id=frame.frame_id if frame is not None else None,
            stream_id=frame.stream_id if frame is not None else None,
            source_id=frame.source.source_id if frame is not None else None,
            source_kind=frame.source.source_kind if frame is not None else None,
            source_simulated=frame.source.simulated if frame is not None else None,
            source_time=source_time,
            acquisition_time=acquisition_time,
            arrival_time=arrival,
            sequence=source_time.sequence if source_time is not None else None,
            sample_count=frame.sample_count if frame is not None else None,
            channels=tuple(frame.channels) if frame is not None else (),
            missing=tuple(frame.missing) if frame is not None else (),
            quality=tuple(frame.quality) if frame is not None else (),
            privacy_class=frame.privacy_class if frame is not None else None,
            authorization_refs=tuple(frame.authorization_refs) if frame is not None else (),
            calibration_refs=tuple(frame.calibration_refs) if frame is not None else (),
            retention_policy_ref=retention_policy_ref,
        )


__all__ = ["AcquisitionMonitor", "AcquisitionObservation", "AcquisitionState", "ArrivalObservation"]
