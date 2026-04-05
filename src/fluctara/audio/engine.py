# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Engine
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
        RustChaosEngine,
        RustGenerativeEngine,
        RustIsochronicGenerator,
        RustMultiCarrierMixer,
        RustNoiseGenerator,
        RustSpatialProcessor,
    )

    _HAS_RUST = True
except ImportError:
    _HAS_RUST = False

NoiseColorName = Literal["white", "pink", "brown", "blue", "violet"]

DEFAULT_SAMPLE_RATE = 44100


@dataclass
class GenerativeParams:
    model_path: str
    latent_dim: int = 128
    intensity: float = 0.5


@dataclass
class ChaosParams:
    attractor_type: str = "lorenz"
    dt: float = 0.01
    initial_state: tuple[float, float, float] | None = None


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
    if not _HAS_RUST:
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

    def generate_chaos(self, params: ChaosParams, duration_s: float) -> np.ndarray:
        if not _HAS_RUST:
            raise RuntimeError("fluctara_engine not available")
        engine = RustChaosEngine(params.attractor_type, params.dt)
        if params.initial_state:
            engine.set_state(*params.initial_state)
        return np.array(
            engine.generate_modulation(int(self.sample_rate * duration_s)), dtype=np.float32
        )

    def binaural_chaos(
        self, params: BinauralParams, chaos: ChaosParams, intensity: float, duration_s: float
    ) -> tuple[np.ndarray, np.ndarray]:
        if not _HAS_RUST:
            raise RuntimeError("fluctara_engine not available")
        engine = RustBinauralGenerator(self.sample_rate)
        c_engine = RustChaosEngine(chaos.attractor_type, chaos.dt)
        if chaos.initial_state:
            c_engine.set_state(*chaos.initial_state)
        left, right = engine.generate_chaos_modulated(
            params.carrier_hz,
            params.beat_hz,
            params.amplitude,
            params.phase_offset,
            c_engine,
            intensity,
            int(self.sample_rate * duration_s),
        )
        return np.array(left, dtype=np.float32), np.array(right, dtype=np.float32)

    def isochronic_chaos(
        self, params: IsochronicParams, chaos: ChaosParams, intensity: float, duration_s: float
    ) -> np.ndarray:
        if not _HAS_RUST:
            raise RuntimeError("fluctara_engine not available")
        engine = RustIsochronicGenerator(self.sample_rate)
        c_engine = RustChaosEngine(chaos.attractor_type, chaos.dt)
        if chaos.initial_state:
            c_engine.set_state(*chaos.initial_state)
        mono = engine.generate_chaos_modulated(
            params.carrier_hz,
            params.pulse_hz,
            params.amplitude,
            params.duty_cycle,
            params.edge_samples,
            c_engine,
            intensity,
            int(self.sample_rate * duration_s),
        )
        return np.array(mono, dtype=np.float32)

    def ai_soundscape(
        self, params: GenerativeParams, carrier_hz: float, beat_hz: float, duration_s: float
    ) -> np.ndarray:
        if not _HAS_RUST:
            raise RuntimeError("fluctara_engine not available")
        engine = RustGenerativeEngine(params.model_path, params.latent_dim, self.sample_rate)
        latent = engine.create_latent(carrier_hz, beat_hz, 0.0)
        # Block-based generation for AI soundscapes
        # In a real 10x scenario, we would loop this or use a streaming generator
        samples = engine.generate(latent)
        return np.array(samples, dtype=np.float32)

    def mix_multichannel(self, params: MixerParams, duration_s: float) -> dict[str, np.ndarray]:
        if not _HAS_RUST:
            raise RuntimeError("fluctara_engine not available")
        mixer = RustMultiCarrierMixer(
            carriers=params.carriers,
            sample_rate=self.sample_rate,
            master_amplitude=params.master_amplitude,
            ramp_seconds=params.ramp_seconds,
        )
        raw_map = mixer.generate_multichannel(int(self.sample_rate * duration_s))
        return {k: np.array(v, dtype=np.float32) for k, v in raw_map.items()}

    def mix(self, params: MixerParams, duration_s: float) -> tuple[np.ndarray, np.ndarray]:
        n = int(duration_s * self.sample_rate)
        mixer = RustMultiCarrierMixer(
            params.carriers, self.sample_rate, params.master_amplitude, params.ramp_seconds
        )
        left, right = mixer.generate(n)
        return np.asarray(left, dtype=np.float32), np.asarray(right, dtype=np.float32)


def _pack_pcm24(samples: np.ndarray) -> bytes:
    """Pack float32 samples into little-endian 24-bit signed PCM."""
    clipped = np.clip(samples * 8388607.0, -8388608.0, 8388607.0).astype(np.int32)
    out = bytearray(len(clipped) * 3)
    for i, v in enumerate(clipped):
        raw = v & 0xFFFFFF
        off = i * 3
        out[off] = raw & 0xFF
        out[off + 1] = (raw >> 8) & 0xFF
        out[off + 2] = (raw >> 16) & 0xFF
    return bytes(out)


def stereo_to_wav_bytes(
    left: np.ndarray,
    right: np.ndarray,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    bit_depth: int = 16,
) -> bytes:
    """Encode stereo float32 arrays as WAV.

    Supported bit depths:
        16 — signed 16-bit PCM (format tag 1)
        24 — signed 24-bit PCM (format tag 1)
        32 — IEEE 754 32-bit float (format tag 3)
    """
    if bit_depth not in (16, 24, 32):
        raise ValueError(f"bit_depth must be 16, 24, or 32, got {bit_depth}")

    n = len(left)
    interleaved = np.empty(n * 2, dtype=np.float32)
    interleaved[0::2] = left
    interleaved[1::2] = right

    if bit_depth == 16:
        audio_format = 1  # PCM
        bits_per_sample = 16
        data_bytes = np.clip(interleaved * 32767, -32768, 32767).astype(np.int16).tobytes()
    elif bit_depth == 24:
        audio_format = 1  # PCM
        bits_per_sample = 24
        data_bytes = _pack_pcm24(interleaved)
    else:
        audio_format = 3  # IEEE float
        bits_per_sample = 32
        data_bytes = np.clip(interleaved, -1.0, 1.0).astype(np.float32).tobytes()

    num_channels = 2
    byte_rate = sample_rate * num_channels * bits_per_sample // 8
    block_align = num_channels * bits_per_sample // 8
    data_size = len(data_bytes)

    buf = BytesIO()
    buf.write(b"RIFF")
    buf.write(struct.pack("<I", 36 + data_size))
    buf.write(b"WAVE")
    buf.write(b"fmt ")
    fmt_data = (
        16,
        audio_format,
        num_channels,
        sample_rate,
        byte_rate,
        block_align,
        bits_per_sample,
    )
    buf.write(struct.pack("<IHHIIHH", *fmt_data))
    buf.write(b"data")
    buf.write(struct.pack("<I", data_size))
    buf.write(data_bytes)
    return buf.getvalue()


def mono_to_wav_bytes(
    mono: np.ndarray,
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    bit_depth: int = 16,
) -> bytes:
    """Encode mono float32 array as WAV by duplicating to stereo."""
    return stereo_to_wav_bytes(mono, mono, sample_rate, bit_depth)
