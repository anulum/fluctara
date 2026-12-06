# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Binary Codec for LSL Bench Chunk Captures
"""Binary ``lsl_chunk_f64le`` packet layout and metadata helpers for bench replay.

Each captured LSL chunk packet encodes a fixed 48-byte little-endian header
``<III?3xddqq``:

- ``sample_count`` (``uint32``): samples per channel in this chunk (``>= 1``).
- ``channel_count`` (``uint32``): number of channels in this chunk (``>= 1``).
- ``timestamp_count`` (``uint32``): ``0`` or ``sample_count``.
- ``has_clock_sync`` (``bool``) plus 3 zero padding bytes.
- ``clock_offset_s`` (``float64``): ``inlet.time_correction()`` offset in seconds.
- ``anchor_lsl_s`` (``float64``): local ``pylsl.local_clock()`` anchor in seconds.
- ``relative_anchor_mono_ns`` (``int64``): ``anchor_mono_ns - capture_start_ns``.
- ``uncertainty_ns`` (``int64``): residual clock-sync uncertainty bound in ns.

Immediately following the header are ``timestamp_count`` little-endian
``float64`` remote LSL timestamps and ``channel_count * sample_count``
little-endian ``float64`` raw channel-major sample values (prior to applying
each channel's ``10**scale_exponent`` normalisation).
"""

from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from fractions import Fraction

import numpy as np

from fluctara.contracts.device_bench import LslCapturedChannel, LslStreamCapture
from fluctara.devices.neuro.lsl_frames import LslChunkClockState
from fluctara.devices.neuro.lsl_xml import LslChannelSpec, LslStreamMetadata

#: Channel prefix for packets in an ``lsl_chunk_f64le`` bench capture.
LSL_CHANNEL_PREFIX = "lsl:"
#: 48-byte little-endian header preceding timestamps and channel-major samples.
LSL_CHUNK_HEADER = struct.Struct("<III?3xddqq")
#: Deterministic positive base offset (1000 s) used during replay so relative
#: host-monotonic timestamps never clamp at zero.
REPLAY_HOST_BASE_NS = 1_000_000_000_000


@dataclass(frozen=True)
class DecodedLslChunk:
    """Decoded contents of one ``lsl_chunk_f64le`` captured packet."""

    raw_channel_major: list[list[float]]
    timestamps: list[float]
    has_clock_sync: bool
    clock_offset_s: float
    anchor_lsl_s: float
    relative_anchor_mono_ns: int
    uncertainty_ns: int

    def replay_clock_state(self) -> LslChunkClockState | None:
        """Build the replay :class:`LslChunkClockState` anchored at :data:`REPLAY_HOST_BASE_NS`."""
        if not self.has_clock_sync:
            return None
        return LslChunkClockState(
            offset_s=self.clock_offset_s,
            anchor_lsl_s=self.anchor_lsl_s,
            anchor_mono_ns=REPLAY_HOST_BASE_NS + self.relative_anchor_mono_ns,
            uncertainty_ns=self.uncertainty_ns,
        )


def encode_lsl_chunk_payload(
    raw_channel_major: list[list[float]],
    timestamps: list[float],
    clock_state: LslChunkClockState | None,
    *,
    start_ns: int,
) -> bytes:
    """Serialise one raw LSL chunk and its clock-correction state to ``lsl_chunk_f64le`` bytes."""
    if not raw_channel_major or not raw_channel_major[0]:
        raise ValueError("LSL chunk requires at least one channel and one sample")
    channel_count = len(raw_channel_major)
    sample_count = len(raw_channel_major[0])
    if any(len(channel) != sample_count for channel in raw_channel_major):
        raise ValueError("LSL chunk channels must share the same sample count")
    if timestamps and len(timestamps) != sample_count:
        raise ValueError("LSL chunk timestamp count must be 0 or match sample count")
    has_sync = clock_state is not None
    header = LSL_CHUNK_HEADER.pack(
        sample_count,
        channel_count,
        len(timestamps),
        has_sync,
        clock_state.offset_s if clock_state is not None else 0.0,
        clock_state.anchor_lsl_s if clock_state is not None else 0.0,
        clock_state.anchor_mono_ns - start_ns if clock_state is not None else 0,
        clock_state.uncertainty_ns if clock_state is not None else 0,
    )
    ts_bytes = np.asarray(timestamps, dtype="<f8").tobytes(order="C") if timestamps else b""
    sample_bytes = np.asarray(raw_channel_major, dtype="<f8").tobytes(order="C")
    return header + ts_bytes + sample_bytes


def decode_lsl_chunk_payload(payload: bytes) -> DecodedLslChunk:
    """Decode and strictly validate one ``lsl_chunk_f64le`` packet payload."""
    if len(payload) < LSL_CHUNK_HEADER.size:
        raise ValueError("lsl_chunk_f64le payload is shorter than the 48-byte header")
    (
        sample_count,
        channel_count,
        timestamp_count,
        has_clock_sync,
        clock_offset_s,
        anchor_lsl_s,
        relative_anchor_mono_ns,
        uncertainty_ns,
    ) = LSL_CHUNK_HEADER.unpack_from(payload, 0)
    if sample_count == 0 or channel_count == 0:
        raise ValueError("lsl_chunk_f64le chunk must contain at least one channel and sample")
    if timestamp_count not in (0, sample_count):
        raise ValueError("lsl_chunk_f64le timestamp_count must be 0 or equal sample_count")
    if has_clock_sync and (
        not math.isfinite(clock_offset_s) or not math.isfinite(anchor_lsl_s) or uncertainty_ns < 0
    ):
        raise ValueError("lsl_chunk_f64le clock-sync header contains invalid values")
    expected_bytes = LSL_CHUNK_HEADER.size + 8 * timestamp_count + 8 * channel_count * sample_count
    if len(payload) != expected_bytes:
        raise ValueError(
            f"lsl_chunk_f64le payload size {len(payload)} does not match header "
            f"expectation {expected_bytes}"
        )
    offset = LSL_CHUNK_HEADER.size
    ts_end = offset + 8 * timestamp_count
    timestamps = (
        np.frombuffer(payload, dtype="<f8", count=timestamp_count, offset=offset).tolist()
        if timestamp_count
        else []
    )
    matrix = np.frombuffer(
        payload, dtype="<f8", count=channel_count * sample_count, offset=ts_end
    ).reshape(channel_count, sample_count)
    return DecodedLslChunk(
        raw_channel_major=[[float(v) for v in row] for row in matrix.tolist()],
        timestamps=[float(v) for v in timestamps],
        has_clock_sync=has_clock_sync,
        clock_offset_s=clock_offset_s,
        anchor_lsl_s=anchor_lsl_s,
        relative_anchor_mono_ns=relative_anchor_mono_ns,
        uncertainty_ns=uncertainty_ns,
    )


def lsl_stream_capture_from_metadata(metadata: LslStreamMetadata) -> LslStreamCapture:
    """Convert resolved :class:`LslStreamMetadata` to a contract :class:`LslStreamCapture`."""
    rate = Fraction(metadata.nominal_srate).limit_denominator(1_000_000)
    if rate <= 0:
        raise ValueError("LSL bench captures require a positive nominal sample rate")
    return LslStreamCapture(
        name=metadata.name,
        source_id=metadata.source_id,
        stream_type=metadata.stream_type,
        rate_numerator_hz=rate.numerator,
        rate_denominator=rate.denominator,
        manufacturer=metadata.manufacturer,
        model=metadata.model,
        channels=tuple(
            LslCapturedChannel(
                channel_id=spec.channel_id,
                label=spec.label,
                measure_id=spec.measure_id,
                unit_ucum=spec.unit_ucum,
                scale_exponent=spec.scale_exponent,
                unit_warning_code=spec.unit_warning_code,
            )
            for spec in metadata.channels
        ),
    )


def channel_specs_from_capture(stream: LslStreamCapture) -> tuple[LslChannelSpec, ...]:
    """Rebuild :class:`LslChannelSpec` descriptors from a sealed :class:`LslStreamCapture`."""
    return tuple(
        LslChannelSpec(
            index=index,
            channel_id=channel.channel_id,
            label=channel.label,
            measure_id=channel.measure_id,
            unit_ucum=channel.unit_ucum,
            scale_exponent=channel.scale_exponent,
            unit_warning_code=channel.unit_warning_code,
        )
        for index, channel in enumerate(stream.channels)
    )
