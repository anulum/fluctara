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


def test_audio_engine_requires_rust():
    from fluctara.audio.engine import HAS_RUST, AudioEngine

    if HAS_RUST:
        return  # can't test absence when Rust is present
    with __import__("pytest").raises(RuntimeError, match="fluctara_engine not available"):
        AudioEngine()
