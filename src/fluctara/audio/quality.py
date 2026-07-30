# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
"""Objective PCM and seam measurements for the Audio Quality Kernel.

The values here are engineering observations, not audibility thresholds.
ITU-R BS.1116-style controlled listening is required for an inaudibility claim.
The legacy v1 WAVE inspector keeps its original sample-domain contract; the v2
kernel adds K-weighted loudness and four-phase inter-sample peak analysis.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import math
import struct
from collections.abc import Sequence
from dataclasses import asdict, dataclass
from typing import Any

import numpy as np
import numpy.typing as npt

FloatArray = npt.NDArray[np.float64]

QUALITY_REPORT_SCHEMA = "fluctara.audio-quality-report.v2"
QUALITY_ALGORITHM = "fluctara-aqk-bs1770-5-v1"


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


@dataclass(frozen=True)
class QualityConfig:
    """Versioned, explicit-unit thresholds for one quality decision."""

    sample_rate_hz: int = 48_000
    silence_threshold_linear: float = 1.0e-8
    high_band_hz: float = 16_000.0
    spectral_window_frames: int = 2_048
    max_sample_peak_linear: float = 1.0
    max_true_peak_dbtp: float = -1.0
    max_abs_dc_linear: float = 0.01
    max_silence_fraction: float = 0.98
    max_seam_jump_linear: float = 0.05
    max_seam_jump_over_derivative_rms: float = 8.0
    min_integrated_lufs: float | None = None
    max_integrated_lufs: float | None = None
    polarity_warning_correlation: float = -0.98
    reject_polarity_warning: bool = True
    expected_audio_sha256: str | None = None

    def validate(self) -> None:
        """Reject ambiguous units and unusable thresholds before analysis."""
        if not 8_000 <= self.sample_rate_hz <= 384_000:
            raise ValueError("sample_rate_hz must be in 8000..=384000")
        if not 0.0 <= self.silence_threshold_linear < 1.0:
            raise ValueError("silence_threshold_linear must be in [0, 1)")
        if not 0.0 < self.high_band_hz < self.sample_rate_hz / 2:
            raise ValueError("high_band_hz must be positive and below Nyquist")
        if (
            self.spectral_window_frames < 64
            or self.spectral_window_frames & (self.spectral_window_frames - 1)
            or any(
                not math.isfinite(value)
                for value in (
                    self.max_sample_peak_linear,
                    self.max_true_peak_dbtp,
                    self.max_abs_dc_linear,
                    self.max_silence_fraction,
                    self.max_seam_jump_linear,
                    self.max_seam_jump_over_derivative_rms,
                    self.polarity_warning_correlation,
                )
            )
            or self.max_sample_peak_linear <= 0.0
            or self.max_abs_dc_linear < 0.0
            or not 0.0 <= self.max_silence_fraction <= 1.0
            or self.max_seam_jump_linear < 0.0
            or self.max_seam_jump_over_derivative_rms < 0.0
            or not -1.0 <= self.polarity_warning_correlation <= 0.0
        ):
            raise ValueError("invalid quality threshold or spectral window")
        if any(
            value is not None and not math.isfinite(value)
            for value in (self.min_integrated_lufs, self.max_integrated_lufs)
        ):
            raise ValueError("integrated loudness thresholds must be finite")
        if (
            self.min_integrated_lufs is not None
            and self.max_integrated_lufs is not None
            and self.min_integrated_lufs > self.max_integrated_lufs
        ):
            raise ValueError("min_integrated_lufs cannot exceed max_integrated_lufs")
        if self.expected_audio_sha256 is not None and (
            len(self.expected_audio_sha256) != 64
            or any(
                character not in "0123456789abcdef"
                for character in self.expected_audio_sha256
            )
        ):
            raise ValueError("expected_audio_sha256 must be 64 hexadecimal characters")


class AudioQualityViolation(RuntimeError):
    """Raised when a programme fails its versioned quality contract."""


_TRUE_PEAK_FIR = np.array(
    [
        [
            0.001708984375,
            0.010986328125,
            -0.0196533203125,
            0.033203125,
            -0.0594482421875,
            0.1373291015625,
            0.97216796875,
            -0.102294921875,
            0.047607421875,
            -0.026611328125,
            0.014892578125,
            -0.00830078125,
        ],
        [
            -0.0291748046875,
            0.029296875,
            -0.0517578125,
            0.089111328125,
            -0.16650390625,
            0.465087890625,
            0.77978515625,
            -0.2003173828125,
            0.1015625,
            -0.0582275390625,
            0.0330810546875,
            -0.0189208984375,
        ],
        [
            -0.0189208984375,
            0.0330810546875,
            -0.0582275390625,
            0.1015625,
            -0.2003173828125,
            0.77978515625,
            0.465087890625,
            -0.16650390625,
            0.089111328125,
            -0.0517578125,
            0.029296875,
            -0.0291748046875,
        ],
        [
            -0.00830078125,
            0.014892578125,
            -0.026611328125,
            0.047607421875,
            -0.102294921875,
            0.97216796875,
            0.1373291015625,
            -0.0594482421875,
            0.033203125,
            -0.0196533203125,
            0.010986328125,
            0.001708984375,
        ],
    ],
    dtype=np.float64,
)


def _biquad_coefficients(sample_rate: int, *, high_shelf: bool) -> tuple[float, ...]:
    if high_shelf:
        gain_db = 3.99984385397
        frequency_hz = 1_681.974450955533
        q = 0.7071752369554196
        amplitude = 10.0 ** (gain_db / 40.0)
        omega = 2.0 * math.pi * frequency_hz / sample_rate
        cosine = math.cos(omega)
        alpha = math.sin(omega) / (2.0 * q)
        root = 2.0 * math.sqrt(amplitude) * alpha
        a0 = (amplitude + 1.0) - (amplitude - 1.0) * cosine + root
        return (
            amplitude * ((amplitude + 1.0) + (amplitude - 1.0) * cosine + root) / a0,
            -2.0 * amplitude * ((amplitude - 1.0) + (amplitude + 1.0) * cosine) / a0,
            amplitude * ((amplitude + 1.0) + (amplitude - 1.0) * cosine - root) / a0,
            2.0 * ((amplitude - 1.0) - (amplitude + 1.0) * cosine) / a0,
            ((amplitude + 1.0) - (amplitude - 1.0) * cosine - root) / a0,
        )
    frequency_hz = 38.13547087602444
    q = 0.5003270373238773
    omega = 2.0 * math.pi * frequency_hz / sample_rate
    cosine = math.cos(omega)
    alpha = math.sin(omega) / (2.0 * q)
    a0 = 1.0 + alpha
    return (
        (1.0 + cosine) / (2.0 * a0),
        -(1.0 + cosine) / a0,
        (1.0 + cosine) / (2.0 * a0),
        -2.0 * cosine / a0,
        (1.0 - alpha) / a0,
    )


def _biquad(samples: FloatArray, coefficients: tuple[float, ...]) -> FloatArray:
    b0, b1, b2, a1, a2 = coefficients
    output = np.empty_like(samples)
    x1 = x2 = y1 = y2 = 0.0
    for index, x0 in enumerate(samples):
        y0 = b0 * x0 + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        output[index] = y0
        x2, x1, y2, y1 = x1, float(x0), y1, y0
    return output


def _integrated_loudness(samples: FloatArray, sample_rate: int) -> float | None:
    if samples.shape[1] > 2:
        return None
    block = max(1, round(0.4 * sample_rate))
    hop = max(1, round(0.1 * sample_rate))
    if samples.shape[0] < block:
        return None
    weighted = []
    for channel in samples.T:
        shelf = _biquad(channel, _biquad_coefficients(sample_rate, high_shelf=True))
        weighted.append(_biquad(shelf, _biquad_coefficients(sample_rate, high_shelf=False)))
    energies = []
    for start in range(0, samples.shape[0] - block + 1, hop):
        energy = sum(
            float(np.mean(np.square(channel[start : start + block]))) for channel in weighted
        )
        if energy > 0.0 and -0.691 + 10.0 * math.log10(energy) >= -70.0:
            energies.append(energy)
    if not energies:
        return None
    relative_gate = -0.691 + 10.0 * math.log10(float(np.mean(energies))) - 10.0
    gated = [
        energy
        for energy in energies
        if -0.691 + 10.0 * math.log10(energy) >= relative_gate
    ]
    return -0.691 + 10.0 * math.log10(float(np.mean(gated))) if gated else None


def _true_peak_linear(samples: FloatArray) -> float:
    peak = float(np.max(np.abs(samples))) if samples.size else 0.0
    for channel in samples.T:
        for phase in _TRUE_PEAK_FIR:
            peak = max(peak, float(np.max(np.abs(np.convolve(channel, phase)))))
    return peak


def _spectral_observation(samples: FloatArray, config: QualityConfig) -> dict[str, Any]:
    window_frames = config.spectral_window_frames
    mono = np.mean(samples, axis=1)
    starts = (
        range(0, mono.size - window_frames + 1, window_frames // 2)
        if mono.size >= window_frames
        else [0]
    )
    power = np.zeros(window_frames // 2 + 1, dtype=np.float64)
    windows = 0
    for start in starts:
        segment = np.zeros(window_frames, dtype=np.float64)
        available = mono[start : start + window_frames]
        segment[: available.size] = available
        spectrum = np.fft.rfft(segment * np.hanning(window_frames))
        power += np.square(np.abs(spectrum))
        windows += 1
    total = float(np.sum(power))
    frequencies = np.fft.rfftfreq(window_frames, 1.0 / config.sample_rate_hz)
    return {
        "centroid_hz": float(np.sum(frequencies * power) / total) if total > 0.0 else 0.0,
        "high_band_fraction": (
            float(np.sum(power[frequencies >= config.high_band_hz]) / total)
            if total > 0.0
            else 0.0
        ),
        "window_frames": window_frames,
        "windows_observed": windows,
    }


def _channel_pair(
    left: FloatArray,
    right: FloatArray,
    warning: float,
    *,
    left_index: int = 0,
    right_index: int = 1,
) -> dict[str, Any]:
    left_centred = left - np.mean(left)
    right_centred = right - np.mean(right)
    denominator = float(np.sqrt(np.sum(left_centred**2) * np.sum(right_centred**2)))
    correlation = (
        float(np.sum(left_centred * right_centred) / denominator) if denominator > 0.0 else 0.0
    )
    mid_power = float(np.sum(np.square((left + right) * 0.5)))
    side_power = float(np.sum(np.square((left - right) * 0.5)))
    return {
        "left_index": left_index,
        "right_index": right_index,
        "correlation": correlation,
        "mid_to_side_power_ratio": mid_power / max(side_power, 1.0e-30),
        "polarity_warning": correlation <= warning,
    }


def _digest_json(value: Any) -> str:
    def canonicalize(item: Any) -> Any:
        if isinstance(item, float):
            if not math.isfinite(item):
                raise ValueError("receipt values must be finite")
            return f"{item:.9f}"
        if isinstance(item, list):
            return [canonicalize(value) for value in item]
        if isinstance(item, dict):
            return {key: canonicalize(value) for key, value in item.items()}
        return item

    encoded = json.dumps(
        canonicalize(value), sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode()
    return hashlib.sha256(encoded).hexdigest()


def _configuration_digest(config: QualityConfig) -> str:
    hasher = hashlib.sha256()
    hasher.update(QUALITY_ALGORITHM.encode())
    hasher.update(struct.pack("<I", config.sample_rate_hz))
    for value in (
        config.silence_threshold_linear,
        config.high_band_hz,
        config.max_sample_peak_linear,
        config.max_true_peak_dbtp,
        config.max_abs_dc_linear,
        config.max_silence_fraction,
        config.max_seam_jump_linear,
        config.max_seam_jump_over_derivative_rms,
        config.polarity_warning_correlation,
    ):
        hasher.update(struct.pack("<d", value))
    # The cross-runtime configuration contract fixes this field to unsigned 64-bit.
    hasher.update(struct.pack("<Q", config.spectral_window_frames))
    for optional_value in (config.min_integrated_lufs, config.max_integrated_lufs):
        hasher.update(
            b"\x00"
            if optional_value is None
            else b"\x01" + struct.pack("<d", optional_value)
        )
    hasher.update(b"\x01" if config.reject_polarity_warning else b"\x00")
    expected = config.expected_audio_sha256
    hasher.update(b"\x00" if expected is None else b"\x01" + expected.encode())
    return hasher.hexdigest()


def analyze_pcm(
    samples: FloatArray,
    config: QualityConfig,
    *,
    boundaries: Sequence[int] = (),
) -> dict[str, Any]:
    """Analyze frame-major PCM and return a hash-bound fail-closed report."""
    config.validate()
    samples = np.asarray(samples, dtype=np.float64)
    if samples.ndim != 2 or not samples.shape[0] or not samples.shape[1]:
        raise ValueError("samples must be a non-empty frame-by-channel array")
    if not np.all(np.isfinite(samples)):
        raise ValueError("all samples must be finite")
    if any(boundary < 2 or boundary >= samples.shape[0] - 1 for boundary in boundaries):
        raise ValueError("every boundary must leave two prior and one following sample")

    channels = [
        observe_channel(samples[:, index], f"channel_{index}")
        for index in range(samples.shape[1])
    ]
    sample_peak = max(channel.sample_peak for channel in channels)
    true_peak = _true_peak_linear(samples)
    true_peak_dbtp = 20.0 * math.log10(true_peak) if true_peak > 0.0 else None
    loudness = _integrated_loudness(samples, config.sample_rate_hz)
    silence_fraction = float(np.mean(np.abs(samples) <= config.silence_threshold_linear))
    channel_pairs = [
        _channel_pair(
            samples[:, left_index],
            samples[:, right_index],
            config.polarity_warning_correlation,
            left_index=left_index,
            right_index=right_index,
        )
        for left_index in range(samples.shape[1])
        for right_index in range(left_index + 1, samples.shape[1])
    ]
    seams = [
        [
            asdict(
                observe_seam(
                    samples[:, channel],
                    boundary,
                    config.sample_rate_hz,
                    high_band_hz=config.high_band_hz,
                )
            )
            for channel in range(samples.shape[1])
        ]
        for boundary in boundaries
    ]
    pcm_f32 = np.asarray(samples, dtype="<f4", order="C")
    audio_digest = hashlib.sha256(pcm_f32.tobytes(order="C")).hexdigest()
    violations: list[dict[str, str]] = []

    def fail(metric: str, observed: object, limit: object) -> None:
        violations.append({"metric": metric, "observed": str(observed), "limit": str(limit)})

    if sample_peak > config.max_sample_peak_linear:
        fail("sample_peak_linear", sample_peak, config.max_sample_peak_linear)
    if true_peak_dbtp is not None and true_peak_dbtp > config.max_true_peak_dbtp:
        fail("true_peak_dbtp", true_peak_dbtp, config.max_true_peak_dbtp)
    for index, channel in enumerate(channels):
        if abs(channel.dc_offset) > config.max_abs_dc_linear:
            fail(f"channel_{index}.abs_dc_linear", abs(channel.dc_offset), config.max_abs_dc_linear)
    if silence_fraction > config.max_silence_fraction:
        fail("silence_fraction", silence_fraction, config.max_silence_fraction)
    for boundary_index, seam_channels in enumerate(seams):
        for channel_index, seam in enumerate(seam_channels):
            if abs(seam["sample_jump"]) > config.max_seam_jump_linear:
                fail(
                    f"seam_{boundary_index}.channel_{channel_index}.sample_jump_linear",
                    abs(seam["sample_jump"]),
                    config.max_seam_jump_linear,
                )
            if seam["jump_over_derivative_rms"] > config.max_seam_jump_over_derivative_rms:
                fail(
                    f"seam_{boundary_index}.channel_{channel_index}.jump_over_derivative_rms",
                    seam["jump_over_derivative_rms"],
                    config.max_seam_jump_over_derivative_rms,
                )
    if config.min_integrated_lufs is not None and (
        loudness is None or loudness < config.min_integrated_lufs
    ):
        fail("integrated_lufs.minimum", loudness or "unavailable", config.min_integrated_lufs)
    if config.max_integrated_lufs is not None and (
        loudness is None or loudness > config.max_integrated_lufs
    ):
        fail("integrated_lufs.maximum", loudness or "unavailable", config.max_integrated_lufs)
    for pair in channel_pairs:
        if config.reject_polarity_warning and pair["polarity_warning"]:
            fail(
                f"channel_pair_{pair['left_index']}_{pair['right_index']}.polarity_correlation",
                pair["correlation"],
                config.polarity_warning_correlation,
            )
    if config.expected_audio_sha256 is not None and config.expected_audio_sha256 != audio_digest:
        fail("audio_sha256", audio_digest, config.expected_audio_sha256)

    channel_observations = []
    for channel in channels:
        observation = asdict(channel)
        observation.pop("label")
        channel_observations.append(observation)
    report_core: dict[str, Any] = {
        "schema_version": QUALITY_REPORT_SCHEMA,
        "algorithm": QUALITY_ALGORITHM,
        "authority": (
            "objective signal-quality evidence; not audibility, therapeutic efficacy, "
            "or unchanged-impact evidence"
        ),
        "standards_conformance": (
            "not claimed until the current EBU Loudness Test Set passes"
        ),
        "loudness_method": (
            "BS.1770-5-grounded K-weighted 400 ms absolute/relative gate; "
            "equally weighted mono/stereo only"
        ),
        "true_peak_method": (
            "ITU-R BS.1770-5 Annex 2 four-phase FIR at 192 kHz"
            if config.sample_rate_hz == 48_000
            else "four-phase FIR estimate; Annex 2 formal reference is 48 kHz"
        ),
        "receipt_format": "sha256-canonical-json-python-f64-9-v1",
        "sample_rate_hz": config.sample_rate_hz,
        "channels": samples.shape[1],
        "frames": samples.shape[0],
        "duration_s": samples.shape[0] / config.sample_rate_hz,
        "integrated_lufs": loudness,
        "sample_peak_linear": sample_peak,
        "true_peak_dbtp": true_peak_dbtp,
        "silence_fraction": silence_fraction,
        "channel_observations": channel_observations,
        "channel_pair_observations": channel_pairs,
        "spectral": _spectral_observation(samples, config),
        "seams": seams,
        "audio_sha256": audio_digest,
        "configuration_sha256": _configuration_digest(config),
        "violations": violations,
        "passed": not violations,
    }
    receipt = _digest_json(report_core)
    return report_core | {"receipt_sha256": receipt}


def analyze_wav_quality(
    wav_bytes: bytes,
    config: QualityConfig,
    *,
    boundaries: Sequence[int] = (),
) -> dict[str, Any]:
    """Decode a programme WAVE and bind its v2 report to decoded PCM."""
    samples, fmt = decode_wav(wav_bytes)
    if fmt["sample_rate"] != config.sample_rate_hz:
        raise ValueError("WAVE sample rate must match the versioned quality configuration")
    report = analyze_pcm(samples, config, boundaries=boundaries)
    programme_report = report | {
        "source_container_sha256": hashlib.sha256(wav_bytes).hexdigest(),
        "source_audio_format": fmt["audio_format"],
        "source_bit_depth": fmt["bit_depth"],
    }
    programme_report.pop("receipt_sha256")
    return programme_report | {"receipt_sha256": _digest_json(programme_report)}


def verify_quality_receipt(report: dict[str, Any]) -> bool:
    """Return whether a Python v2 receipt and its derived decision are intact."""
    receipt = report.get("receipt_sha256")
    if (
        report.get("schema_version") != QUALITY_REPORT_SCHEMA
        or report.get("receipt_format") != "sha256-canonical-json-python-f64-9-v1"
        or not isinstance(receipt, str)
        or report.get("passed") != (not report.get("violations"))
    ):
        return False
    payload = dict(report)
    payload.pop("receipt_sha256")
    return hmac.compare_digest(receipt, _digest_json(payload))


def require_quality(report: dict[str, Any]) -> None:
    """Fail a programme build when its exact receipt has any violation."""
    if not verify_quality_receipt(report):
        raise AudioQualityViolation("missing, unsupported, or modified quality receipt")
    if not report.get("passed"):
        metrics = ", ".join(item["metric"] for item in report.get("violations", []))
        raise AudioQualityViolation(f"audio quality gate failed: {metrics or 'unknown violation'}")


def plan_mastering_gain(
    report: dict[str, Any], target_integrated_lufs: float, true_peak_ceiling_dbtp: float
) -> dict[str, Any]:
    """Plan transparent uniform gain without remixing or limiting."""
    if not verify_quality_receipt(report):
        raise ValueError("quality report receipt is invalid or has been modified")
    integrated = report.get("integrated_lufs")
    true_peak = report.get("true_peak_dbtp")
    if integrated is None or true_peak is None:
        raise ValueError("integrated loudness and true peak must be available")
    loudness_gain = target_integrated_lufs - integrated
    peak_gain = true_peak_ceiling_dbtp - true_peak
    gain_db = min(loudness_gain, peak_gain)
    return {
        "schema_version": "fluctara.audio-mastering-plan.v1",
        "target_integrated_lufs": target_integrated_lufs,
        "true_peak_ceiling_dbtp": true_peak_ceiling_dbtp,
        "gain_db": gain_db,
        "gain_linear": 10.0 ** (gain_db / 20.0),
        "predicted_integrated_lufs": integrated + gain_db,
        "predicted_true_peak_dbtp": true_peak + gain_db,
        "limiting_constraint": (
            "true_peak_ceiling" if peak_gain < loudness_gain else "integrated_loudness_target"
        ),
        "phase_and_channel_transform": "none; uniform gain only",
    }


def observe_codec_survival(reference: FloatArray, decoded: FloatArray) -> dict[str, Any]:
    """Compare an already delay-aligned codec round-trip with exact PCM."""
    reference = np.asarray(reference, dtype=np.float64)
    decoded = np.asarray(decoded, dtype=np.float64)
    if reference.ndim != 2 or reference.shape != decoded.shape or not reference.size:
        raise ValueError("reference and decoded audio must have equal non-empty frame-major shapes")
    error = decoded - reference
    signal_power = float(np.sum(reference**2))
    error_power = float(np.sum(error**2))
    correlations = [
        _channel_pair(reference[:, channel], decoded[:, channel], -1.0)["correlation"]
        for channel in range(reference.shape[1])
    ]
    suspected_swap = False
    if reference.shape[1] == 2:
        direct = sum(correlations) / 2.0
        swapped = (
            _channel_pair(reference[:, 0], decoded[:, 1], -1.0)["correlation"]
            + _channel_pair(reference[:, 1], decoded[:, 0], -1.0)["correlation"]
        ) / 2.0
        suspected_swap = swapped > direct + 0.05
    return {
        "channels": reference.shape[1],
        "frames_compared": reference.shape[0],
        "correlation_by_channel": correlations,
        "snr_db": (
            10.0 * math.log10(signal_power / error_power)
            if signal_power > 0.0 and error_power > 0.0
            else None
        ),
        "max_absolute_error_linear": float(np.max(np.abs(error))),
        "suspected_channel_swap": suspected_swap,
    }
