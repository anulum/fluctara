# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audio quality refusals, violations and the WAVE programme path
"""Malformed WAVE input, unusable thresholds and each quality violation are named.

The decoder refuses truncated, chunkless, misaligned and unsupported WAVE data; the
configuration refuses thresholds it cannot apply; the gate reports each violation by
metric; and the programme path binds a receipt to the decoded container.
"""

from __future__ import annotations

import struct
from typing import Any

import numpy as np
import pytest

from fluctara.audio.quality import (
    QualityConfig,
    analyze_pcm,
    analyze_wav_quality,
    cycle_alignment_error,
    decode_wav,
    inspect_wav,
    observe_channel,
    observe_codec_survival,
    observe_seam,
    plan_mastering_gain,
    verify_quality_receipt,
)
from fluctara.audio.synthesizer import stereo_to_wav_bytes


def _wav(
    audio_format: int, channels: int, rate: int, bits: int, data: bytes, *, fmt: bool = True
) -> bytes:
    """Return a WAVE container with one fmt chunk (unless ``fmt`` is false) and ``data``."""
    chunks = b""
    if fmt:
        block = channels * bits // 8
        body = struct.pack("<HHIIHH", audio_format, channels, rate, rate * block, block, bits)
        chunks += b"fmt " + struct.pack("<I", len(body)) + body
    chunks += b"data" + struct.pack("<I", len(data)) + data + (b"\0" if len(data) & 1 else b"")
    return b"RIFF" + struct.pack("<I", 4 + len(chunks)) + b"WAVE" + chunks


@pytest.mark.parametrize(
    ("wav", "message"),
    [
        (b"RIFF\0\0\0\0WAVE", "not a RIFF/WAVE file"),
        (
            _wav(1, 1, 48_000, 16, b"\0" * 64).replace(b"data@\0\0\0", b"data\xe8\x03\0\0"),
            "truncated WAVE chunk",
        ),
        (_wav(1, 1, 48_000, 16, b"\0" * 64, fmt=False), "WAVE requires fmt and data chunks"),
        (_wav(1, 0, 48_000, 16, b"\0" * 64), "channel count must be positive"),
        (_wav(1, 1, 48_000, 24, b"\0" * 62), "misaligned PCM24 payload"),
        (_wav(1, 1, 48_000, 8, b"\0" * 64), "unsupported WAVE format=1 bit_depth=8"),
        (_wav(1, 2, 48_000, 16, b"\0" * 66), "sample payload is not aligned to channel count"),
    ],
)
def test_malformed_wave_data_is_refused(wav: bytes, message: str) -> None:
    """Every structural fault of a WAVE container is refused with its reason."""
    with pytest.raises(ValueError, match=message):
        decode_wav(wav)


def test_mono_and_twenty_four_bit_wave_data_decode() -> None:
    """A mono stream is labelled by index; PCM24 decodes its sign bit."""
    pcm24 = bytes([0x00, 0x00, 0x80, 0xFF, 0xFF, 0x7F]) * 11
    report = inspect_wav(_wav(1, 1, 48_000, 24, pcm24))
    assert report["channel_order"] == ["channel_0"]
    samples, _ = decode_wav(_wav(1, 1, 48_000, 24, pcm24))
    assert samples[0, 0] == -1.0


def test_measurement_helpers_refuse_unusable_arguments() -> None:
    """A two-dimensional channel, a seam at the edge, a zero rate and negative frames refuse."""
    with pytest.raises(ValueError, match="one-dimensional sample array"):
        observe_channel(np.zeros((4, 2)), "stereo")
    with pytest.raises(ValueError, match="boundary must leave two prior"):
        observe_seam(np.zeros(16), 1, 48_000)
    with pytest.raises(ValueError, match="sample_rate and context_ms must be positive"):
        observe_seam(np.zeros(16), 8, 0)
    with pytest.raises(ValueError, match="frames must be non-negative"):
        cycle_alignment_error([440.0], -1, 48_000)


@pytest.mark.parametrize(
    ("fields", "message"),
    [
        ({"sample_rate_hz": 4_000}, "sample_rate_hz must be in 8000..=384000"),
        ({"silence_threshold_linear": 1.0}, "silence_threshold_linear must be in"),
        ({"spectral_window_frames": 1_000}, "invalid quality threshold or spectral window"),
        ({"min_integrated_lufs": float("-inf")}, "integrated loudness thresholds must be finite"),
        (
            {"min_integrated_lufs": -10.0, "max_integrated_lufs": -20.0},
            "cannot exceed max_integrated_lufs",
        ),
        (
            {"expected_audio_sha256": "XYZ"},
            "expected_audio_sha256 must be 64 hexadecimal characters",
        ),
    ],
)
def test_unusable_thresholds_are_refused(fields: dict[str, Any], message: str) -> None:
    """Each threshold that cannot be applied refuses before any analysis."""
    with pytest.raises(ValueError, match=message):
        QualityConfig(**fields).validate()


def _tone(frames: int = 48_000, channels: int = 2) -> np.ndarray[Any, np.dtype[np.float64]]:
    """Return a quiet 440 Hz tone, frame-major."""
    time = np.arange(frames) / 48_000.0
    tone = 0.1 * np.sin(2 * np.pi * 440.0 * time)
    return np.stack([tone] * channels, axis=1)


def _metrics(report: dict[str, Any]) -> set[str]:
    """Return the violated metric names of a report."""
    return {item["metric"] for item in report["violations"]}


def test_each_quality_violation_is_reported_by_metric() -> None:
    """DC, silence, seams, missing loudness and inverted polarity each fail by name."""
    with pytest.raises(ValueError, match="every boundary must leave two prior"):
        analyze_pcm(_tone(), QualityConfig(), boundaries=[1])

    offset = _tone() + 0.5
    assert "channel_0.abs_dc_linear" in _metrics(analyze_pcm(offset * 0.5, QualityConfig()))
    assert "silence_fraction" in _metrics(analyze_pcm(np.zeros((48_000, 2)), QualityConfig()))

    jumped = _tone()
    jumped[24_000:] += 0.3
    seam = _metrics(analyze_pcm(jumped, QualityConfig(), boundaries=[24_000]))
    assert {
        "seam_0.channel_0.sample_jump_linear",
        "seam_0.channel_0.jump_over_derivative_rms",
    } <= seam

    three = analyze_pcm(
        _tone(channels=3), QualityConfig(min_integrated_lufs=-30.0, max_integrated_lufs=-5.0)
    )
    assert three["integrated_lufs"] is None
    assert {"integrated_lufs.minimum", "integrated_lufs.maximum"} <= _metrics(three)

    inverted = _tone()
    inverted[:, 1] *= -1.0
    assert "channel_pair_0_1.polarity_correlation" in _metrics(
        analyze_pcm(inverted, QualityConfig())
    )


def test_a_programme_wave_binds_its_receipt_to_the_container() -> None:
    """The WAVE path adds the container digest and format and reseals the receipt."""
    tone = _tone()
    wav = stereo_to_wav_bytes(tone[:, 0], tone[:, 1], 48_000, 16)
    report = analyze_wav_quality(wav, QualityConfig())
    assert report["source_audio_format"] == 1
    assert report["source_bit_depth"] == 16
    assert len(report["source_container_sha256"]) == 64
    assert verify_quality_receipt(report)
    with pytest.raises(
        ValueError, match="sample rate must match the versioned quality configuration"
    ):
        analyze_wav_quality(wav, QualityConfig(sample_rate_hz=44_100))


def test_mastering_needs_loudness_and_codec_survival_needs_equal_shapes() -> None:
    """Gain cannot be planned without loudness; survival needs equal non-empty shapes."""
    unmeasurable = analyze_pcm(_tone(channels=3), QualityConfig())
    with pytest.raises(ValueError, match="integrated loudness and true peak must be available"):
        plan_mastering_gain(unmeasurable, -16.0, -1.0)
    with pytest.raises(ValueError, match="equal non-empty frame-major shapes"):
        observe_codec_survival(np.zeros((8, 2)), np.zeros((8, 1)))


def test_foreign_chunks_are_skipped_and_mono_survival_has_no_swap() -> None:
    """A WAVE with an extra chunk decodes; a mono codec round trip is compared without swaps."""
    tone = _tone()
    info = b"LIST" + struct.pack("<I", 4) + b"INFO"
    samples, fmt = decode_wav(
        stereo_to_wav_bytes(tone[:, 0], tone[:, 1], 48_000, 16, info_chunk=info)
    )
    assert (samples.shape, fmt["channels"]) == ((48_000, 2), 2)
    survival = observe_codec_survival(tone[:, :1], tone[:, :1])
    assert survival["suspected_channel_swap"] is False
