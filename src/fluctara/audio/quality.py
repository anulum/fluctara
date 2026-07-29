# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
"""Objective PCM and seam measurements for the Audio Quality Kernel.

The values here are engineering observations, not audibility thresholds.
ITU-R BS.1116-style controlled listening is required for an inaudibility claim;
ITU-R BS.1770 true peak also requires an oversampled algorithm not implemented
by this CI-sized seam oracle.
"""

from __future__ import annotations

import struct
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]


@dataclass(frozen=True)
class ChannelObservation:
    """Whole-channel sample-domain facts."""

    label: str
    dc_offset: float
    rms: float
    sample_peak: float
    full_scale_samples: int


@dataclass(frozen=True)
class SeamObservation:
    """Facts local to one boundary in one channel."""

    boundary_frame: int
    sample_jump: float
    slope_jump: float
    jump_over_derivative_rms: float
    high_band_fraction: float
    edge_rms: float
    shoulder_rms: float
    edge_to_shoulder_rms: float


def _rms(values: FloatArray) -> float:
    return float(np.sqrt(np.mean(np.square(values)))) if values.size else 0.0


def observe_channel(samples: FloatArray, label: str) -> ChannelObservation:
    """Measure a decoded channel without assigning perceptual meaning."""
    if samples.ndim != 1:
        raise ValueError("channel must be a one-dimensional sample array")
    return ChannelObservation(
        label=label,
        dc_offset=float(np.mean(samples)) if samples.size else 0.0,
        rms=_rms(samples),
        sample_peak=float(np.max(np.abs(samples))) if samples.size else 0.0,
        full_scale_samples=int(np.count_nonzero(np.abs(samples) >= 1.0)),
    )


def observe_seam(
    samples: FloatArray,
    boundary: int,
    sample_rate: int,
    *,
    context_ms: float = 20.0,
    high_band_hz: float = 2_000.0,
) -> SeamObservation:
    """Measure sample, slope, and local spectral energy at one boundary."""
    if samples.ndim != 1 or boundary < 2 or boundary >= samples.size - 1:
        raise ValueError("boundary must leave two prior and one following sample")
    if sample_rate <= 0 or context_ms <= 0.0:
        raise ValueError("sample_rate and context_ms must be positive")

    jump = float(samples[boundary] - samples[boundary - 1])
    incoming_slope = float(samples[boundary + 1] - samples[boundary])
    outgoing_slope = float(samples[boundary - 1] - samples[boundary - 2])
    slope_jump = incoming_slope - outgoing_slope

    radius = max(4, int(round(context_ms * sample_rate / 1_000.0)))
    local = samples[max(0, boundary - radius) : min(samples.size, boundary + radius)]
    derivative_rms = _rms(np.diff(local))

    centred = local - np.mean(local)
    windowed = centred * np.hanning(centred.size)
    power = np.square(np.abs(np.fft.rfft(windowed)))
    frequencies = np.fft.rfftfreq(windowed.size, 1.0 / sample_rate)
    total_power = float(np.sum(power))
    high_fraction = (
        float(np.sum(power[frequencies >= high_band_hz]) / total_power)
        if total_power > 0.0
        else 0.0
    )
    edge_radius = max(2, int(round(0.005 * sample_rate)))
    edge = samples[max(0, boundary - edge_radius) : min(samples.size, boundary + edge_radius)]
    shoulder = np.concatenate(
        [
            samples[max(0, boundary - 3 * edge_radius) : max(0, boundary - 2 * edge_radius)],
            samples[
                min(samples.size, boundary + 2 * edge_radius) : min(
                    samples.size, boundary + 3 * edge_radius
                )
            ],
        ]
    )
    edge_rms = _rms(edge)
    shoulder_rms = _rms(shoulder)
    return SeamObservation(
        boundary_frame=boundary,
        sample_jump=jump,
        slope_jump=slope_jump,
        jump_over_derivative_rms=abs(jump) / max(derivative_rms, 1.0e-15),
        high_band_fraction=high_fraction,
        edge_rms=edge_rms,
        shoulder_rms=shoulder_rms,
        edge_to_shoulder_rms=edge_rms / max(shoulder_rms, 1.0e-15),
    )


def cycle_alignment_error(frequencies_hz: Sequence[float], frames: int, sample_rate: int) -> float:
    """Return the largest fractional-cycle loop error for declared tones."""
    if frames < 0 or sample_rate <= 0:
        raise ValueError("frames must be non-negative and sample_rate positive")
    duration_s = frames / sample_rate
    return max(
        (
            abs(frequency * duration_s - round(frequency * duration_s))
            for frequency in frequencies_hz
        ),
        default=0.0,
    )


def _riff_payload(wav_bytes: bytes) -> tuple[int, int, int, int, bytes]:
    if len(wav_bytes) < 44 or wav_bytes[:4] != b"RIFF" or wav_bytes[8:12] != b"WAVE":
        raise ValueError("not a RIFF/WAVE file")
    offset = 12
    fmt: tuple[int, int, int, int] | None = None
    data: bytes | None = None
    while offset + 8 <= len(wav_bytes):
        chunk_id = wav_bytes[offset : offset + 4]
        size = struct.unpack_from("<I", wav_bytes, offset + 4)[0]
        payload = wav_bytes[offset + 8 : offset + 8 + size]
        if len(payload) != size:
            raise ValueError("truncated WAVE chunk")
        if chunk_id == b"fmt " and size >= 16:
            audio_format, channels, sample_rate = struct.unpack_from("<HHI", payload)
            bits = struct.unpack_from("<H", payload, 14)[0]
            fmt = (audio_format, channels, sample_rate, bits)
        elif chunk_id == b"data":
            data = payload
        offset += 8 + size + (size & 1)
    if fmt is None or data is None:
        raise ValueError("WAVE requires fmt and data chunks")
    audio_format, channels, sample_rate, bit_depth = fmt
    return audio_format, channels, sample_rate, bit_depth, data


def decode_wav(wav_bytes: bytes) -> tuple[FloatArray, dict[str, int]]:
    """Decode FLUCTARA's PCM16/PCM24/IEEE-float32 WAVE output."""
    audio_format, channels, sample_rate, bit_depth, payload = _riff_payload(wav_bytes)
    if channels <= 0:
        raise ValueError("channel count must be positive")
    if (audio_format, bit_depth) == (1, 16):
        flat = np.frombuffer(payload, dtype="<i2").astype(np.float64) / 32768.0
    elif (audio_format, bit_depth) == (1, 24):
        raw = np.frombuffer(payload, dtype=np.uint8)
        if raw.size % 3:
            raise ValueError("misaligned PCM24 payload")
        triples = raw.reshape(-1, 3).astype(np.int32)
        values = triples[:, 0] | triples[:, 1] << 8 | triples[:, 2] << 16
        values = np.where(values & 0x800000, values - 0x1000000, values)
        flat = values.astype(np.float64) / 8388608.0
    elif (audio_format, bit_depth) == (3, 32):
        flat = np.frombuffer(payload, dtype="<f4").astype(np.float64)
    else:
        raise ValueError(f"unsupported WAVE format={audio_format} bit_depth={bit_depth}")
    if flat.size % channels:
        raise ValueError("sample payload is not aligned to channel count")
    return flat.reshape(-1, channels), {
        "audio_format": audio_format,
        "channels": channels,
        "sample_rate": sample_rate,
        "bit_depth": bit_depth,
    }


def inspect_wav(
    wav_bytes: bytes,
    *,
    boundaries: Sequence[int] = (),
    channel_order: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Create a stable objective report for one rendered WAVE object."""
    samples, fmt = decode_wav(wav_bytes)
    if channel_order is not None:
        labels = list(channel_order)
    elif fmt["channels"] == 2:
        labels = ["left", "right"]
    else:
        labels = [f"channel_{index}" for index in range(fmt["channels"])]
    if len(labels) != fmt["channels"] or len(set(labels)) != len(labels):
        raise ValueError("channel_order must contain one unique label per channel")
    reports = [observe_channel(samples[:, index], label) for index, label in enumerate(labels)]
    seam_reports = []
    for boundary in boundaries:
        seam_reports.append(
            {
                "boundary_frame": boundary,
                "channels": [
                    asdict(observe_seam(samples[:, index], boundary, fmt["sample_rate"]))
                    for index in range(fmt["channels"])
                ],
            }
        )
    frames = int(samples.shape[0])
    return {
        "schema_version": "fluctara.audio-quality-report.v1",
        "authority": "objective sample-domain diagnostic; not an audibility or efficacy claim",
        **fmt,
        "channel_order": labels,
        "frames": frames,
        "duration_s": frames / fmt["sample_rate"],
        "channels_observed": [asdict(report) for report in reports],
        "seams": seam_reports,
        "true_peak_dbtp": None,
        "true_peak_status": "not_implemented_requires_itu_r_bs_1770_5_oversampling",
    }
