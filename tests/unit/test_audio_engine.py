# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Audio Engine
"""Unit tests for the Python audio engine wrapper and WAV encoder."""

from __future__ import annotations

import hashlib
import struct
import time
from typing import Any, cast

import numpy as np
import pytest

from fluctara.audio import synthesizer as audio_engine_module
from fluctara.audio.synthesizer import (
    AudioSynthesizer,
    BinauralParams,
    ChaosParams,
    GenerativeParams,
    IsochronicParams,
    MixerParams,
    MonauralParams,
    NoiseParams,
    SpatialParams,
    SpatialStream,
    _normalize_to_amplitude,
    _python_isochronic,
    _python_noise,
    _python_spatialize,
    _PythonSpatialProcessor,
    _require_rust,
    mono_to_wav_bytes,
    stereo_to_wav_bytes,
)
from tests.fixtures.generative_onnx_models import FIXTURE_DIRECTORY as GENERATIVE_FIXTURES
from tests.fixtures.generative_onnx_models import host_lacks_onnx_instructions
from tests.unit._perf_budget import perf_budget


def _dominant_frequency(samples: np.ndarray, sample_rate: int) -> float:
    window = np.hanning(len(samples)).astype(np.float32)
    spectrum = np.fft.rfft(samples * window)
    bins = np.fft.rfftfreq(len(samples), d=1.0 / sample_rate)
    return float(bins[int(np.argmax(np.abs(spectrum)))])


def test_binaural_params_defaults() -> None:
    """Binaural defaults are a 400 Hz carrier, 10 Hz beat, 0.8 level and no offset."""
    p = BinauralParams()
    assert p.carrier_hz == 400.0
    assert p.beat_hz == 10.0
    assert p.amplitude == 0.8
    assert p.phase_offset == 0.0


def test_isochronic_params_defaults() -> None:
    """Isochronic defaults match the documented request defaults."""
    p = IsochronicParams()
    assert p.carrier_hz == 340.0
    assert p.pulse_hz == 40.0
    assert p.duty_cycle == 0.5
    assert p.edge_samples == 220


def test_noise_params_defaults() -> None:
    """Noise defaults are pink noise at 0.3 with seed 42."""
    p = NoiseParams()
    assert p.color == "pink"
    assert p.amplitude == 0.3
    assert p.seed == 42


def test_spatial_params_defaults() -> None:
    """A default source is straight ahead at unit distance."""
    p = SpatialParams()
    assert p.azimuth == 0.0
    assert p.distance == 1.0


def test_mixer_params_defaults() -> None:
    """A default mix has no carriers, 0.85 master level and a 2 s fade."""
    p = MixerParams()
    assert p.carriers == []
    assert p.master_amplitude == 0.85
    assert p.ramp_seconds == 2.0


def test_stereo_to_wav_bytes_valid_header() -> None:
    """The 16-bit encoder writes a valid RIFF/WAVE PCM header."""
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


def test_stereo_to_wav_bytes_correct_length() -> None:
    """The data chunk holds two 16-bit samples per frame."""
    n = 1000
    left = np.random.default_rng(0).standard_normal(n).astype(np.float32) * 0.5
    right = np.random.default_rng(1).standard_normal(n).astype(np.float32) * 0.5
    wav = stereo_to_wav_bytes(left, right, 44100)
    expected_size = 44 + n * 2 * 2  # header + stereo PCM16
    assert len(wav) == expected_size


def test_stereo_to_wav_bytes_clipping() -> None:
    """Samples beyond full scale clip to the 16-bit limits."""
    n = 100
    left = np.full(n, 2.0, dtype=np.float32)  # exceeds [-1, 1]
    right = np.full(n, -2.0, dtype=np.float32)
    wav = stereo_to_wav_bytes(left, right, 44100)
    # Extract PCM samples after 44-byte header
    pcm = np.frombuffer(wav[44:], dtype=np.int16)
    assert pcm.max() == 32767
    assert pcm.min() == -32768


def test_stereo_to_wav_bytes_192khz() -> None:
    """A 192 kHz render records its rate and byte rate in the header."""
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


def test_stereo_to_wav_bytes_24bit() -> None:
    """The 24-bit encoder writes a PCM header with three-byte samples."""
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


def _decode_pcm24_le(raw: bytes) -> np.ndarray:
    """Decode little-endian signed 24-bit PCM back to int32 sample values."""
    b = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 3).astype(np.int32)
    value = b[:, 0] | (b[:, 1] << 8) | (b[:, 2] << 16)
    return np.where(value >= 0x800000, value - 0x1000000, value)


def test_stereo_to_wav_bytes_24bit_sample_values_and_clipping() -> None:
    """24-bit samples are scaled, truncated and clipped as little-endian integers."""
    # Value-level check of the vectorised 24-bit packing: positive and negative
    # magnitudes, exact rails, and out-of-range clipping must all decode to the
    # same two's-complement little-endian integers the scalar quantiser produces.
    left = np.array([0.0, 0.5, -0.5, 2.0, -2.0], dtype=np.float32)
    right = np.array([1.0, -1.0, 0.25, -0.25, 1.0 / 8388607.0], dtype=np.float32)
    wav = stereo_to_wav_bytes(left, right, 44100, bit_depth=24)

    decoded = _decode_pcm24_le(wav[44:])
    interleaved = np.empty(left.size * 2, dtype=np.float32)
    interleaved[0::2] = left
    interleaved[1::2] = right
    expected = np.clip(interleaved * 8388607.0, -8388608.0, 8388607.0).astype(np.int32)

    assert np.array_equal(decoded, expected)
    # Spot-check the rails explicitly: +full, -full, and silence.
    assert decoded[interleaved == 2.0][0] == 8388607
    assert decoded[interleaved == -2.0][0] == -8388608
    assert decoded[interleaved == 0.0][0] == 0


def test_stereo_to_wav_bytes_32bit_float() -> None:
    """The 32-bit encoder writes IEEE float samples with format code 3."""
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


def test_stereo_to_wav_bytes_192khz_32bit() -> None:
    """A 192 kHz float render records its rate and four-byte samples."""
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


def test_stereo_to_wav_bytes_24bit_clipping() -> None:
    """24-bit samples beyond full scale clip to the 24-bit limits."""
    n = 50
    left = np.full(n, 2.0, dtype=np.float32)  # exceeds [-1, 1]
    right = np.full(n, -2.0, dtype=np.float32)
    wav = stereo_to_wav_bytes(left, right, 44100, bit_depth=24)
    # 24-bit max positive = 8388607 → bytes: FF FF 7F
    # Verify data section exists with correct size
    data_size = struct.unpack_from("<I", wav, 40)[0]
    assert data_size == n * 2 * 3


def test_stereo_to_wav_bytes_32bit_clipping() -> None:
    """Float samples beyond full scale clip to ±1."""
    n = 50
    left = np.full(n, 2.0, dtype=np.float32)
    right = np.full(n, -2.0, dtype=np.float32)
    wav = stereo_to_wav_bytes(left, right, 44100, bit_depth=32)
    pcm = np.frombuffer(wav[44:], dtype=np.float32)
    assert pcm[0::2].max() <= 1.0
    assert pcm[1::2].min() >= -1.0


def test_stereo_to_wav_bytes_invalid_bit_depth() -> None:
    """Bit depths other than 16, 24 and 32 are refused."""
    import pytest

    n = 100
    left = np.zeros(n, dtype=np.float32)
    right = np.zeros(n, dtype=np.float32)
    with pytest.raises(ValueError, match="bit_depth must be 16, 24, or 32"):
        stereo_to_wav_bytes(left, right, 44100, bit_depth=8)


def test_audio_engine_python_binaural_backend_generates_true_beat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without the engine each ear carries its own tone at the requested level."""
    from fluctara.audio import synthesizer as audio_engine_module

    monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)

    sample_rate = 8000
    engine = AudioSynthesizer(sample_rate=sample_rate)
    left, right = engine.binaural(
        BinauralParams(carrier_hz=440.0, beat_hz=12.0, amplitude=0.5),
        duration_s=1.0,
    )

    assert left.dtype == np.float32
    assert right.dtype == np.float32
    assert len(left) == sample_rate
    assert len(right) == sample_rate
    assert np.max(np.abs(left)) <= 0.5 + 1e-6
    assert np.max(np.abs(right)) <= 0.5 + 1e-6
    assert _dominant_frequency(left, sample_rate) == pytest.approx(440.0, abs=1.0)
    assert _dominant_frequency(right, sample_rate) == pytest.approx(452.0, abs=1.0)


def _envelope_beat_frequency(samples: np.ndarray, sample_rate: int) -> float:
    # The amplitude envelope of a monaural beat oscillates at the beat frequency.
    env = np.abs(samples).astype(np.float64)
    env -= env.mean()
    spectrum = np.abs(np.fft.rfft(env * np.hanning(len(env))))
    bins = np.fft.rfftfreq(len(env), d=1.0 / sample_rate)
    # Ignore the DC/near-DC bins; the beat is the lowest meaningful peak.
    mask = bins > 1.0
    return float(bins[mask][int(np.argmax(spectrum[mask]))])


def test_audio_engine_monaural_is_physical_beat() -> None:
    """A monaural beat carries its envelope in the summed signal."""
    # A monaural beat sums both carriers into one channel, so the beat envelope
    # is physically present: carrier ≈ carrier_hz + beat/2, envelope ≈ beat_hz.
    sample_rate = 8000
    engine = AudioSynthesizer(sample_rate=sample_rate)
    mono = engine.monaural(
        MonauralParams(carrier_hz=200.0, beat_hz=8.0, amplitude=0.8), duration_s=2.0
    )
    assert mono.dtype == np.float32
    assert len(mono) == sample_rate * 2
    assert np.max(np.abs(mono)) == pytest.approx(0.8, abs=1e-2)
    # Two summed carriers at 200 and 208 Hz: the dominant tone is one of them.
    assert 198.0 <= _dominant_frequency(mono, sample_rate) <= 210.0
    # The physically-present beat envelope oscillates at beat_hz — the monaural signature.
    assert _envelope_beat_frequency(mono, sample_rate) == pytest.approx(8.0, abs=1.0)


def test_audio_engine_python_monaural_backend(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without the engine a monaural beat keeps its level and envelope rate."""
    from fluctara.audio import synthesizer as audio_engine_module

    monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)
    sample_rate = 8000
    engine = AudioSynthesizer(sample_rate=sample_rate)
    mono = engine.monaural(
        MonauralParams(carrier_hz=180.0, beat_hz=6.0, amplitude=0.5), duration_s=2.0
    )
    assert len(mono) == sample_rate * 2
    assert np.max(np.abs(mono)) == pytest.approx(0.5, abs=1e-2)
    assert _envelope_beat_frequency(mono, sample_rate) == pytest.approx(6.0, abs=1.0)


def test_audio_engine_python_isochronic_backend_has_duty_gaps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without the engine an isochronic tone is silent outside its duty cycle."""
    from fluctara.audio import synthesizer as audio_engine_module

    monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)

    engine = AudioSynthesizer(sample_rate=8000)
    mono = engine.isochronic(
        IsochronicParams(
            carrier_hz=400.0,
            pulse_hz=10.0,
            amplitude=0.7,
            duty_cycle=0.25,
            edge_samples=0,
        ),
        duration_s=1.0,
    )

    assert mono.dtype == np.float32
    assert len(mono) == 8000
    assert np.max(np.abs(mono)) <= 0.7 + 1e-6
    assert np.count_nonzero(np.abs(mono) < 1e-7) / len(mono) > 0.70


def test_audio_engine_python_noise_backend_is_seed_reproducible(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without the engine the same seed gives the same noise."""
    from fluctara.audio import synthesizer as audio_engine_module

    monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)

    engine = AudioSynthesizer(sample_rate=8000)
    first = engine.noise(NoiseParams(color="pink", amplitude=0.2, seed=123), duration_s=0.25)
    second = engine.noise(NoiseParams(color="pink", amplitude=0.2, seed=123), duration_s=0.25)

    assert first.dtype == np.float32
    assert len(first) == 2000
    assert np.array_equal(first, second)
    assert float(np.std(first)) > 0.001
    assert np.max(np.abs(first)) <= 0.2 + 1e-6


def test_audio_engine_python_multichannel_backend_returns_discrete_channels(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Without the engine each carrier renders to its own channels."""
    from fluctara.audio import synthesizer as audio_engine_module

    monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)

    sample_rate = 8000
    engine = AudioSynthesizer(sample_rate=sample_rate)
    channels = engine.mix_multichannel(
        MixerParams(
            carriers=[
                {
                    "type": "binaural",
                    "carrier_hz": 440.0,
                    "beat_hz": 12.0,
                    "amplitude": 0.5,
                },
                {
                    "type": "isochronic",
                    "carrier_hz": 200.0,
                    "beat_hz": 40.0,
                    "amplitude": 0.25,
                    "duty_cycle": 0.25,
                    "edge_samples": 0,
                },
            ],
            master_amplitude=0.8,
            ramp_seconds=0.0,
        ),
        duration_s=1.0,
    )

    assert set(channels) == {"ch_0_L", "ch_0_R", "ch_1"}
    assert all(buf.dtype == np.float32 for buf in channels.values())
    assert all(len(buf) == sample_rate for buf in channels.values())
    assert _dominant_frequency(channels["ch_0_L"], sample_rate) == pytest.approx(440.0, abs=1.0)
    assert _dominant_frequency(channels["ch_0_R"], sample_rate) == pytest.approx(452.0, abs=1.0)
    assert np.count_nonzero(np.abs(channels["ch_1"]) < 1e-7) / sample_rate > 0.70
    assert max(float(np.max(np.abs(buf))) for buf in channels.values()) <= 0.8 + 1e-6


def test_audio_engine_generate_chaos_has_numpy_floor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Chaos modulation renders without the engine."""
    from fluctara.audio import synthesizer as audio_engine_module

    monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)
    engine = AudioSynthesizer(8000)

    # generate_chaos used to require Rust; it now has a NumPy floor.
    signal = engine.generate_chaos(ChaosParams(), 0.1)
    assert len(signal) == 800
    assert np.all(np.isfinite(signal))


class TestPythonHelpers:
    """Pure NumPy helper functions, exercised directly."""

    def test_normalize_to_amplitude_scales_peak(self) -> None:
        """Normalisation scales the peak to the requested level."""
        out = _normalize_to_amplitude(np.array([0.0, 2.0, -4.0], dtype=np.float32), 0.5)
        assert np.max(np.abs(out)) == pytest.approx(0.5, abs=1e-6)
        assert out.dtype == np.float32

    def test_normalize_to_amplitude_silent_input(self) -> None:
        """Silence stays silence instead of dividing by zero."""
        out = _normalize_to_amplitude(np.zeros(8, dtype=np.float32), 0.9)
        assert np.all(out == 0.0)
        assert out.dtype == np.float32

    def test_python_isochronic_rejects_nonpositive_pulse(self) -> None:
        """The chaos floor's isochronic tone needs a positive pulse rate."""
        with pytest.raises(ValueError, match="pulse_hz must be positive"):
            _python_isochronic(IsochronicParams(pulse_hz=0.0), 800, 8000)

    def test_python_isochronic_zero_duty_is_silent(self) -> None:
        """A zero duty cycle gives silence."""
        out = _python_isochronic(IsochronicParams(pulse_hz=10.0, duty_cycle=0.0), 800, 8000)
        assert np.all(out == 0.0)

    def test_python_isochronic_edge_smoothing(self) -> None:
        """Smoothed pulse edges never exceed the requested level."""
        out = _python_isochronic(
            IsochronicParams(carrier_hz=400.0, pulse_hz=10.0, amplitude=0.6, edge_samples=40),
            8000,
            8000,
        )
        assert out.dtype == np.float32
        assert np.max(np.abs(out)) <= 0.6 + 1e-6

    @pytest.mark.parametrize("edge_samples", [0, 40])
    def test_python_isochronic_ranges_join_into_the_whole_render(self, edge_samples: int) -> None:
        """Consecutive ranges, hard-edged or smoothed, are exactly the whole render's samples."""
        from fluctara.audio.synthesizer import python_isochronic_range

        params = IsochronicParams(
            carrier_hz=400.0, pulse_hz=7.0, amplitude=0.6, edge_samples=edge_samples
        )
        whole = _python_isochronic(params, 9000, 8000)
        pieces = [python_isochronic_range(params, a, b, 8000) for a, b in ((0, 4321), (4321, 9000))]
        assert np.array_equal(np.concatenate(pieces), whole)
        assert python_isochronic_range(
            IsochronicParams(pulse_hz=7.0, duty_cycle=0.0), 100, 350, 8000
        ).shape == (250,)

    @pytest.mark.parametrize("color", ["white", "pink", "brown", "blue", "violet"])
    def test_python_noise_colours(self, color: Any) -> None:
        """Every colour renders at the requested length and level."""
        out = _python_noise(NoiseParams(color=color, amplitude=0.3, seed=7), 4000)
        assert out.dtype == np.float32
        assert len(out) == 4000
        assert np.max(np.abs(out)) <= 0.3 + 1e-6

    def test_python_noise_unsupported_colour(self) -> None:
        """An unknown colour is refused."""
        with pytest.raises(ValueError, match="unsupported noise color"):
            _python_noise(NoiseParams(color=cast("Any", "green")), 100)

    def test_python_noise_adapts_pink_poles_across_rates_and_validates_rate(self) -> None:
        """Pink-noise poles adapt between 44.1 and 48 kHz; non-positive rates are refused."""
        from fluctara.audio.synthesizer import NoiseStream, _PythonNoiseGenerator

        n_44 = _python_noise(NoiseParams(color="pink", amplitude=0.5, seed=77), 1024, 44_100)
        n_48 = _python_noise(NoiseParams(color="pink", amplitude=0.5, seed=77), 1024, 48_000)
        assert not np.array_equal(n_44, n_48)
        assert np.all(np.isfinite(n_48))
        b_44 = _python_noise(NoiseParams(color="brown", amplitude=1.0, seed=77), 4096, 44_100)
        b_48 = _python_noise(NoiseParams(color="brown", amplitude=1.0, seed=77), 4096, 48_000)
        assert not np.array_equal(b_44, b_48)
        assert float(np.max(np.abs(b_48))) < 1.0
        with pytest.raises(ValueError, match="sample_rate must be positive"):
            _PythonNoiseGenerator(42, 0)
        with pytest.raises(ValueError, match="sample_rate must be positive"):
            NoiseStream(NoiseParams(), sample_rate=0)

    def test_python_spatialize_positive_azimuth_delays_left_and_caps_near_distance(self) -> None:
        """A source on the right (azimuth > 0) reaches the left ear later with bounded gain."""
        left, right = _python_spatialize(
            np.ones(400, dtype=np.float32),
            SpatialParams(azimuth=45.0, distance=0.25, frequency_hz=2000.0),
            48_000,
        )
        assert left.dtype == np.float32
        assert right.dtype == np.float32
        assert left[0] == pytest.approx(0.0)
        assert right[0] == pytest.approx(1.0, abs=1e-6)
        assert float(np.max(np.abs(right))) <= 1.0 + 1e-6
        assert float(np.max(np.abs(left))) < float(np.max(np.abs(right)))

    def test_python_spatialize_negative_azimuth_delays_right(self) -> None:
        """A source on the left (azimuth < 0) reaches the right ear later."""
        left, right = _python_spatialize(
            np.ones(400, dtype=np.float32),
            SpatialParams(azimuth=-60.0, distance=2.0, frequency_hz=1500.0),
            48_000,
        )
        assert right[0] == pytest.approx(0.0)
        assert left[0] == pytest.approx(0.5, abs=1e-6)

    def test_python_spatialize_centred_has_no_delay(self) -> None:
        """A centred source reaches both ears at once, and rear azimuths mirror front/back."""
        # Zero azimuth → zero interaural delay; neither channel is padded.
        left, right = _python_spatialize(
            np.ones(400, dtype=np.float32), SpatialParams(azimuth=0.0), 8000
        )
        assert left[0] != pytest.approx(0.0)
        assert right[0] != pytest.approx(0.0)
        front_30 = _python_spatialize(
            np.ones(400, dtype=np.float32),
            SpatialParams(azimuth=30.0, distance=1.0, frequency_hz=2000.0),
            48_000,
        )
        rear_150 = _python_spatialize(
            np.ones(400, dtype=np.float32),
            SpatialParams(azimuth=150.0, distance=1.0, frequency_hz=2000.0),
            48_000,
        )
        assert np.allclose(front_30[0], rear_150[0], atol=1e-7)
        assert np.allclose(front_30[1], rear_150[1], atol=1e-7)

    def test_python_spatialize_wraps_azimuth_and_guards_non_finite(self) -> None:
        """270 deg wraps to -90 deg (consistent ITD/ILD) and non-finite inputs stay finite."""
        mono = np.sin(np.linspace(0.0, 10.0, 256, dtype=np.float32))
        az_270 = _python_spatialize(
            mono, SpatialParams(azimuth=270.0, distance=1.0, frequency_hz=2000.0), 48_000
        )
        az_m90 = _python_spatialize(
            mono, SpatialParams(azimuth=-90.0, distance=1.0, frequency_hz=2000.0), 48_000
        )
        assert np.array_equal(az_270[0], az_m90[0])
        assert np.array_equal(az_270[1], az_m90[1])

        az_m270 = _python_spatialize(
            mono, SpatialParams(azimuth=-270.0, distance=1.0, frequency_hz=2000.0), 48_000
        )
        az_90 = _python_spatialize(
            mono, SpatialParams(azimuth=90.0, distance=1.0, frequency_hz=2000.0), 48_000
        )
        assert np.array_equal(az_m270[0], az_90[0])
        assert np.array_equal(az_m270[1], az_90[1])

        rear_180 = _python_spatialize(
            mono, SpatialParams(azimuth=180.0, distance=1.0, frequency_hz=2000.0), 48_000
        )
        assert np.array_equal(rear_180[0], mono)
        assert np.array_equal(rear_180[1], mono)

        bad_mono = mono.copy()
        bad_mono[5] = np.nan
        l_nan, r_nan = _python_spatialize(
            bad_mono,
            SpatialParams(azimuth=float("nan"), distance=float("nan"), frequency_hz=float("nan")),
            48_000,
        )
        assert np.all(np.isfinite(l_nan))
        assert np.all(np.isfinite(r_nan))

        with pytest.raises(ValueError, match="sample_rate"):
            _PythonSpatialProcessor(0)
        with pytest.raises(ValueError, match="sample_rate"):
            SpatialStream(SpatialParams(), sample_rate=0)

    def test_python_spatial_stream_chunked_continuity_and_reset(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """NumPy SpatialStream preserves fractional-delay ring across irregular chunks."""
        monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)
        sr = 48_000
        t = np.arange(384, dtype=np.float64) / sr
        mono = np.sin(2.0 * np.pi * 440.0 * t).astype(np.float32)
        params = SpatialParams(azimuth=60.0, distance=1.5, frequency_hz=2000.0)
        whole_l, whole_r = _python_spatialize(mono, params, sr)

        stream = SpatialStream(params, sample_rate=sr)
        chunks = [7, 13, 19, 64, 128, 153]
        out_l, out_r = [], []
        offset = 0
        for size in chunks:
            cl, cr = stream.process(mono[offset : offset + size])
            out_l.append(cl)
            out_r.append(cr)
            offset += size
        assert np.array_equal(np.concatenate(out_l), whole_l)
        assert np.array_equal(np.concatenate(out_r), whole_r)

        stream.reset()
        replay_l, replay_r = stream.process(mono[:64], params=params)
        assert np.array_equal(replay_l, whole_l[:64])
        assert np.array_equal(replay_r, whole_r[:64])


class TestAudioSynthesizerRustPath:
    """Rust-backed generators (the extension is loaded in this environment)."""

    def setup_method(self) -> Any:
        """Skip unless the compiled engine is installed, then build an 8 kHz synthesizer."""
        if not audio_engine_module._HAS_RUST:
            pytest.skip("Rust engine not built")
        self.engine = AudioSynthesizer(sample_rate=8000)

    def test_binaural_rust(self) -> None:
        """The compiled binaural generator returns float32 ears of the requested length."""
        left, right = self.engine.binaural(BinauralParams(carrier_hz=300.0, beat_hz=8.0), 0.1)
        assert left.shape == right.shape == (800,)
        assert left.dtype == np.float32

    def test_isochronic_rust(self) -> None:
        """The compiled isochronic generator returns the requested length."""
        assert self.engine.isochronic(IsochronicParams(), 0.1).shape == (800,)

    def test_noise_rust(self) -> None:
        """The compiled noise generator returns the requested length."""
        assert self.engine.noise(NoiseParams(color="pink"), 0.1).shape == (800,)

    def test_spatialize_rust(self) -> None:
        """The compiled spatial processor returns float32 ears."""
        left, right = self.engine.spatialize(np.zeros(800, np.float32), SpatialParams(azimuth=30.0))
        assert left.dtype == np.float32
        assert right.dtype == np.float32

    def test_generate_chaos_with_initial_state(self) -> None:
        """Chaos modulation starts from a given attractor state."""
        out = self.engine.generate_chaos(ChaosParams(initial_state=(0.1, 0.1, 0.1)), 0.05)
        assert out.dtype == np.float32
        assert len(out) == 400

    def test_generate_chaos_default_state(self) -> None:
        """Chaos modulation starts from the attractor's default state."""
        out = self.engine.generate_chaos(ChaosParams(), 0.05)
        assert len(out) == 400

    def test_binaural_chaos_rust(self) -> None:
        """The compiled chaos-modulated binaural beat returns float32 ears."""
        left, right = self.engine.binaural_chaos(BinauralParams(), ChaosParams(), 0.5, 0.05)
        assert left.dtype == np.float32
        assert right.dtype == np.float32

    def test_binaural_chaos_with_initial_state(self) -> None:
        """A chaos-modulated binaural beat accepts a starting attractor state."""
        left, right = self.engine.binaural_chaos(
            BinauralParams(), ChaosParams(initial_state=(0.1, 0.2, 0.3)), 0.5, 0.05
        )
        assert left.dtype == np.float32
        assert right.dtype == np.float32

    def test_isochronic_chaos_rust(self) -> None:
        """The compiled chaos-modulated isochronic tone returns float32 samples."""
        mono = self.engine.isochronic_chaos(IsochronicParams(), ChaosParams(), 0.5, 0.05)
        assert mono.dtype == np.float32

    def test_isochronic_chaos_with_initial_state(self) -> None:
        """A chaos-modulated isochronic tone accepts a starting attractor state."""
        mono = self.engine.isochronic_chaos(
            IsochronicParams(), ChaosParams(initial_state=(0.1, 0.2, 0.3)), 0.5, 0.05
        )
        assert mono.dtype == np.float32

    def test_ai_soundscape_returns_the_valid_model_output_for_the_requested_duration(
        self,
    ) -> None:
        """A valid ONNX graph yields finite, bounded float32 samples of the exact length.

        The contract fixture returns ``tanh`` of its 16-element latent repeated 50
        times, so 0.1 s at 8 kHz is exactly its 800-sample output.
        """
        fixture_path = GENERATIVE_FIXTURES / "tile_tanh.onnx"
        params = GenerativeParams(
            model_path=str(fixture_path),
            latent_dim=16,
            expected_sha256=hashlib.sha256(fixture_path.read_bytes()).hexdigest(),
        )
        if host_lacks_onnx_instructions():
            with pytest.raises(RuntimeError, match="Generative model is unavailable"):
                self.engine.ai_soundscape(params, 400.0, 10.0, 0.1)
            return
        out = self.engine.ai_soundscape(params, 400.0, 10.0, 0.1)
        assert out.dtype == np.float32 and out.shape == (800,)
        assert np.isfinite(out).all() and np.abs(out).max() <= 1.0

    def test_ai_soundscape_refuses_missing_or_mismatched_model_sha256(self) -> None:
        """A valid ONNX file without a matching SHA-256 digest is refused before loading."""
        fixture_path = GENERATIVE_FIXTURES / "tile_tanh.onnx"
        for digest in ("", "0" * 64):
            params = GenerativeParams(
                model_path=str(fixture_path),
                latent_dim=16,
                expected_sha256=digest,
            )
            with pytest.raises(RuntimeError, match="Generative model is unavailable"):
                self.engine.ai_soundscape(params, 400.0, 10.0, 0.1)

    def test_ai_soundscape_refuses_model_output_of_another_duration(self) -> None:
        """Output that cannot fill the requested duration exactly is never padded or cut."""
        fixture_path = GENERATIVE_FIXTURES / "tile_tanh.onnx"
        params = GenerativeParams(
            model_path=str(fixture_path),
            latent_dim=16,
            expected_sha256=hashlib.sha256(fixture_path.read_bytes()).hexdigest(),
        )
        message = (
            "Generative model is unavailable"
            if host_lacks_onnx_instructions()
            else "does not match the requested duration"
        )
        with pytest.raises(RuntimeError, match=message):
            self.engine.ai_soundscape(params, 400.0, 10.0, 0.2)

    @pytest.mark.parametrize(
        ("fixture", "message"),
        [
            ("log_zero.onnx", "Generative output contains no valid audio"),
            ("empty_output.onnx", "Generative output contains no valid audio"),
            ("renamed_output.onnx", "Generative output is missing"),
            ("not_a_model.onnx", "Generative model is unavailable"),
        ],
    )
    def test_ai_soundscape_raises_the_native_refusal_of_unusable_models(
        self, fixture: str, message: str
    ) -> None:
        """Native refusals of non-audio output or unreadable models surface as RuntimeError."""
        fixture_path = GENERATIVE_FIXTURES / fixture
        params = GenerativeParams(
            model_path=str(fixture_path),
            latent_dim=16,
            expected_sha256=hashlib.sha256(fixture_path.read_bytes()).hexdigest(),
        )
        if host_lacks_onnx_instructions():
            message = "Generative model is unavailable"
        with pytest.raises(RuntimeError, match=message):
            self.engine.ai_soundscape(params, 400.0, 10.0, 0.1)

    def test_ai_soundscape_without_model_file_refuses_instead_of_silence(self) -> None:
        """A model path that names no file raises from the native engine; no audio is invented."""
        with pytest.raises(RuntimeError, match="Generative model is unavailable"):
            self.engine.ai_soundscape(GenerativeParams(model_path="procedural"), 400.0, 10.0, 0.05)

    def test_mix_rust(self) -> None:
        """The compiled mixer returns float32 ears for fully specified carriers."""
        # The Rust mixer requires fully specified carriers (type + amplitude).
        left, right = self.engine.mix(
            MixerParams(
                carriers=[
                    {"type": "binaural", "carrier_hz": 200.0, "beat_hz": 8.0, "amplitude": 0.5}
                ]
            ),
            0.05,
        )
        assert left.dtype == np.float32
        assert right.dtype == np.float32

    def test_mix_multichannel_rust(self) -> None:
        """The compiled mixer returns named per-carrier channels."""
        out = self.engine.mix_multichannel(
            MixerParams(
                carriers=[
                    {"type": "binaural", "carrier_hz": 200.0, "beat_hz": 8.0, "amplitude": 0.5}
                ]
            ),
            0.05,
        )
        assert isinstance(out, dict)
        assert out


class TestAudioSynthesizerPythonFallbackExtra:
    """NumPy fallback paths not reached by the existing fallback tests."""

    def test_spatialize_python_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Without the engine a mono source is placed in both ears."""
        monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)
        engine = AudioSynthesizer(sample_rate=8000)
        left, right = engine.spatialize(np.ones(400, np.float32), SpatialParams(azimuth=30.0))
        assert left.dtype == np.float32
        assert len(left) == 400
        assert len(right) == 400

    def test_noise_python_brown(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Without the engine brown noise renders at the requested length."""
        monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)
        engine = AudioSynthesizer(sample_rate=8000)
        assert engine.noise(NoiseParams(color="brown", amplitude=0.2), 0.1).shape == (800,)

    def test_mix_python_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Without the engine a typed carrier mixes into float32 ears."""
        monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)
        engine = AudioSynthesizer(sample_rate=8000)
        left, right = engine.mix(
            MixerParams(
                carriers=[
                    {"type": "binaural", "carrier_hz": 200.0, "beat_hz": 8.0, "amplitude": 0.5}
                ],
                ramp_seconds=0.0,
            ),
            0.1,
        )
        assert left.dtype == np.float32
        assert len(left) == 800
        assert len(right) == 800

    def test_mix_python_fallback_without_carriers_is_silent(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Like the compiled mixer, an empty mix is silence rather than an invented carrier."""
        monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)
        engine = AudioSynthesizer(sample_rate=8000)
        left, right = engine.mix(MixerParams(carriers=[], ramp_seconds=0.0), 0.1)
        assert left.shape == right.shape == (800,)
        assert not left.any() and not right.any()

    def test_mix_python_fallback_refuses_carriers_the_engine_refuses(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """A carrier without a type is refused on both backends instead of defaulted."""
        monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)
        engine = AudioSynthesizer(sample_rate=8000)
        carriers = [{"carrier_hz": 200.0, "beat_hz": 8.0, "amplitude": 0.5}]
        with pytest.raises(ValueError, match="carrier missing 'type'"):
            engine.mix(MixerParams(carriers=carriers), 0.1)
        with pytest.raises(ValueError, match="carrier missing 'type'"):
            engine.mix_multichannel(MixerParams(carriers=carriers), 0.1)


_PARITY_CARRIERS: list[dict[str, Any]] = [
    {"type": "binaural", "carrier_hz": 180.0, "beat_hz": 6.0, "amplitude": 0.7},
    {"type": "isochronic", "carrier_hz": 900.0, "beat_hz": 12.0, "amplitude": 0.4},
    {"type": "binaural", "carrier_hz": 2500.0, "beat_hz": 40.0, "amplitude": 0.2},
]


class TestBackendParity:
    """Both backends render the same samples for binaural, isochronic and mixed audio."""

    def setup_method(self) -> None:
        """Skip unless the compiled engine is installed to compare against."""
        if not audio_engine_module._HAS_RUST:
            pytest.skip("parity is measured against the compiled engine")

    def _both(self, monkeypatch: pytest.MonkeyPatch, render: Any) -> tuple[Any, Any]:
        """Return ``render(synthesizer)`` with the compiled engine, then with NumPy."""
        compiled = render(AudioSynthesizer(sample_rate=22_050))
        monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)
        return compiled, render(AudioSynthesizer(sample_rate=22_050))

    def test_binaural_and_isochronic_generators_match(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Binaural and isochronic renders are identical on both backends."""
        compiled, numpy_floor = self._both(
            monkeypatch,
            lambda synth: (
                synth.binaural(
                    BinauralParams(carrier_hz=333.0, beat_hz=7.0, phase_offset=2.0), 1.3
                ),
                synth.isochronic(IsochronicParams(duty_cycle=0.3, edge_samples=500), 1.3),
            ),
        )
        assert np.array_equal(compiled[0][0], numpy_floor[0][0])
        assert np.array_equal(compiled[0][1], numpy_floor[0][1])
        assert np.array_equal(compiled[1], numpy_floor[1])

    def test_stereo_mix_and_channels_match_in_carrier_order(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Stereo mixes and per-carrier channels are identical and ordered by carrier."""
        params = MixerParams(carriers=_PARITY_CARRIERS, master_amplitude=0.9, ramp_seconds=0.2)
        compiled, numpy_floor = self._both(
            monkeypatch,
            lambda synth: (synth.mix(params, 1.1), synth.mix_multichannel(params, 1.1)),
        )
        assert np.array_equal(compiled[0][0], numpy_floor[0][0])
        assert np.array_equal(compiled[0][1], numpy_floor[0][1])
        expected_names = ["ch_0_L", "ch_0_R", "ch_1", "ch_2_L", "ch_2_R"]
        assert list(compiled[1]) == list(numpy_floor[1]) == expected_names
        for name in expected_names:
            assert np.array_equal(compiled[1][name], numpy_floor[1][name])

    @pytest.mark.parametrize(
        "params",
        [
            SpatialParams(azimuth=0.0, distance=1.0, frequency_hz=400.0),
            SpatialParams(azimuth=55.0, distance=0.25, frequency_hz=2500.0),
            SpatialParams(azimuth=-70.0, distance=2.5, frequency_hz=1250.0),
            SpatialParams(azimuth=90.0, distance=1.0, frequency_hz=2000.0),
            SpatialParams(azimuth=150.0, distance=1.0, frequency_hz=2000.0),
            SpatialParams(azimuth=270.0, distance=1.0, frequency_hz=2000.0),
            SpatialParams(azimuth=-270.0, distance=1.0, frequency_hz=2000.0),
            SpatialParams(azimuth=180.0, distance=1.0, frequency_hz=2000.0),
        ],
    )
    def test_spatialize_matches_compiled_engine(
        self, monkeypatch: pytest.MonkeyPatch, params: SpatialParams
    ) -> None:
        """Spatial ITD, frequency-dependent ILD and distance gain match on both backends."""
        mono = np.sin(np.linspace(0.0, 12.0, 512, dtype=np.float32))
        compiled, numpy_floor = self._both(
            monkeypatch, lambda synth: synth.spatialize(mono, params)
        )
        assert np.array_equal(compiled[0], numpy_floor[0])
        assert np.array_equal(compiled[1], numpy_floor[1])

    def test_spatial_stream_matches_compiled_engine_across_chunks(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Chunked SpatialStream matches bit-for-bit across Rust and NumPy backends."""
        assert audio_engine_module._HAS_RUST, "compiled fluctara_engine must be installed"
        sr = 48_000
        t = np.arange(512, dtype=np.float64) / sr
        mono = np.sin(2.0 * np.pi * 440.0 * t).astype(np.float32)
        p_right = SpatialParams(azimuth=60.0, distance=1.25, frequency_hz=2000.0)
        p_left = SpatialParams(azimuth=270.0, distance=1.25, frequency_hz=2000.0)
        chunks = [9, 17, 29, 64, 137, 256]

        def _run_stream(use_rust: bool) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
            monkeypatch.setattr(audio_engine_module, "_HAS_RUST", use_rust)
            stream = SpatialStream(p_right, sample_rate=sr)
            left_parts, right_parts = [], []
            offset = 0
            for idx, size in enumerate(chunks):
                active = p_right if idx < 3 else p_left
                cl, cr = stream.process(mono[offset : offset + size], params=active)
                left_parts.append(cl)
                right_parts.append(cr)
                offset += size
            stream.reset()
            replay_l, replay_r = stream.process(mono[:64])
            return (
                np.concatenate(left_parts),
                np.concatenate(right_parts),
                replay_l,
                replay_r,
            )

        rust_l, rust_r, rust_rl, rust_rr = _run_stream(True)
        py_l, py_r, py_rl, py_rr = _run_stream(False)
        assert np.array_equal(rust_l, py_l)
        assert np.array_equal(rust_r, py_r)
        assert np.array_equal(rust_rl, py_rl)
        assert np.array_equal(rust_rr, py_rr)

        # Whole-buffer vs chunked identity under constant position on Rust backend.
        monkeypatch.setattr(audio_engine_module, "_HAS_RUST", True)
        whole_l, whole_r = AudioSynthesizer(sample_rate=sr).spatialize(mono, p_right)
        stream = SpatialStream(p_right, sample_rate=sr)
        out_l, out_r = [], []
        offset = 0
        for size in chunks:
            cl, cr = stream.process(mono[offset : offset + size])
            out_l.append(cl)
            out_r.append(cr)
            offset += size
        assert np.array_equal(np.concatenate(out_l), whole_l)
        assert np.array_equal(np.concatenate(out_r), whole_r)


class TestAudioSynthesizerGuards:
    """Constructor and duration validation, plus the Rust-exclusive guard."""

    def test_sample_rate_must_be_positive(self) -> None:
        """A synthesizer needs a positive sample rate."""
        with pytest.raises(ValueError, match="sample_rate must be positive"):
            AudioSynthesizer(sample_rate=0)

    def test_num_samples_rejects_zero_duration(self) -> None:
        """A render needs a positive duration."""
        with pytest.raises(ValueError, match="positive finite"):
            AudioSynthesizer(sample_rate=8000).binaural(BinauralParams(), 0.0)

    def test_num_samples_rejects_infinite_duration(self) -> None:
        """A render needs a finite duration."""
        with pytest.raises(ValueError, match="positive finite"):
            AudioSynthesizer(sample_rate=8000).binaural(BinauralParams(), float("inf"))

    def test_require_rust_noop_when_available(self) -> None:
        """The engine guard passes when the extension is installed."""
        if not audio_engine_module._HAS_RUST:
            pytest.skip("Rust engine not built")
        _require_rust()  # must not raise when the extension is present

    def test_require_rust_raises_when_unavailable(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The engine guard explains how to build the missing extension."""
        monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)
        with pytest.raises(RuntimeError, match="maturin"):
            _require_rust()

    def test_chaos_generators_have_numpy_floor_without_rust(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Chaos-modulated binaural and isochronic audio render without the engine."""
        # binaural/isochronic chaos now run on the NumPy floor; only the ONNX
        # generative soundscape remains Rust-exclusive.
        monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)
        engine = AudioSynthesizer(8000)
        left, right = engine.binaural_chaos(BinauralParams(), ChaosParams(), 0.5, 0.1)
        assert len(left) == 800 and len(right) == 800
        mono = engine.isochronic_chaos(IsochronicParams(), ChaosParams(), 0.5, 0.1)
        assert len(mono) == 800

    def test_ai_soundscape_still_requires_rust(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """The generative soundscape refuses to run without the engine."""
        monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)
        engine = AudioSynthesizer()
        with pytest.raises(RuntimeError, match="fluctara_engine not available"):
            engine.ai_soundscape(GenerativeParams(model_path="x"), 400.0, 10.0, 0.1)


class TestWavMonoAndPerformance:
    """Mono WAV encoding and the compiled generators' time budget."""

    def test_mono_to_wav_bytes_duplicates_to_stereo(self) -> None:
        """Mono input is written as a two-channel file."""
        wav = mono_to_wav_bytes(np.zeros(500, dtype=np.float32), 44100)
        assert wav[:4] == b"RIFF"
        channels = struct.unpack_from("<H", wav, 22)[0]
        assert channels == 2

    def test_generation_budget(self) -> None:
        """Fifty short compiled renders stay within the time budget."""
        if not audio_engine_module._HAS_RUST:
            pytest.skip("Rust engine not built")
        engine = AudioSynthesizer(sample_rate=44100)
        start = time.thread_time()
        for _ in range(50):
            left, right = engine.binaural(BinauralParams(), 0.1)
            stereo_to_wav_bytes(left, right, 44100)
        elapsed = time.thread_time() - start
        assert elapsed < perf_budget(6.0), f"binaural+encode too slow: {elapsed:.3f}s"
