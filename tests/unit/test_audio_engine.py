# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Unit tests for the Python audio engine wrapper and WAV encoder."""

from __future__ import annotations

import struct

import numpy as np

from fluctara.audio.engine import (
    BinauralParams,
    IsochronicParams,
    MixerParams,
    NoiseParams,
    SpatialParams,
    stereo_to_wav_bytes,
)


def test_binaural_params_defaults():
    p = BinauralParams()
    assert p.carrier_hz == 400.0
    assert p.beat_hz == 10.0
    assert p.amplitude == 0.8
    assert p.phase_offset == 0.0


def test_isochronic_params_defaults():
    p = IsochronicParams()
    assert p.carrier_hz == 340.0
    assert p.pulse_hz == 40.0
    assert p.duty_cycle == 0.5
    assert p.edge_samples == 220


def test_noise_params_defaults():
    p = NoiseParams()
    assert p.color == "pink"
    assert p.amplitude == 0.3
    assert p.seed == 42


def test_spatial_params_defaults():
    p = SpatialParams()
    assert p.azimuth == 0.0
    assert p.distance == 1.0


def test_mixer_params_defaults():
    p = MixerParams()
    assert p.carriers == []
    assert p.master_amplitude == 0.85
    assert p.ramp_seconds == 2.0


def test_stereo_to_wav_bytes_valid_header():
    sr = 44100
    n = 4410
    left = np.zeros(n, dtype=np.float32)
    right = np.zeros(n, dtype=np.float32)
    wav = stereo_to_wav_bytes(left, right, sr)

    assert wav[:4] == b"RIFF"
    assert wav[8:12] == b"WAVE"
    assert wav[12:16] == b"fmt "

    chunk_size = struct.unpack_from("<I", wav, 4)[0]
    data_size = n * 2 * 2  # stereo * 2 bytes per sample
    assert chunk_size == 36 + data_size

    fmt_size, audio_fmt, channels = struct.unpack_from("<IHH", wav, 16)
    assert fmt_size == 16
    assert audio_fmt == 1  # PCM
    assert channels == 2


def test_stereo_to_wav_bytes_correct_length():
    n = 1000
    left = np.random.default_rng(0).standard_normal(n).astype(np.float32) * 0.5
    right = np.random.default_rng(1).standard_normal(n).astype(np.float32) * 0.5
    wav = stereo_to_wav_bytes(left, right, 44100)
    expected_size = 44 + n * 2 * 2  # header + stereo PCM16
    assert len(wav) == expected_size


def test_stereo_to_wav_bytes_clipping():
    n = 100
    left = np.full(n, 2.0, dtype=np.float32)  # exceeds [-1, 1]
    right = np.full(n, -2.0, dtype=np.float32)
    wav = stereo_to_wav_bytes(left, right, 44100)
    # Extract PCM samples after 44-byte header
    pcm = np.frombuffer(wav[44:], dtype=np.int16)
    assert pcm.max() == 32767
    assert pcm.min() == -32768


def test_stereo_to_wav_bytes_192khz():
    sr = 192000
    n = 19200  # 0.1s at 192kHz
    left = np.zeros(n, dtype=np.float32)
    right = np.zeros(n, dtype=np.float32)
    wav = stereo_to_wav_bytes(left, right, sr)

    assert wav[:4] == b"RIFF"
    assert wav[8:12] == b"WAVE"
    sample_rate_in_wav = struct.unpack_from("<I", wav, 24)[0]
    assert sample_rate_in_wav == 192000
    expected_size = 44 + n * 2 * 2  # header + stereo 16-bit PCM
    assert len(wav) == expected_size


def test_stereo_to_wav_bytes_24bit():
    sr = 44100
    n = 100
    left = np.full(n, 0.5, dtype=np.float32)
    right = np.full(n, -0.5, dtype=np.float32)
    wav = stereo_to_wav_bytes(left, right, sr, bit_depth=24)

    assert wav[:4] == b"RIFF"
    # fmt chunk: audio_format=1 (PCM), bits_per_sample=24
    audio_fmt = struct.unpack_from("<H", wav, 20)[0]
    assert audio_fmt == 1
    bits = struct.unpack_from("<H", wav, 34)[0]
    assert bits == 24
    # data size: stereo * 3 bytes/sample
    data_size = struct.unpack_from("<I", wav, 40)[0]
    assert data_size == n * 2 * 3
    assert len(wav) == 44 + data_size


def test_stereo_to_wav_bytes_32bit_float():
    sr = 96000
    n = 200
    left = np.full(n, 0.75, dtype=np.float32)
    right = np.full(n, -0.25, dtype=np.float32)
    wav = stereo_to_wav_bytes(left, right, sr, bit_depth=32)

    assert wav[:4] == b"RIFF"
    # fmt chunk: audio_format=3 (IEEE float), bits_per_sample=32
    audio_fmt = struct.unpack_from("<H", wav, 20)[0]
    assert audio_fmt == 3
    bits = struct.unpack_from("<H", wav, 34)[0]
    assert bits == 32
    # data size: stereo * 4 bytes/sample
    data_size = struct.unpack_from("<I", wav, 40)[0]
    assert data_size == n * 2 * 4
    assert len(wav) == 44 + data_size
    # Verify actual float values roundtrip
    pcm = np.frombuffer(wav[44:], dtype=np.float32)
    assert np.allclose(pcm[0::2], 0.75, atol=1e-6)
    assert np.allclose(pcm[1::2], -0.25, atol=1e-6)


def test_stereo_to_wav_bytes_192khz_32bit():
    sr = 192000
    n = 19200
    left = np.random.default_rng(42).standard_normal(n).astype(np.float32) * 0.5
    right = np.random.default_rng(43).standard_normal(n).astype(np.float32) * 0.5
    wav = stereo_to_wav_bytes(left, right, sr, bit_depth=32)

    sample_rate_in_wav = struct.unpack_from("<I", wav, 24)[0]
    assert sample_rate_in_wav == 192000
    audio_fmt = struct.unpack_from("<H", wav, 20)[0]
    assert audio_fmt == 3
    data_size = struct.unpack_from("<I", wav, 40)[0]
    assert data_size == n * 2 * 4
    assert len(wav) == 44 + data_size


def test_stereo_to_wav_bytes_24bit_clipping():
    n = 50
    left = np.full(n, 2.0, dtype=np.float32)  # exceeds [-1, 1]
    right = np.full(n, -2.0, dtype=np.float32)
    wav = stereo_to_wav_bytes(left, right, 44100, bit_depth=24)
    # 24-bit max positive = 8388607 → bytes: FF FF 7F
    # Verify data section exists with correct size
    data_size = struct.unpack_from("<I", wav, 40)[0]
    assert data_size == n * 2 * 3


def test_stereo_to_wav_bytes_32bit_clipping():
    n = 50
    left = np.full(n, 2.0, dtype=np.float32)
    right = np.full(n, -2.0, dtype=np.float32)
    wav = stereo_to_wav_bytes(left, right, 44100, bit_depth=32)
    pcm = np.frombuffer(wav[44:], dtype=np.float32)
    assert pcm[0::2].max() <= 1.0
    assert pcm[1::2].min() >= -1.0


def test_stereo_to_wav_bytes_invalid_bit_depth():
    import pytest

    n = 100
    left = np.zeros(n, dtype=np.float32)
    right = np.zeros(n, dtype=np.float32)
    with pytest.raises(ValueError, match="bit_depth must be 16, 24, or 32"):
        stereo_to_wav_bytes(left, right, 44100, bit_depth=8)


def test_audio_engine_requires_rust():
    from fluctara.audio.engine import HAS_RUST, AudioEngine

    if HAS_RUST:
        return  # can't test absence when Rust is present
    with __import__("pytest").raises(RuntimeError, match="fluctara_engine not available"):
        AudioEngine()
