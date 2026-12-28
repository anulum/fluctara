# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Device Bench Capture Recorder
"""Record one device session into a sealed :class:`DeviceSessionCapture`.

The recorder collects transport payloads, the decoded-content digest of each
frame the live adapter built from them, and connection lifecycle events, all on
the host monotonic clock relative to the capture start. Adapter hooks call it
from their polling thread, so every method is guarded by one lock.
"""

from __future__ import annotations

import base64
import math
import threading
from collections.abc import Callable
from typing import Any

import numpy as np

from fluctara.contracts.device_bench import (
    DEVICE_SESSION_CAPTURE_SCHEMA_V1,
    ZERO_DIGEST,
    BenchTarget,
    CaptureAuthority,
    CapturedPacket,
    DeviceSessionCapture,
    EvidenceTier,
    LifecycleEvent,
    LifecycleKind,
    LslStreamCapture,
    PayloadEncoding,
    device_session_capture_digest,
)
from fluctara.contracts.frames import SignalFrame
from fluctara.devices.bench.lsl_codec import encode_lsl_chunk_payload
from fluctara.devices.bench.replay import BRAINFLOW_CHANNEL_PREFIX, decoded_content_digest
from fluctara.devices.neuro.brainflow_adapter import ChunkSink
from fluctara.devices.neuro.lsl_frames import LslChunkClockState, LslChunkSink


class CaptureRecorder:
    """Accumulate one session's packets, frame digests and lifecycle events."""

    def __init__(self, *, payload_encoding: PayloadEncoding, start_ns: int) -> None:
        """Start an empty recording at ``start_ns``.

        Parameters
        ----------
        payload_encoding : PayloadEncoding
            Encoding of every payload this recorder receives.
        start_ns : int
            Host monotonic time of the capture start, in nanoseconds; every recorded
            time is relative to it.
        """
        self._encoding = payload_encoding
        self._start_ns = start_ns
        self._lock = threading.Lock()
        self._packets: list[CapturedPacket] = []
        self._frame_digests: list[str] = []
        self._lifecycle: list[LifecycleEvent] = []

    def add_packet(
        self,
        *,
        channel: str,
        payload: bytes,
        arrival_ns: int,
        device_counter: int | None = None,
        decoded_frame: SignalFrame | None = None,
    ) -> None:
        """Record one transport payload as the next packet.

        Parameters
        ----------
        channel : str
            Transport channel identifier.
        payload : bytes
            The payload exactly as received.
        arrival_ns : int
            Host monotonic arrival time in nanoseconds.
        device_counter : int | None
            The device's own counter for the payload, when its protocol has one.
        decoded_frame : SignalFrame | None
            When supplied, commit its decoded digest with the packet under the same lock.

        Notes
        -----
        ``ValueError`` — When the arrival precedes the capture start.
        """
        relative = self._relative(arrival_ns)
        digest = decoded_content_digest(decoded_frame) if decoded_frame is not None else None
        with self._lock:
            self._packets.append(
                CapturedPacket(
                    index=len(self._packets),
                    host_receive_ns=relative,
                    channel=channel,
                    payload_b64=base64.b64encode(payload).decode("ascii"),
                    device_counter=device_counter,
                )
            )
            if digest is not None:
                self._frame_digests.append(digest)

    def add_frame(self, frame: SignalFrame) -> None:
        """Record the decoded-content digest of the next frame the adapter built.

        Parameters
        ----------
        frame : SignalFrame
            The frame the live adapter delivered.
        """
        digest = decoded_content_digest(frame)
        with self._lock:
            self._frame_digests.append(digest)

    def lsl_recording_sinks(
        self, *, channel: str
    ) -> tuple[Callable[[SignalFrame], None], LslChunkSink]:
        """Pair each LSL frame with the raw chunk that produced it.

        A single inlet calls the raw hook first and the frame hook second on
        the same worker. Stopping the subscription between them can cancel
        the frame. Defer writing the packet until the frame arrives so a
        sealed recording cannot include a packet without its digest.

        Parameters
        ----------
        channel : str
            Packet channel identifier for this subscription.

        Returns
        -------
        tuple[Callable[[SignalFrame], None], LslChunkSink]
            Frame callback and raw chunk hook for one LSL subscription.
        """
        pending: tuple[list[list[float]], list[float], LslChunkClockState | None, int] | None = None

        def receive_chunk(
            raw: list[list[float]],
            timestamps: list[float],
            clock: LslChunkClockState | None,
            arrival_ns: int,
        ) -> None:
            """Keep the raw chunk until the frame made from it arrives."""
            nonlocal pending
            pending = raw, timestamps, clock, arrival_ns

        def receive_frame(frame: SignalFrame) -> None:
            """Record the kept chunk together with its frame."""
            nonlocal pending
            assert pending is not None
            raw, timestamps, clock, arrival_ns = pending
            pending = None
            self.add_packet(
                channel=channel,
                payload=encode_lsl_chunk_payload(raw, timestamps, clock, start_ns=self._start_ns),
                arrival_ns=arrival_ns,
                decoded_frame=frame,
            )

        return receive_frame, receive_chunk

    def add_lifecycle(self, kind: LifecycleKind, *, arrival_ns: int) -> None:
        """Record one connection lifecycle event.

        Parameters
        ----------
        kind : LifecycleKind
            The event.
        arrival_ns : int
            Host monotonic time of the event in nanoseconds.

        Notes
        -----
        ``ValueError`` — When the event precedes the capture start.
        """
        relative = self._relative(arrival_ns)
        with self._lock:
            self._lifecycle.append(LifecycleEvent(event=kind, host_receive_ns=relative))

    def seal(
        self,
        *,
        capture_id: str,
        target: BenchTarget,
        tier: EvidenceTier,
        authority: CaptureAuthority,
        procedure_id: str,
        procedure_version: int,
        started_at_utc_us: int,
        host_clock_domain: str = "host.monotonic",
        raw_custody_ref: str | None = None,
        lsl_stream: LslStreamCapture | None = None,
    ) -> DeviceSessionCapture:
        """Return the recording as a validated capture sealed by its digest.

        Parameters
        ----------
        capture_id : str
            Capture identity and context; see :class:`DeviceSessionCapture`.
        target : BenchTarget
            Capture identity and context; see :class:`DeviceSessionCapture`.
        tier : EvidenceTier
            Capture identity and context; see :class:`DeviceSessionCapture`.
        authority : CaptureAuthority
            Capture identity and context; see :class:`DeviceSessionCapture`.
        procedure_id : str
            Capture identity and context; see :class:`DeviceSessionCapture`.
        procedure_version : int
            Capture identity and context; see :class:`DeviceSessionCapture`.
        started_at_utc_us : int
            Capture start in UTC microseconds since the Unix epoch.
        host_clock_domain : str
            Host clock domain identifier.
        raw_custody_ref : str | None
            Private custody reference, required for on-body evidence.
        lsl_stream : LslStreamCapture | None
            Recorded LSL stream identity; required when ``payload_encoding`` is
            ``lsl_chunk_f64le`` and refused otherwise.

        Returns
        -------
        DeviceSessionCapture
            The sealed capture.

        Notes
        -----
        ``pydantic.ValidationError`` — When the recording does not form a valid capture,
        for example with no packets.
        """
        with self._lock:
            fields: dict[str, Any] = {
                "schema": DEVICE_SESSION_CAPTURE_SCHEMA_V1,
                "capture_id": capture_id,
                "target": target,
                "tier": tier,
                "authority": authority,
                "raw_custody_ref": raw_custody_ref,
                "procedure_id": procedure_id,
                "procedure_version": procedure_version,
                "started_at_utc_us": started_at_utc_us,
                "host_clock_domain": host_clock_domain,
                "payload_encoding": self._encoding,
                "lsl_stream": lsl_stream,
                "packets": tuple(self._packets),
                "lifecycle": tuple(self._lifecycle),
                "decoded_frame_sha256": tuple(self._frame_digests),
            }
        construct_fields = {key: value for key, value in fields.items() if key != "schema"}
        unsealed = DeviceSessionCapture.model_construct(
            schema_id=DEVICE_SESSION_CAPTURE_SCHEMA_V1,
            capture_sha256=ZERO_DIGEST,
            **construct_fields,
        )
        fields["capture_sha256"] = device_session_capture_digest(unsealed)
        return DeviceSessionCapture.model_validate(fields)

    def _relative(self, arrival_ns: int) -> int:
        """Return nanoseconds since capture start and reject earlier arrivals."""
        if arrival_ns < self._start_ns:
            raise ValueError("arrival is before the capture started")
        return arrival_ns - self._start_ns


def brainflow_chunk_sink(recorder: CaptureRecorder, *, counter_row: int | None) -> ChunkSink:
    """Return a BrainFlow ``on_chunk`` hook that records each block as one packet.

    Parameters
    ----------
    recorder : CaptureRecorder
        A recorder for ``brainflow_rows_f64le`` payloads.
    counter_row : int | None
        Row index of the board's package counter, from BrainFlow's descriptor;
        ``None`` when the board has none.

    Returns
    -------
    ChunkSink
        A callable for :meth:`BrainFlowAdapter.start_stream`'s ``on_chunk``.
    """

    def sink(preset_label: str, data: Any, arrival_ns: int) -> None:
        """Record a little-endian sample block with the device counter when available."""
        block = np.asarray(data, dtype="<f8")
        counter: int | None = None
        if counter_row is not None and counter_row < block.shape[0]:
            first = float(block[counter_row][0])
            counter = int(first) if math.isfinite(first) and first >= 0 else None
        recorder.add_packet(
            channel=f"{BRAINFLOW_CHANNEL_PREFIX}{preset_label}",
            payload=block.tobytes(order="C"),
            arrival_ns=arrival_ns,
            device_counter=counter,
        )

    return sink


def lsl_chunk_sink(
    recorder: CaptureRecorder,
    *,
    channel: str,
    start_ns: int,
) -> LslChunkSink:
    """Return an LSL ``on_chunk`` hook that encodes each chunk as ``lsl_chunk_f64le``.

    Parameters
    ----------
    recorder : CaptureRecorder
        A recorder for ``lsl_chunk_f64le`` payloads.
    channel : str
        Packet channel identifier (e.g. ``"lsl:eeg"``).
    start_ns : int
        Capture start timestamp on ``time.monotonic_ns()`` used to express each
        chunk's clock-correction anchor relative to capture start.

    Returns
    -------
    LslChunkSink
        A callable suitable for :meth:`LslAdapter.start_stream`'s ``on_chunk``.
    """

    def sink(
        raw_channel_major: list[list[float]],
        timestamps: list[float],
        clock_state: LslChunkClockState | None,
        arrival_ns: int,
    ) -> None:
        """Encode and record an LSL chunk with its timestamps and clock state."""
        payload = encode_lsl_chunk_payload(
            raw_channel_major,
            timestamps,
            clock_state,
            start_ns=start_ns,
        )
        recorder.add_packet(
            channel=channel,
            payload=payload,
            arrival_ns=arrival_ns,
            device_counter=None,
        )

    return sink
