# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Audio Synthesizer
"""Audio synthesizer facade.

Rust/PyO3 generators are used when available. Core user-facing synthesis
also has a NumPy backend so deployments without a local Rust extension still
produce real audio instead of a disabled API surface. The binaural and
isochronic generators and the multi-carrier mixer use exact ports of the
compiled engine (:mod:`fluctara.audio.lut_oscillator`,
:mod:`fluctara.audio.lut_mixer`), so both backends render the same samples.
Long native PCM renders expose contiguous sample buffers. This facade uses
``numpy.asarray`` to present float32 output for both buffer and list inputs.
"""

from __future__ import annotations

import json
import math
import struct
from collections.abc import Sequence
from dataclasses import dataclass, field
from io import BytesIO
from typing import TYPE_CHECKING, Any, Literal, cast

import numpy as np
import numpy.typing as npt

from fluctara.audio.carrier_mix import MixNormalisationMode, edge_samples_from_ms
from fluctara.audio.lut_mixer import (
    channel_names,
    mixer_carriers,
    mixer_channels,
    mixer_stereo,
)
from fluctara.audio.lut_oscillator import lut_binaural, lut_isochronic
from fluctara.constants import SPEED_OF_SOUND_AIR_M_S
from fluctara.refusals import RequestRefusal

if TYPE_CHECKING:
    from fluctara_engine import (
        RustBinauralGenerator,
        RustChaosEngine,
        RustGenerativeEngine,
        RustIsochronicGenerator,
        RustMultiCarrierMixer,
        RustNoiseGenerator,
        RustSpatialProcessor,
    )
else:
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
    except ImportError:
        RustBinauralGenerator = None
        RustChaosEngine = None
        RustGenerativeEngine = None
        RustIsochronicGenerator = None
        RustMultiCarrierMixer = None
        RustNoiseGenerator = None
        RustSpatialProcessor = None

_HAS_RUST = RustBinauralGenerator is not None

NoiseColorName = Literal["white", "pink", "brown", "blue", "violet"]

DEFAULT_SAMPLE_RATE = 44100


@dataclass
class GenerativeParams:
    """Server-selected ONNX model, its expected SHA-256 digest, latent size and intensity."""

    model_path: str
    latent_dim: int = 128
    intensity: float = 0.5
    expected_sha256: str = ""


@dataclass
class ChaosParams:
    """Strange attractor, integration step and optional starting state for chaos modulation."""

    attractor_type: str = "lorenz"
    dt: float = 0.01
    initial_state: tuple[float, float, float] | None = None


@dataclass(frozen=True)
class BinauralParams:
    """Binaural beat: left ear at ``carrier_hz``, right ear ``beat_hz`` higher, shared offset."""

    carrier_hz: float = 400.0
    beat_hz: float = 10.0
    amplitude: float = 0.8
    phase_offset: float = 0.0


@dataclass(frozen=True)
class MonauralParams:
    """Monaural beat: two carriers ``beat_hz`` apart summed into one channel."""

    carrier_hz: float = 200.0
    beat_hz: float = 10.0
    amplitude: float = 0.8
    phase_offset: float = 0.0


@dataclass(frozen=True)
class IsochronicParams:
    """Isochronic tone: a carrier pulsed at ``pulse_hz`` with duty cycle and edge length."""

    carrier_hz: float = 340.0
    pulse_hz: float = 40.0
    amplitude: float = 0.6
    duty_cycle: float = 0.5
    edge_samples: int = 220
    edge_ms: float | None = None

    def resolved_edge_samples(self, sample_rate: int) -> int:
        """Return ``edge_samples`` scaled from ``edge_ms`` when supplied, else ``edge_samples``."""
        if self.edge_ms is not None:
            return edge_samples_from_ms(self.edge_ms, sample_rate)
        return self.edge_samples


@dataclass(frozen=True)
class NoiseParams:
    """Noise colour, output level and random seed."""

    color: NoiseColorName = "pink"
    amplitude: float = 0.3
    seed: int = 42


@dataclass(frozen=True)
class SpatialParams:
    """Source direction in degrees, distance and the frequency used for spatial cues."""

    azimuth: float = 0.0
    elevation: float = 0.0
    distance: float = 1.0
    frequency_hz: float = 400.0


@dataclass(frozen=True)
class SpatialAmParams:
    """Phase-locked raised-cosine envelope modulation over stereo/spatial beds."""

    mod_hz: float = 10.0
    depth: float = 0.5
    interaural_phase_offset_rad: float = 0.0


@dataclass(frozen=True)
class VirtualBassParams:
    """Opt-in psychoacoustic missing-fundamental virtual-bass parameters."""

    enabled: bool = False
    crossover_hz: float = 100.0
    upper_band_hz: float = 360.0
    mix: float = 0.45
    high_pass_sub: bool = False


@dataclass(frozen=True)
class MixerParams:
    """Carrier dicts, master level, fade length, and normalisation mode for stereo mixing."""

    carriers: list[dict[str, Any]] = field(default_factory=list)
    master_amplitude: float = 0.85
    ramp_seconds: float = 2.0
    normalisation_mode: MixNormalisationMode = "rms"


EnvironmentalKindName = Literal["rain", "forest", "stream", "ocean", "wind", "fire", "night"]
ProbeKindName = Literal["binaural", "isochronic", "generic"]


@dataclass(frozen=True)
class GranularSourceParams:
    """Pinned granular rendering parameters bound into mixer requests and receipts."""

    library_id: str
    library_version: str
    library_samples_sha256: str
    grain_frames: int
    overlap: int


@dataclass(frozen=True)
class EnvironmentalSourceParams:
    """Immutable identity for one approved deterministic environment source."""

    kind: EnvironmentalKindName = "rain"
    source_id: str = "rain-default"
    source_version: str = "fluctara-procedural-environment-v1"
    seed: int = 42
    granular: GranularSourceParams | None = None


@dataclass(frozen=True)
class EnvironmentalProbeParams:
    """Protocol-specific carrier and masking observation contract."""

    probe_id: str
    kind: ProbeKindName
    channels: list[int]
    carrier_hz: float
    secondary_carrier_hz: float | None = None
    modulation_hz: float | None = None
    spectral_half_width_hz: float = 1.0
    min_spectral_margin_db: float = 6.0
    min_temporal_margin_db: float | None = None


@dataclass(frozen=True)
class EnvironmentalMixParams:
    """Independent environmental-bus configuration.

    Passing signal observations do not establish audibility, unchanged impact,
    hardware fidelity, or therapeutic efficacy.
    """

    source: EnvironmentalSourceParams
    channel_map: list[str]
    bed_routes: list[dict[str, int | float]]
    probes: list[EnvironmentalProbeParams]
    start_frame: int = 0
    carrier_gain_db: float = 0.0
    bed_gain_db: float = -30.0
    true_peak_ceiling_dbtp: float = -1.0
    crossfade: dict[str, Any] | None = None
    bed_to_carrier_ratio_db: float | None = None


@dataclass(frozen=True)
class ProceduralSoundscapeAssetParams:
    """Exact source-version segment requested from the Rust library."""

    source_id: str
    source_version: str = "1.0.0"
    start_frame: int = 0
    frame_count: int = 48_000


def _require_rust() -> None:
    """Require the compiled audio engine for operations that depend on Rust."""
    if not _HAS_RUST:
        raise RuntimeError(
            "fluctara_engine not available. Build with: cd fluctara-rs && maturin develop --release"
        )


def _normalize_to_amplitude(
    samples: npt.NDArray[np.floating[Any]], amplitude: float
) -> npt.NDArray[np.float32]:
    """Scale the peak to the requested amplitude clamped to the unit interval."""
    amp = float(np.clip(amplitude, 0.0, 1.0))
    peak = float(np.max(np.abs(samples))) if samples.size else 0.0
    if peak <= 0.0:
        return samples.astype(np.float32)
    scaled: npt.NDArray[np.float32] = (samples * (amp / peak)).astype(np.float32)
    return scaled


def engine_class(name: str) -> Any | None:
    """Return the compiled engine's class ``name``, or ``None`` when the engine is absent.

    Resolved when called, so a caller follows :data:`_HAS_RUST` as it is at that moment.
    """
    return globals()[name] if _HAS_RUST else None


def _python_isochronic(
    params: IsochronicParams, n_samples: int, sample_rate: int
) -> npt.NDArray[np.float32]:
    """Render the full Python isochronic signal starting at sample zero."""
    return python_isochronic_range(params, 0, n_samples, sample_rate)


def python_isochronic_range(
    params: IsochronicParams, start: int, stop: int, sample_rate: int
) -> npt.NDArray[np.float32]:
    """Return samples ``start`` to ``stop`` of the NumPy sine-and-pulse isochronic tone.

    Each sample depends only on its index, so consecutive ranges join into the whole render.
    """
    if params.pulse_hz <= 0.0:
        raise ValueError(f"pulse_hz must be positive, got {params.pulse_hz}")
    t = np.arange(start, stop, dtype=np.float64) / float(sample_rate)
    carrier = np.sin(2.0 * np.pi * params.carrier_hz * t)
    duty = float(np.clip(params.duty_cycle, 0.0, 1.0))
    if duty <= 0.0:
        return np.zeros(stop - start, dtype=np.float32)

    pulse_period = 1.0 / float(params.pulse_hz)
    on_time = pulse_period * duty
    cycle_pos = np.mod(t, pulse_period)
    pulse = (cycle_pos < on_time).astype(np.float64)

    edge_s = min(float(max(params.edge_samples, 0)) / float(sample_rate), on_time * 0.5)
    if edge_s > 0.0:
        rise = cycle_pos < edge_s
        pulse[rise] = 0.5 * (1.0 - np.cos(np.pi * cycle_pos[rise] / edge_s))
        fall = (cycle_pos >= on_time - edge_s) & (cycle_pos < on_time)
        pulse[fall] = 0.5 * (1.0 - np.cos(np.pi * (on_time - cycle_pos[fall]) / edge_s))

    return (float(np.clip(params.amplitude, 0.0, 1.0)) * carrier * pulse).astype(np.float32)


_KELLET_REF_SR = 44_100.0
_KELLET_POLES_44K1 = (0.99765, 0.96300, 0.57000)
_KELLET_GAINS_44K1 = (0.0990460, 0.2965164, 1.0526913)
_BROWN_HPF_CUTOFF_HZ = 16.0
_BROWN_STEP_44K1 = 0.02
_HEAD_RADIUS_M = 0.0875
_SPEED_OF_SOUND_M_S = SPEED_OF_SOUND_AIR_M_S
_MIN_DISTANCE_M = 0.1
_MAX_SPATIAL_SAMPLE_RATE_HZ = 1_536_000
_MAX_WOODWORTH_ITD_S = (_HEAD_RADIUS_M / _SPEED_OF_SOUND_M_S) * (0.5 * math.pi + 1.0)


def _pink_coefficients_for_rate(
    sample_rate: int,
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Return Paul Kellet 3-pole IIR coefficients mapped to ``sample_rate`` Hz."""
    if sample_rate == 44_100:
        return _KELLET_POLES_44K1, _KELLET_GAINS_44K1
    ratio = _KELLET_REF_SR / float(sample_rate)
    poles: list[float] = []
    gains: list[float] = []
    for p, g in zip(_KELLET_POLES_44K1, _KELLET_GAINS_44K1, strict=True):
        p_fs = p**ratio
        g_fs = g * float(np.sqrt((1.0 - p_fs * p_fs) / (1.0 - p * p)))
        poles.append(float(np.float32(p_fs)))
        gains.append(float(np.float32(g_fs)))
    return (poles[0], poles[1], poles[2]), (gains[0], gains[1], gains[2])


def _brown_coefficients_for_rate(sample_rate: int) -> tuple[float, float]:
    """Return ``(leak_pole, step_gain)`` for the 16 Hz leaky brown integrator."""
    r_ref = math.exp(-math.tau * _BROWN_HPF_CUTOFF_HZ / _KELLET_REF_SR)
    if sample_rate == 44_100:
        return r_ref, _BROWN_STEP_44K1
    r = math.exp(-math.tau * _BROWN_HPF_CUTOFF_HZ / float(sample_rate))
    g = _BROWN_STEP_44K1 * math.sqrt((1.0 - r * r) / (1.0 - r_ref * r_ref))
    return r, g


class _PythonNoiseGenerator:
    """Stateful NumPy floor matching the Rust generator's stream lifetime."""

    def __init__(self, seed: int, sample_rate: int = DEFAULT_SAMPLE_RATE):
        """Validate the sample rate and initialise the noise generator’s filters and state."""
        if sample_rate <= 0:
            raise ValueError(f"sample_rate must be positive, got {sample_rate}")
        self._seed = seed if seed != 0 else 0xDEADBEEFCAFEBABE
        self._sample_rate = sample_rate
        self._pink_poles, self._pink_gains = _pink_coefficients_for_rate(sample_rate)
        self._brown_pole, self._brown_gain = _brown_coefficients_for_rate(sample_rate)
        self.reset()

    def reset(self) -> None:
        """Replay RNG and every colour-filter state from construction."""
        self._rng = np.random.default_rng(self._seed)
        self._pink_b0 = 0.0
        self._pink_b1 = 0.0
        self._pink_b2 = 0.0
        self._brown_acc = 0.0
        self._prev_white = 0.0
        self._prev_blue = 0.0

    def generate(
        self, color: NoiseColorName, amplitude: float, n_samples: int
    ) -> npt.NDArray[np.float32]:
        """Produce the requested number of shaped noise samples at the bounded amplitude."""
        if n_samples < 0:
            raise ValueError("n_samples must be non-negative")
        amp = float(np.clip(amplitude, 0.0, 1.0))
        white = self._rng.uniform(-1.0, 1.0, n_samples).astype(np.float64)
        shaped = np.empty_like(white)
        if color == "white":
            shaped[:] = white
        elif color == "pink":
            p0, p1, p2 = self._pink_poles
            g0, g1, g2 = self._pink_gains
            for i, sample in enumerate(white):
                self._pink_b0 = p0 * self._pink_b0 + sample * g0
                self._pink_b1 = p1 * self._pink_b1 + sample * g1
                self._pink_b2 = p2 * self._pink_b2 + sample * g2
                shaped[i] = (self._pink_b0 + self._pink_b1 + self._pink_b2 + sample * 0.1848) * 0.11
        elif color == "brown":
            pole = self._brown_pole
            gain = self._brown_gain
            for i, sample in enumerate(white):
                self._brown_acc = float(np.clip(self._brown_acc * pole + sample * gain, -1.0, 1.0))
                shaped[i] = self._brown_acc
        elif color == "blue":
            for i, sample in enumerate(white):
                shaped[i] = (sample - self._prev_white) * 0.5
                self._prev_white = sample
        elif color == "violet":
            for i, sample in enumerate(white):
                blue = sample - self._prev_white
                shaped[i] = (blue - self._prev_blue) * 0.25
                self._prev_white = sample
                self._prev_blue = blue
        else:
            raise ValueError(f"unsupported noise color: {color}")
        return (shaped * amp).astype(np.float32)


def _python_noise(
    params: NoiseParams, n_samples: int, sample_rate: int = DEFAULT_SAMPLE_RATE
) -> npt.NDArray[np.float32]:
    """Compatibility one-shot backed by the same explicit stream primitive."""
    return _PythonNoiseGenerator(params.seed, sample_rate).generate(
        params.color, params.amplitude, n_samples
    )


class NoiseStream:
    """Explicit continuous stochastic state with deterministic reset/replay."""

    def __init__(self, params: NoiseParams, sample_rate: int = DEFAULT_SAMPLE_RATE):
        """Start a noise stream for ``params`` on the compiled engine or the NumPy floor."""
        if sample_rate <= 0:
            raise ValueError(f"sample_rate must be positive, got {sample_rate}")
        self.params = params
        self.sample_rate = sample_rate
        self._generator = (
            RustNoiseGenerator(params.seed, sample_rate)
            if _HAS_RUST
            else _PythonNoiseGenerator(params.seed, sample_rate)
        )

    def generate(self, n_samples: int) -> npt.NDArray[np.float32]:
        """Advance the stream by exactly ``n_samples`` without normalising chunks."""
        if n_samples < 0:
            raise ValueError("n_samples must be non-negative")
        values = self._generator.generate(self.params.color, self.params.amplitude, n_samples)
        return np.asarray(values, dtype=np.float32)

    def reset(self) -> None:
        """Reset RNG and filters so the next samples exactly replay."""
        self._generator.reset()


def _wrap_azimuth_deg(azimuth_deg: float) -> float:
    """Fold an arbitrary azimuth in degrees into ``[-180.0, 180.0]``."""
    if not math.isfinite(azimuth_deg):
        return 0.0
    rem = math.fmod(azimuth_deg + 180.0, 360.0)
    if rem < 0.0:
        rem += 360.0
    wrapped = rem - 180.0
    if wrapped == -180.0 and azimuth_deg > 0.0:
        wrapped = 180.0
    return 0.0 if wrapped == 0.0 else wrapped


def _spatial_itd(azimuth_deg: float) -> float:
    """Woodworth spherical-head ITD in seconds, symmetric front/back across ``+-90`` degrees."""
    wrapped_deg = _wrap_azimuth_deg(azimuth_deg)
    abs_deg = abs(wrapped_deg)
    lateral_deg = min(abs_deg, 180.0 - abs_deg)
    if lateral_deg == 0.0:
        return 0.0
    lateral_rad = math.radians(lateral_deg)
    mag = (_HEAD_RADIUS_M / _SPEED_OF_SOUND_M_S) * (lateral_rad + math.sin(lateral_rad))
    return math.copysign(mag, wrapped_deg)


def _spatial_ild(azimuth_deg: float, frequency_hz: float) -> tuple[float, float]:
    """Frequency-dependent interaural level difference aligned with wrapped azimuth."""
    if not math.isfinite(azimuth_deg) or not math.isfinite(frequency_hz):
        return 1.0, 1.0
    wrapped_deg = _wrap_azimuth_deg(azimuth_deg)
    abs_deg = abs(wrapped_deg)
    lateral_deg = min(abs_deg, 180.0 - abs_deg)
    if lateral_deg == 0.0:
        return 1.0, 1.0
    ild_factor = min(max((frequency_hz - 500.0) / 1500.0, 0.0), 1.0)
    shadow = ild_factor * 0.3 * math.sin(math.radians(lateral_deg))
    return (1.0 - shadow, 1.0) if wrapped_deg > 0.0 else (1.0, 1.0 - shadow)


def _spatial_distance_gain(distance: float) -> float:
    """Inverse-distance attenuation capped at unity, defaulting ``NaN`` to unity."""
    if math.isnan(distance):
        return 1.0
    return min(1.0 / max(distance, _MIN_DISTANCE_M), 1.0)


class _PythonSpatialProcessor:
    """Stateful NumPy mirror of ``SpatialProcessor`` with Woodworth fractional-delay ring."""

    def __init__(self, sample_rate: int = DEFAULT_SAMPLE_RATE):
        """Validate the spatial sample rate and allocate history for the maximum ear delay."""
        if sample_rate <= 0 or sample_rate > _MAX_SPATIAL_SAMPLE_RATE_HZ:
            raise ValueError(
                f"sample_rate must lie in 1..={_MAX_SPATIAL_SAMPLE_RATE_HZ}, got {sample_rate}"
            )
        self._sample_rate = sample_rate
        self._max_delay_samples = int(math.ceil(_MAX_WOODWORTH_ITD_S * float(sample_rate)))
        self._history_len = self._max_delay_samples + 1
        self._history = np.zeros(self._history_len, dtype=np.float32)

    def reset(self) -> None:
        """Clear fractional-delay history so streaming resumes from silence."""
        self._history.fill(np.float32(0.0))

    def process(
        self,
        mono: npt.NDArray[np.floating[Any]],
        azimuth: float,
        elevation: float,
        distance: float,
        frequency_hz: float,
    ) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]:
        """Stream a mono chunk through the fractional-delay ring, matching Rust bit-for-bit."""
        del elevation
        mono_f32 = np.asarray(mono, dtype=np.float32)
        mono_clean = np.where(np.isfinite(mono_f32), mono_f32, np.float32(0.0)).astype(
            np.float32, copy=False
        )
        n = len(mono_clean)
        itd = _spatial_itd(float(azimuth))
        delay_samples = min(abs(itd) * float(self._sample_rate), float(self._max_delay_samples))
        int_delay = int(math.floor(delay_samples))
        frac = delay_samples - float(int_delay)

        gain_l, gain_r = _spatial_ild(float(azimuth), float(frequency_hz))
        dist_gain = _spatial_distance_gain(float(distance))
        gl = np.float32(gain_l * dist_gain)
        gr = np.float32(gain_r * dist_gain)

        padded = np.concatenate((self._history, mono_clean))
        self._history = padded[-self._history_len :].copy()

        if itd == 0.0:
            return (mono_clean * gl).astype(np.float32, copy=True), (mono_clean * gr).astype(
                np.float32, copy=True
            )

        h = self._history_len
        s0 = padded[h - int_delay : h - int_delay + n].astype(np.float64)
        s1 = padded[h - int_delay - 1 : h - int_delay - 1 + n].astype(np.float64)
        delayed = (s0 * (1.0 - frac) + s1 * frac).astype(np.float32)
        if itd > 0.0:
            return (delayed * gl).astype(np.float32, copy=False), (mono_clean * gr).astype(
                np.float32, copy=True
            )
        return (mono_clean * gl).astype(np.float32, copy=True), (delayed * gr).astype(
            np.float32, copy=False
        )


class SpatialStream:
    """Continuous stereo spatialiser preserving Woodworth fractional-delay history across chunks."""

    def __init__(self, params: SpatialParams, sample_rate: int = DEFAULT_SAMPLE_RATE):
        """Start a stateful spatial stream on the compiled engine or the NumPy mirror."""
        if sample_rate <= 0 or sample_rate > _MAX_SPATIAL_SAMPLE_RATE_HZ:
            raise ValueError(
                f"sample_rate must lie in 1..={_MAX_SPATIAL_SAMPLE_RATE_HZ}, got {sample_rate}"
            )
        self.params = params
        self.sample_rate = sample_rate
        self._processor: Any = (
            RustSpatialProcessor(sample_rate) if _HAS_RUST else _PythonSpatialProcessor(sample_rate)
        )

    def process(
        self,
        mono: npt.NDArray[np.floating[Any]],
        params: SpatialParams | None = None,
    ) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]:
        """Render the next mono chunk continuously using ``params`` or the stream default."""
        active = self.params if params is None else params
        mono_f32 = np.asarray(mono, dtype=np.float32)
        if isinstance(self._processor, _PythonSpatialProcessor):
            return self._processor.process(
                mono_f32,
                active.azimuth,
                active.elevation,
                active.distance,
                active.frequency_hz,
            )
        left, right = self._processor.process(
            mono_f32.tolist(),
            active.azimuth,
            active.elevation,
            active.distance,
            active.frequency_hz,
        )
        return np.asarray(left, dtype=np.float32), np.asarray(right, dtype=np.float32)

    def reset(self) -> None:
        """Clear fractional-delay history so the stream resumes from silence."""
        self._processor.reset()


def _python_spatialize(
    mono: npt.NDArray[np.floating[Any]],
    params: SpatialParams,
    sample_rate: int,
) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]:
    """Mirror ``SpatialProcessor::spatialize`` with wrapped Woodworth ITD and fractional delay."""
    return _PythonSpatialProcessor(sample_rate).process(
        mono,
        params.azimuth,
        params.elevation,
        params.distance,
        params.frequency_hz,
    )


class AudioSynthesizer:
    """Facade for Rust-accelerated and NumPy audio generators."""

    def __init__(self, sample_rate: int = DEFAULT_SAMPLE_RATE):
        """Bind generators to ``sample_rate``, refusing a non-positive rate."""
        if sample_rate <= 0:
            raise ValueError(f"sample_rate must be positive, got {sample_rate}")
        self.sample_rate = sample_rate
        self._binaural = RustBinauralGenerator(sample_rate) if _HAS_RUST else None
        self._isochronic = RustIsochronicGenerator(sample_rate) if _HAS_RUST else None
        self._spatial = RustSpatialProcessor(sample_rate) if _HAS_RUST else None

    def _num_samples(self, duration_s: float) -> int:
        """Convert a finite positive duration to a whole sample count at the current rate."""
        if not np.isfinite(duration_s) or duration_s <= 0.0:
            raise ValueError(f"duration_s must be a positive finite value, got {duration_s}")
        return int(duration_s * self.sample_rate)

    def binaural(
        self, params: BinauralParams, duration_s: float
    ) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]:
        """Render a binaural beat as (left, right) with the engine's wavetable generator."""
        n = self._num_samples(duration_s)
        if self._binaural is not None:
            left, right = self._binaural.generate(
                params.carrier_hz, params.beat_hz, params.amplitude, params.phase_offset, n
            )
            return np.asarray(left, dtype=np.float32), np.asarray(right, dtype=np.float32)

        return lut_binaural(
            carrier_hz=params.carrier_hz,
            beat_hz=params.beat_hz,
            amplitude=params.amplitude,
            phase_offset=params.phase_offset,
            sample_rate=self.sample_rate,
            start=0,
            stop=n,
        )

    def monaural(self, params: MonauralParams, duration_s: float) -> npt.NDArray[np.float32]:
        """Monaural beat: two carriers summed into a single physical channel.

        Unlike a binaural beat (a separate carrier per ear, where the beat is
        constructed in the brainstem), a monaural beat sums both carriers
        acoustically so the beat envelope is physically present and audible to
        either ear alone. The two carriers come from the binaural generator
        (Rust fast path / NumPy floor), then are summed and normalised.
        """
        left, right = self.binaural(
            BinauralParams(
                carrier_hz=params.carrier_hz,
                beat_hz=params.beat_hz,
                amplitude=1.0,
                phase_offset=params.phase_offset,
            ),
            duration_s,
        )
        summed = left.astype(np.float64, copy=False) + right.astype(np.float64, copy=False)
        return _normalize_to_amplitude(summed, params.amplitude)

    def isochronic(self, params: IsochronicParams, duration_s: float) -> npt.NDArray[np.float32]:
        """Render a mono isochronic tone with the engine's pulse envelope."""
        n = self._num_samples(duration_s)
        edge_samples = params.resolved_edge_samples(self.sample_rate)
        if self._isochronic is not None:
            buf = self._isochronic.generate(
                params.carrier_hz,
                params.pulse_hz,
                params.amplitude,
                params.duty_cycle,
                edge_samples,
                n,
            )
            return np.asarray(buf, dtype=np.float32)

        return lut_isochronic(
            carrier_hz=params.carrier_hz,
            pulse_hz=params.pulse_hz,
            amplitude=params.amplitude,
            duty_cycle=params.duty_cycle,
            edge_samples=edge_samples,
            sample_rate=self.sample_rate,
            start=0,
            stop=n,
        )

    def noise(self, params: NoiseParams, duration_s: float) -> npt.NDArray[np.float32]:
        """Render ``duration_s`` of coloured noise from a fresh stream."""
        n = self._num_samples(duration_s)
        return NoiseStream(params, sample_rate=self.sample_rate).generate(n)

    def spatialize(
        self, mono: npt.NDArray[np.floating[Any]], params: SpatialParams
    ) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]:
        """Place a mono signal at ``params``' direction and distance as (left, right)."""
        if self._spatial is not None:
            left, right = self._spatial.spatialize(
                np.asarray(mono, dtype=np.float32),
                params.azimuth,
                params.elevation,
                params.distance,
                params.frequency_hz,
            )
            return np.asarray(left, dtype=np.float32), np.asarray(right, dtype=np.float32)

        return _python_spatialize(np.asarray(mono, dtype=np.float32), params, self.sample_rate)

    def generate_chaos(self, params: ChaosParams, duration_s: float) -> npt.NDArray[np.float32]:
        """Return the attractor's modulation signal for ``duration_s``."""
        n = self._num_samples(duration_s)
        if not _HAS_RUST:
            from fluctara.audio import chaos as chaos_floor

            return chaos_floor.chaos_modulation(
                params.attractor_type, params.dt, params.initial_state, n
            )
        engine = RustChaosEngine(params.attractor_type, params.dt)
        if params.initial_state:
            engine.set_state(*params.initial_state)
        return np.array(engine.generate_modulation(n), dtype=np.float32)

    def binaural_chaos(
        self, params: BinauralParams, chaos: ChaosParams, intensity: float, duration_s: float
    ) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]:
        """Render a binaural beat whose level follows the attractor by ``intensity``."""
        if not _HAS_RUST:
            from fluctara.audio import chaos as chaos_floor

            n = self._num_samples(duration_s)
            mod_amp = chaos_floor.chaos_amplitude(
                chaos.attractor_type, chaos.dt, chaos.initial_state, params.amplitude, intensity, n
            )
            t = np.arange(n, dtype=np.float64) / float(self.sample_rate)
            phase = float(params.phase_offset)
            left = mod_amp * np.sin(2.0 * np.pi * params.carrier_hz * t + phase)
            right = mod_amp * np.sin(2.0 * np.pi * (params.carrier_hz + params.beat_hz) * t + phase)
            return left.astype(np.float32), right.astype(np.float32)
        engine = RustBinauralGenerator(self.sample_rate)
        c_engine = RustChaosEngine(chaos.attractor_type, chaos.dt)
        if chaos.initial_state:
            c_engine.set_state(*chaos.initial_state)
        chaos_left, chaos_right = engine.generate_chaos_modulated(
            params.carrier_hz,
            params.beat_hz,
            params.amplitude,
            params.phase_offset,
            c_engine,
            intensity,
            int(self.sample_rate * duration_s),
        )
        return np.array(chaos_left, dtype=np.float32), np.array(chaos_right, dtype=np.float32)

    def isochronic_chaos(
        self, params: IsochronicParams, chaos: ChaosParams, intensity: float, duration_s: float
    ) -> npt.NDArray[np.float32]:
        """Render an isochronic tone whose level follows the attractor by ``intensity``."""
        edge_samples = params.resolved_edge_samples(self.sample_rate)
        if not _HAS_RUST:
            from fluctara.audio import chaos as chaos_floor

            n = self._num_samples(duration_s)
            mod_amp = chaos_floor.chaos_amplitude(
                chaos.attractor_type, chaos.dt, chaos.initial_state, params.amplitude, intensity, n
            )
            # carrier × pulse envelope at unit amplitude, then per-sample chaos gain.
            base = _python_isochronic(
                IsochronicParams(
                    carrier_hz=params.carrier_hz,
                    pulse_hz=params.pulse_hz,
                    amplitude=1.0,
                    duty_cycle=params.duty_cycle,
                    edge_samples=edge_samples,
                ),
                n,
                self.sample_rate,
            )
            return (mod_amp * base.astype(np.float64)).astype(np.float32)
        engine = RustIsochronicGenerator(self.sample_rate)
        c_engine = RustChaosEngine(chaos.attractor_type, chaos.dt)
        if chaos.initial_state:
            c_engine.set_state(*chaos.initial_state)
        mono = engine.generate_chaos_modulated(
            params.carrier_hz,
            params.pulse_hz,
            params.amplitude,
            params.duty_cycle,
            edge_samples,
            c_engine,
            intensity,
            int(self.sample_rate * duration_s),
        )
        return np.array(mono, dtype=np.float32)

    def ai_soundscape(
        self, params: GenerativeParams, carrier_hz: float, beat_hz: float, duration_s: float
    ) -> npt.NDArray[np.float32]:
        """Render model output only when it matches the requested audio contract.

        Parameters
        ----------
        params : GenerativeParams
            Server-selected model path and latent dimension.
        carrier_hz : float
            Conditioning inputs forwarded to the native model adapter.
        beat_hz : float
            Conditioning inputs forwarded to the native model adapter.
        duration_s : float
            Required duration in seconds at this synthesizer's sample rate.

        Returns
        -------
        npt.NDArray[np.float32]
            Finite mono float32 samples of exactly the requested duration.

        Raises
        ------
        RuntimeError
            Model or native engine is unavailable, inference fails, or output is
            empty, non-finite (both refused by the native engine) or of another length.
        """
        if not _HAS_RUST:
            raise RuntimeError("fluctara_engine not available")
        engine = RustGenerativeEngine(
            params.model_path,
            params.latent_dim,
            self.sample_rate,
            expected_sha256=params.expected_sha256,
        )
        latent = engine.create_latent(carrier_hz, beat_hz, 0.0)
        rendered = np.array(engine.generate(latent), dtype=np.float32)
        if rendered.size != self._num_samples(duration_s):
            raise RuntimeError("Generative model output does not match the requested duration")
        return rendered

    def mix_multichannel(
        self, params: MixerParams, duration_s: float
    ) -> dict[str, npt.NDArray[np.float32]]:
        """Render each carrier to its own channel, keyed and ordered by carrier.

        A binaural carrier gives ``ch_i_L`` and ``ch_i_R``, an isochronic carrier ``ch_i``.
        The compiled mixer returns its channels in hash order; they are returned here in
        carrier order so an archive of them is the same for the same request.
        """
        n = self._num_samples(duration_s)
        carriers = mixer_carriers(params.carriers, sample_rate=self.sample_rate)
        if _HAS_RUST:
            mixer = RustMultiCarrierMixer(
                carriers=params.carriers,
                sample_rate=self.sample_rate,
                master_amplitude=params.master_amplitude,
                ramp_seconds=params.ramp_seconds,
            )
            raw_map = mixer.generate_multichannel(n)
            return {
                name: np.asarray(raw_map[name], dtype=np.float32)
                for name in channel_names(carriers)
            }
        return mixer_channels(
            carriers,
            sample_rate=self.sample_rate,
            master_amplitude=params.master_amplitude,
            start=0,
            stop=n,
        )

    def mix(
        self, params: MixerParams, duration_s: float
    ) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]:
        """Render the compiled multi-carrier mixer's stereo mix; no carriers give silence."""
        n = self._num_samples(duration_s)
        if _HAS_RUST:
            if params.normalisation_mode == "rms":
                mixer = RustMultiCarrierMixer(
                    params.carriers,
                    self.sample_rate,
                    params.master_amplitude,
                    params.ramp_seconds,
                )
            else:
                mixer = RustMultiCarrierMixer(
                    params.carriers,
                    self.sample_rate,
                    params.master_amplitude,
                    params.ramp_seconds,
                    params.normalisation_mode,
                )
            left, right = mixer.generate(n)
            return np.asarray(left, dtype=np.float32), np.asarray(right, dtype=np.float32)
        return mixer_stereo(
            mixer_carriers(params.carriers, sample_rate=self.sample_rate),
            sample_rate=self.sample_rate,
            master_amplitude=params.master_amplitude,
            ramp_seconds=params.ramp_seconds,
            frames=n,
            start=0,
            stop=n,
            normalisation_mode=params.normalisation_mode,
        )

    def environmental_mix(
        self,
        carrier_channels: Sequence[npt.NDArray[np.floating[Any]]],
        params: EnvironmentalMixParams,
        *,
        sample_budget: int = 2_000_000,
    ) -> tuple[list[npt.NDArray[np.float32]], list[npt.NDArray[np.float32]], dict[str, Any]]:
        """Apply the authoritative Rust environmental bus and return its receipt.

        There is intentionally no NumPy substitute: the receipt identifies one
        exact DSP implementation, and silently falling back would make its
        algorithm/version claim false.

        ``sample_budget`` limits total planar input samples before conversion to
        Python lists. The default remains 2,000,000; explicit offline measurement
        callers may request at most 3,840,000 (forty seconds of stereo at 48 kHz).
        """
        if type(sample_budget) is not int or not 1 <= sample_budget <= 3_840_000:
            raise RequestRefusal("sample_budget must be an integer in 1..=3,840,000")
        if not carrier_channels:
            raise RequestRefusal("at least one carrier channel is required")
        planar = [np.asarray(channel, dtype=np.float32) for channel in carrier_channels]
        frame_count = int(planar[0].size)
        if frame_count <= 0 or any(channel.ndim != 1 for channel in planar):
            raise RequestRefusal("carrier channels must be non-empty one-dimensional arrays")
        if any(channel.size != frame_count for channel in planar):
            raise RequestRefusal("carrier channels must have identical frame counts")
        if frame_count * len(planar) > sample_budget:
            raise RequestRefusal("environmental mix exceeds the Python boundary sample budget")
        if any(not np.isfinite(channel).all() for channel in planar):
            raise RequestRefusal("carrier channels must contain only finite samples")

        try:
            from fluctara_engine import py_mix_environmental_soundscape
        except ImportError as exc:
            raise RuntimeError(
                "authoritative environmental mixer unavailable; rebuild fluctara_engine"
            ) from exc

        source_doc: dict[str, Any] = {
            "kind": params.source.kind,
            "source_id": params.source.source_id,
            "source_version": params.source.source_version,
            "seed": params.source.seed,
        }
        if params.source.granular is not None:
            source_doc["granular"] = {
                "library_id": params.source.granular.library_id,
                "library_version": params.source.granular.library_version,
                "library_samples_sha256": params.source.granular.library_samples_sha256,
                "grain_frames": params.source.granular.grain_frames,
                "overlap": params.source.granular.overlap,
            }
        config: dict[str, Any] = {
            "schema_version": "fluctara.environmental_mix.v1",
            "source": source_doc,
            "sample_rate_hz": self.sample_rate,
            "start_frame": params.start_frame,
            "frame_count": frame_count,
            "carrier_gain_db": params.carrier_gain_db,
            "bed_gain_db": params.bed_gain_db,
            "true_peak_ceiling_dbtp": params.true_peak_ceiling_dbtp,
            "channel_map": params.channel_map,
            "bed_routes": params.bed_routes,
            "probes": [
                {
                    "probe_id": probe.probe_id,
                    "kind": probe.kind,
                    "channels": probe.channels,
                    "carrier_hz": probe.carrier_hz,
                    "secondary_carrier_hz": probe.secondary_carrier_hz,
                    "modulation_hz": probe.modulation_hz,
                    "spectral_half_width_hz": probe.spectral_half_width_hz,
                    "min_spectral_margin_db": probe.min_spectral_margin_db,
                    "min_temporal_margin_db": probe.min_temporal_margin_db,
                }
                for probe in params.probes
            ],
            "crossfade": params.crossfade,
        }
        if params.bed_to_carrier_ratio_db is not None:
            config["bed_to_carrier_ratio_db"] = params.bed_to_carrier_ratio_db
        config_json = json.dumps(config, allow_nan=False, separators=(",", ":"), sort_keys=True)
        output, environmental, receipt_json = py_mix_environmental_soundscape(
            [channel.tolist() for channel in planar], config_json
        )
        receipt = json.loads(receipt_json)
        return (
            [np.asarray(channel, dtype=np.float32) for channel in output],
            [np.asarray(channel, dtype=np.float32) for channel in environmental],
            cast(dict[str, Any], receipt),
        )

    def granular_environmental_mix(
        self,
        carrier_channels: Sequence[npt.NDArray[np.floating[Any]]],
        params: EnvironmentalMixParams,
        *,
        library_manifest_json: str,
        library_samples: npt.NDArray[np.floating[Any]],
        previous_library_manifest_json: str | None = None,
        previous_library_samples: npt.NDArray[np.floating[Any]] | None = None,
        ultrasonic_bed_guard: bool = False,
        sample_budget: int = 2_000_000,
    ) -> tuple[list[npt.NDArray[np.float32]], list[npt.NDArray[np.float32]], dict[str, Any]]:
        """Mix planar carrier PCM with a verified in-memory granular bed via Rust.

        Parameters
        ----------
        carrier_channels : Sequence[npt.NDArray[np.floating[Any]]]
            Planar finite float arrays of equal length.
        params : EnvironmentalMixParams
            Environmental mix configuration whose source declares granular parameters
            (and optionally ``bed_to_carrier_ratio_db``).
        library_manifest_json : str
            Canonical UTF-8 JSON manifest of the verified current grain library.
        library_samples : npt.NDArray[np.floating[Any]]
            Mono float32 samples of the verified current grain library.
        previous_library_manifest_json : str | None
            Optional UTF-8 JSON manifest for a distinct crossfade previous library.
        previous_library_samples : npt.NDArray[np.floating[Any]] | None
            Optional mono float32 samples for a distinct crossfade previous library.
        ultrasonic_bed_guard : bool
            When True, applies the linear-phase ultrasonic low-pass bed guard.
        sample_budget : int
            Maximum total planar carrier samples accepted at the Python boundary.

        Returns
        -------
        list[npt.NDArray[np.float32]]
            Composite audio channels.
        list[npt.NDArray[np.float32]]
            Routed environmental channels.
        dict[str, Any]
            Parsed mixing receipt.

        Raises
        ------
        RuntimeError
            The native granular mixer is unavailable.
        ValueError
            The sample budget or input buffers fail validation.
        """
        if type(sample_budget) is not int or not 1 <= sample_budget <= 3_840_000:
            raise ValueError("sample_budget must be an integer in 1..=3,840,000")
        if not carrier_channels:
            raise ValueError("at least one carrier channel is required")
        planar = [np.asarray(channel, dtype=np.float32) for channel in carrier_channels]
        frame_count = int(planar[0].size)
        if frame_count <= 0 or any(channel.ndim != 1 for channel in planar):
            raise ValueError("carrier channels must be non-empty one-dimensional arrays")
        if any(channel.size != frame_count for channel in planar):
            raise ValueError("carrier channels must have identical frame counts")
        if frame_count * len(planar) > sample_budget:
            raise ValueError("environmental mix exceeds the Python boundary sample budget")
        if any(not np.isfinite(channel).all() for channel in planar):
            raise ValueError("carrier channels must contain only finite samples")
        current_samples = np.asarray(library_samples, dtype=np.float32)
        if current_samples.ndim != 1 or current_samples.size == 0:
            raise ValueError("library_samples must be a non-empty one-dimensional array")
        if (previous_library_manifest_json is None) != (previous_library_samples is None):
            raise ValueError("previous library manifest and samples must be supplied together")
        prev_samples_list: list[float] | None = None
        if previous_library_samples is not None:
            prev_arr = np.asarray(previous_library_samples, dtype=np.float32)
            if prev_arr.ndim != 1 or prev_arr.size == 0:
                raise ValueError(
                    "previous_library_samples must be a non-empty one-dimensional array"
                )
            prev_samples_list = prev_arr.tolist()
        try:
            from fluctara_engine import py_mix_granular_soundscape
        except ImportError as exc:
            raise RuntimeError(
                "authoritative granular mixer unavailable; rebuild fluctara_engine"
            ) from exc

        source_doc: dict[str, Any] = {
            "kind": params.source.kind,
            "source_id": params.source.source_id,
            "source_version": params.source.source_version,
            "seed": params.source.seed,
        }
        if params.source.granular is not None:
            source_doc["granular"] = {
                "library_id": params.source.granular.library_id,
                "library_version": params.source.granular.library_version,
                "library_samples_sha256": params.source.granular.library_samples_sha256,
                "grain_frames": params.source.granular.grain_frames,
                "overlap": params.source.granular.overlap,
            }
        config: dict[str, Any] = {
            "schema_version": "fluctara.environmental_mix.v1",
            "source": source_doc,
            "sample_rate_hz": self.sample_rate,
            "start_frame": params.start_frame,
            "frame_count": frame_count,
            "carrier_gain_db": params.carrier_gain_db,
            "bed_gain_db": params.bed_gain_db,
            "true_peak_ceiling_dbtp": params.true_peak_ceiling_dbtp,
            "channel_map": params.channel_map,
            "bed_routes": params.bed_routes,
            "probes": [
                {
                    "probe_id": probe.probe_id,
                    "kind": probe.kind,
                    "channels": probe.channels,
                    "carrier_hz": probe.carrier_hz,
                    "secondary_carrier_hz": probe.secondary_carrier_hz,
                    "modulation_hz": probe.modulation_hz,
                    "spectral_half_width_hz": probe.spectral_half_width_hz,
                    "min_spectral_margin_db": probe.min_spectral_margin_db,
                    "min_temporal_margin_db": probe.min_temporal_margin_db,
                }
                for probe in params.probes
            ],
            "crossfade": params.crossfade,
        }
        if params.bed_to_carrier_ratio_db is not None:
            config["bed_to_carrier_ratio_db"] = params.bed_to_carrier_ratio_db
        config_json = json.dumps(config, allow_nan=False, separators=(",", ":"), sort_keys=True)
        previous_pair: tuple[str, list[float]] | None = (
            (previous_library_manifest_json, prev_samples_list)
            if previous_library_manifest_json is not None and prev_samples_list is not None
            else None
        )
        output, environmental, receipt_json = py_mix_granular_soundscape(
            [channel.tolist() for channel in planar],
            config_json,
            library_manifest_json,
            current_samples.tolist(),
            previous_pair,
            ultrasonic_bed_guard,
        )
        receipt = json.loads(receipt_json)
        return (
            [np.asarray(channel, dtype=np.float32) for channel in output],
            [np.asarray(channel, dtype=np.float32) for channel in environmental],
            cast(dict[str, Any], receipt),
        )

    def render_grains_native(
        self,
        samples: npt.NDArray[np.floating[Any]],
        clips: list[tuple[int, int]],
        grain_frames: int,
        overlap: int,
        seed: int,
        start_frame: int,
        frame_count: int,
    ) -> npt.NDArray[np.float32]:
        """Render a deterministic granular span through the compiled Rust kernel."""
        mono = np.asarray(samples, dtype=np.float32)
        if mono.ndim != 1 or mono.size == 0:
            raise ValueError("samples must be a non-empty one-dimensional array")
        try:
            from fluctara_engine import py_render_grains
        except ImportError as exc:
            raise RuntimeError(
                "authoritative granular renderer unavailable; rebuild fluctara_engine"
            ) from exc
        rendered = py_render_grains(
            mono,
            clips,
            (grain_frames, overlap),
            seed,
            start_frame,
            frame_count,
        )
        return np.asarray(rendered, dtype=np.float32)

    def procedural_soundscape_asset(
        self, params: ProceduralSoundscapeAssetParams
    ) -> tuple[npt.NDArray[np.float32], dict[str, Any]]:
        """Build one governed procedural asset through the authoritative Rust seam."""
        if params.start_frame < 0:
            raise ValueError("start_frame must be non-negative")
        if params.frame_count <= 0 or params.frame_count > 2_000_000:
            raise ValueError("frame_count must be in 1..=2,000,000")
        try:
            from fluctara_engine import py_build_procedural_soundscape_asset
        except ImportError as exc:
            raise RuntimeError(
                "authoritative procedural soundscape library unavailable; rebuild fluctara_engine"
            ) from exc
        request = {
            "schema_version": "fluctara.soundscape-build.v1",
            "source_id": params.source_id,
            "source_version": params.source_version,
            "sample_rate_hz": self.sample_rate,
            "start_frame": params.start_frame,
            "frame_count": params.frame_count,
        }
        request_json = json.dumps(request, allow_nan=False, separators=(",", ":"), sort_keys=True)
        samples, manifest_json = py_build_procedural_soundscape_asset(request_json)
        pcm = np.asarray(samples, dtype=np.float32)
        if pcm.ndim != 1 or pcm.size != params.frame_count or not np.isfinite(pcm).all():
            raise RuntimeError("authoritative soundscape build returned invalid PCM")
        manifest = json.loads(manifest_json)
        if not isinstance(manifest, dict):
            raise RuntimeError("authoritative soundscape build returned invalid manifest")
        return pcm, cast(dict[str, Any], manifest)

    def monaural_native(
        self, params: MonauralParams, duration_s: float
    ) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]:
        """Render a coherent symmetric monaural beat via the native Rust generator.

        Parameters
        ----------
        params : MonauralParams
            Carrier centre frequency, beat rate, and peak amplitude.
        duration_s : float
            Duration in seconds at this synthesizer's sample rate.

        Returns
        -------
        npt.NDArray[np.float32]
            Left monaural samples.
        npt.NDArray[np.float32]
            Right samples identical to the left.
        """
        n = self._num_samples(duration_s)
        if _HAS_RUST:
            from fluctara_engine import RustMonauralBeatGenerator

            gen = RustMonauralBeatGenerator(
                self.sample_rate,
                params.carrier_hz,
                params.beat_hz,
                params.amplitude,
            )
            left, right = gen.generate_stereo(n)
            return np.asarray(left, dtype=np.float32), np.asarray(right, dtype=np.float32)

        t = np.arange(n, dtype=np.float64) / float(self.sample_rate)
        f1 = params.carrier_hz - 0.5 * params.beat_hz
        f2 = params.carrier_hz + 0.5 * params.beat_hz
        wave = (
            0.5 * params.amplitude * (np.sin(2.0 * np.pi * f1 * t) + np.sin(2.0 * np.pi * f2 * t))
        ).astype(np.float32)
        return wave, wave.copy()

    def spatial_am(
        self,
        left: npt.NDArray[np.floating[Any]],
        right: npt.NDArray[np.floating[Any]],
        params: SpatialAmParams,
    ) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]:
        """Apply phase-locked raised-cosine Spatial-AM envelope modulation to stereo PCM.

        Parameters
        ----------
        left : npt.NDArray[np.floating[Any]]
            Equal-length 1-D stereo PCM arrays.
        right : npt.NDArray[np.floating[Any]]
            Equal-length 1-D stereo PCM arrays.
        params : SpatialAmParams
            Modulation frequency, depth, and interaural envelope phase offset.

        Returns
        -------
        npt.NDArray[np.float32]
            Modulated left channel.
        npt.NDArray[np.float32]
            Modulated right channel.

        Raises
        ------
        ValueError
            The channels are not equal-length one-dimensional buffers.
        """
        l_arr = np.asarray(left, dtype=np.float32)
        r_arr = np.asarray(right, dtype=np.float32)
        if l_arr.shape != r_arr.shape or l_arr.ndim != 1:
            raise ValueError("left and right buffers must be 1-D with equal length")
        if _HAS_RUST:
            from fluctara_engine import RustSpatialAmProcessor

            proc = RustSpatialAmProcessor(
                self.sample_rate,
                params.mod_hz,
                params.depth,
                params.interaural_phase_offset_rad,
            )
            out_l, out_r = proc.process_stereo(l_arr, r_arr)
            return np.asarray(out_l, dtype=np.float32), np.asarray(out_r, dtype=np.float32)

        n = int(l_arr.size)
        phase = (
            2.0 * np.pi * params.mod_hz * (np.arange(n, dtype=np.float64) / float(self.sample_rate))
        )
        env_l = (1.0 - params.depth) + params.depth * 0.5 * (1.0 + np.cos(phase))
        env_r = (1.0 - params.depth) + params.depth * 0.5 * (
            1.0 + np.cos(phase + params.interaural_phase_offset_rad)
        )
        return (
            (l_arr.astype(np.float64) * env_l).astype(np.float32),
            (r_arr.astype(np.float64) * env_r).astype(np.float32),
        )

    def virtual_bass(
        self,
        left: npt.NDArray[np.floating[Any]],
        right: npt.NDArray[np.floating[Any]],
        params: VirtualBassParams,
    ) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]:
        """Process stereo PCM with the opt-in missing-fundamental virtual-bass engine.

        Parameters
        ----------
        left : npt.NDArray[np.floating[Any]]
            Equal-length 1-D stereo PCM arrays.
        right : npt.NDArray[np.floating[Any]]
            Equal-length 1-D stereo PCM arrays.
        params : VirtualBassParams
            Virtual-bass enable, Linkwitz-Riley crossover, upper bound, and mix settings.

        Returns
        -------
        npt.NDArray[np.float32]
            Processed left channel, unchanged when disabled.
        npt.NDArray[np.float32]
            Processed right channel, unchanged when disabled.

        Raises
        ------
        ValueError
            The channels are not equal-length one-dimensional buffers.
        """
        l_arr = np.asarray(left, dtype=np.float32)
        r_arr = np.asarray(right, dtype=np.float32)
        if l_arr.shape != r_arr.shape or l_arr.ndim != 1:
            raise ValueError("left and right buffers must be 1-D with equal length")
        if not params.enabled:
            return l_arr.copy(), r_arr.copy()
        _require_rust()
        from fluctara_engine import RustVirtualBassProcessor

        proc = RustVirtualBassProcessor(
            self.sample_rate,
            params.enabled,
            params.crossover_hz,
            params.upper_band_hz,
            params.mix,
            params.high_pass_sub,
        )
        out_l, out_r = proc.process_stereo(l_arr, r_arr)
        return np.asarray(out_l, dtype=np.float32), np.asarray(out_r, dtype=np.float32)

    def limit_true_peak(
        self,
        left: npt.NDArray[np.floating[Any]],
        right: npt.NDArray[np.floating[Any]],
        *,
        ceiling_dbtp: float = -1.0,
        lookahead_ms: float = 5.0,
        release_ms: float = 50.0,
    ) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]:
        """Apply latency-compensated lookahead true-peak limiting to stereo PCM.

        Parameters
        ----------
        left : npt.NDArray[np.floating[Any]]
            Equal-length 1-D stereo PCM arrays.
        right : npt.NDArray[np.floating[Any]]
            Equal-length 1-D stereo PCM arrays.
        ceiling_dbtp : float
            Maximum allowed true-peak ceiling in dBTP.
            Defaults to ``-1.0``.
        lookahead_ms : float
            Lookahead attack window in milliseconds.
            Defaults to ``5.0``.
        release_ms : float
            Exponential release time constant in milliseconds.
            Defaults to ``50.0``.

        Returns
        -------
        npt.NDArray[np.float32]
            Phase-aligned left samples bounded by the ceiling.
        npt.NDArray[np.float32]
            Phase-aligned right samples bounded by the ceiling.

        Raises
        ------
        ValueError
            The channels are not equal-length one-dimensional buffers.
        """
        l_arr = np.asarray(left, dtype=np.float32)
        r_arr = np.asarray(right, dtype=np.float32)
        if l_arr.shape != r_arr.shape or l_arr.ndim != 1:
            raise ValueError("left and right buffers must be 1-D with equal length")
        _require_rust()
        from fluctara_engine import py_limit_stereo_true_peak

        out_l, out_r = py_limit_stereo_true_peak(
            l_arr,
            r_arr,
            self.sample_rate,
            ceiling_dbtp,
            lookahead_ms,
            release_ms,
        )
        return np.asarray(out_l, dtype=np.float32), np.asarray(out_r, dtype=np.float32)

    def block_dc(
        self,
        left: npt.NDArray[np.floating[Any]],
        right: npt.NDArray[np.floating[Any]],
        *,
        cutoff_hz: float = 10.0,
    ) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]:
        """Apply the strictly phase-matched stereo 2nd-order Butterworth DC blocker.

        Parameters
        ----------
        left : npt.NDArray[np.floating[Any]]
            Equal-length 1-D stereo PCM arrays.
        right : npt.NDArray[np.floating[Any]]
            Equal-length 1-D stereo PCM arrays.
        cutoff_hz : float
            High-pass cutoff frequency in hertz applied identically to L and R.
            Defaults to ``10.0``.

        Returns
        -------
        npt.NDArray[np.float32]
            Filtered left channel.
        npt.NDArray[np.float32]
            Filtered right channel with zero interaural phase skew.

        Raises
        ------
        ValueError
            The channels are not equal-length one-dimensional buffers.
        """
        l_arr = np.asarray(left, dtype=np.float32)
        r_arr = np.asarray(right, dtype=np.float32)
        if l_arr.shape != r_arr.shape or l_arr.ndim != 1:
            raise ValueError("left and right buffers must be 1-D with equal length")
        _require_rust()
        from fluctara_engine import RustSymmetricDcBlocker

        dc = RustSymmetricDcBlocker(self.sample_rate, cutoff_hz)
        out_l, out_r = dc.process_stereo(l_arr, r_arr)
        return np.asarray(out_l, dtype=np.float32), np.asarray(out_r, dtype=np.float32)


def _pack_pcm24(samples: npt.NDArray[np.floating[Any]]) -> bytes:
    """Pack float32 samples into little-endian 24-bit signed PCM.

    The three little-endian bytes of each sample's two's-complement 24-bit value
    are extracted with vectorised shifts rather than a per-sample Python loop: at
    the audio routes' own limits (a 3600 s stereo render at 192 kHz is ~1.4e9
    samples) a Python loop would spin for minutes and block the worker, while the
    16- and 32-bit paths are already vectorised. ``astype(uint32) & 0xFFFFFF``
    keeps the low 24 bits of the two's-complement pattern, identical to the scalar
    ``int & 0xFFFFFF``.
    """
    clipped = np.clip(samples * 8388607.0, -8388608.0, 8388607.0).astype(np.int32)
    raw = clipped.astype(np.uint32) & 0xFFFFFF
    packed = np.empty((raw.size, 3), dtype=np.uint8)
    packed[:, 0] = (raw & 0xFF).astype(np.uint8)
    packed[:, 1] = ((raw >> 8) & 0xFF).astype(np.uint8)
    packed[:, 2] = ((raw >> 16) & 0xFF).astype(np.uint8)
    return packed.reshape(-1).tobytes()


def stereo_to_wav_bytes(
    left: npt.NDArray[np.floating[Any]],
    right: npt.NDArray[np.floating[Any]],
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    bit_depth: int = 16,
    info_chunk: bytes = b"",
) -> bytes:
    """Encode stereo float32 arrays as WAV.

    Supported bit depths:
        16 — signed 16-bit PCM (format tag 1)
        24 — signed 24-bit PCM (format tag 1)
        32 — IEEE 754 32-bit float (format tag 3)

    `info_chunk` is a complete RIFF chunk — build it with
    `fluctara.audio.tagging.riff_info_chunk` — written between `fmt ` and
    `data` so a reader meets the description before the samples. It must be
    deterministic: this file is hashed, and delivery addresses it by that hash.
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
    buf.write(struct.pack("<I", 36 + len(info_chunk) + data_size))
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
    buf.write(info_chunk)
    buf.write(b"data")
    buf.write(struct.pack("<I", data_size))
    buf.write(data_bytes)
    return buf.getvalue()


def mono_to_wav_bytes(
    mono: npt.NDArray[np.floating[Any]],
    sample_rate: int = DEFAULT_SAMPLE_RATE,
    bit_depth: int = 16,
) -> bytes:
    """Encode mono float32 array as WAV by duplicating to stereo."""
    return stereo_to_wav_bytes(mono, mono, sample_rate, bit_depth)
