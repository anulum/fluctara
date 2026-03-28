# Fluctara Engine
# Copyright concepts (c) 1996-2026 Miroslav Sotek. All rights reserved.
# Copyright code (c) 2023-2026 Miroslav Sotek. All rights reserved.
# ORCID: https://orcid.org/0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# License: GNU AGPL v3 | Commercial licensing available
"""Thin Python wrapper around the Rust audio synthesis engine.

All DSP runs in Rust via PyO3. This module provides Pythonic parameter
objects and an AudioEngine facade that orchestrates generators.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass, field
from io import BytesIO
from typing import Any, Literal

import numpy as np

try:
    from fluctara_engine import (
        RustBinauralGenerator,
        RustIsochronicGenerator,
        RustMultiCarrierMixer,
        RustNoiseGenerator,
        RustSpatialProcessor,
    )

    HAS_RUST = True
except ImportError:
    HAS_RUST = False

NoiseColorName = Literal["white", "pink", "brown", "blue", "violet"]

DEFAULT_SAMPLE_RATE = 44100


@dataclass(frozen=True)
class BinauralParams:
    carrier_hz: float = 400.0
    beat_hz: float = 10.0
    amplitude: float = 0.8
    phase_offset: float = 0.0


@dataclass(frozen=True)
class IsochronicParams:
    carrier_hz: float = 340.0
    pulse_hz: float = 40.0
    amplitude: float = 0.6
    duty_cycle: float = 0.5
    edge_samples: int = 220


@dataclass(frozen=True)
class NoiseParams:
    color: NoiseColorName = "pink"
    amplitude: float = 0.3
    seed: int = 42


@dataclass(frozen=True)
class SpatialParams:
    azimuth: float = 0.0
    elevation: float = 0.0
    distance: float = 1.0
    frequency_hz: float = 400.0


@dataclass(frozen=True)
class MixerParams:
    carriers: list[dict[str, Any]] = field(default_factory=list)
    master_amplitude: float = 0.85
    ramp_seconds: float = 2.0


def _require_rust() -> None:
    if not HAS_RUST:
        raise RuntimeError(
            "fluctara_engine not available. Build with: cd fluctara-rs && maturin develop --release"
        )


class AudioEngine:
    """Facade for Rust audio generators."""

    def __init__(self, sample_rate: int = DEFAULT_SAMPLE_RATE):
        _require_rust()
        self.sample_rate = sample_rate
        self._binaural = RustBinauralGenerator(sample_rate)
        self._isochronic = RustIsochronicGenerator(sample_rate)
        self._spatial = RustSpatialProcessor(sample_rate)

    def binaural(self, params: BinauralParams, duration_s: float) -> tuple[np.ndarray, np.ndarray]:
        n = int(duration_s * self.sample_rate)
        left, right = self._binaural.generate(
            params.carrier_hz, params.beat_hz, params.amplitude, params.phase_offset, n
        )
        return np.asarray(left, dtype=np.float32), np.asarray(right, dtype=np.float32)

    def isochronic(self, params: IsochronicParams, duration_s: float) -> np.ndarray:
        n = int(duration_s * self.sample_rate)
        buf = self._isochronic.generate(
            params.carrier_hz,
            params.pulse_hz,
            params.amplitude,
            params.duty_cycle,
            params.edge_samples,
            n,
        )
        return np.asarray(buf, dtype=np.float32)

    def noise(self, params: NoiseParams, duration_s: float) -> np.ndarray:
        n = int(duration_s * self.sample_rate)
        gen = RustNoiseGenerator(params.seed)
        buf = gen.generate(params.color, params.amplitude, n)
        return np.asarray(buf, dtype=np.float32)

    def spatialize(self, mono: np.ndarray, params: SpatialParams) -> tuple[np.ndarray, np.ndarray]:
        left, right = self._spatial.spatialize(
            mono.tolist(),
            params.azimuth,
            params.elevation,
            params.distance,
            params.frequency_hz,
        )
        return np.asarray(left, dtype=np.float32), np.asarray(right, dtype=np.float32)

    def mix(self, params: MixerParams, duration_s: float) -> tuple[np.ndarray, np.ndarray]:
        n = int(duration_s * self.sample_rate)
        mixer = RustMultiCarrierMixer(
            params.carriers, self.sample_rate, params.master_amplitude, params.ramp_seconds
        )
        left, right = mixer.generate(n)
        return np.asarray(left, dtype=np.float32), np.asarray(right, dtype=np.float32)


def stereo_to_wav_bytes(
    left: np.ndarray,
    right: np.ndarray,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
) -> bytes:
    """Encode stereo float32 arrays as 16-bit PCM WAV."""
    n = len(left)
    interleaved = np.empty(n * 2, dtype=np.float32)
    interleaved[0::2] = left
    interleaved[1::2] = right
    pcm = np.clip(interleaved * 32767, -32768, 32767).astype(np.int16)

    buf = BytesIO()
    num_channels = 2
    bits_per_sample = 16
    byte_rate = sample_rate * num_channels * bits_per_sample // 8
    block_align = num_channels * bits_per_sample // 8
    data_size = len(pcm) * 2

    buf.write(b"RIFF")
    buf.write(struct.pack("<I", 36 + data_size))
    buf.write(b"WAVE")
    buf.write(b"fmt ")
    fmt_data = (16, 1, num_channels, sample_rate, byte_rate, block_align, bits_per_sample)
    buf.write(struct.pack("<IHHIIHH", *fmt_data))
    buf.write(b"data")
    buf.write(struct.pack("<I", data_size))
    buf.write(pcm.tobytes())
    return buf.getvalue()
