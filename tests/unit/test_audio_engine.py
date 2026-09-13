# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test Audio Engine
"""Unit tests for the Python audio engine wrapper and WAV encoder."""

from __future__ import annotations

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
    _carrier_value,
    _normalize_to_amplitude,
    _python_isochronic,
    _python_noise,
    _python_spatialize,
    _raised_cosine_session_envelope,
    _require_rust,
    mono_to_wav_bytes,
    stereo_to_wav_bytes,
)
from tests.fixtures.generative_onnx_models import FIXTURE_DIRECTORY as GENERATIVE_FIXTURES
from tests.unit._perf_budget import perf_budget


def _dominant_frequency(samples: np.ndarray, sample_rate: int) -> float:
    window = np.hanning(len(samples)).astype(np.float32)
    spectrum = np.fft.rfft(samples * window)
    bins = np.fft.rfftfreq(len(samples), d=1.0 / sample_rate)
    return float(bins[int(np.argmax(np.abs(spectrum)))])


def test_binaural_params_defaults() -> None:
    p = BinauralParams()
    assert p.carrier_hz == 400.0
    assert p.beat_hz == 10.0
    assert p.amplitude == 0.8
    assert p.phase_offset == 0.0


def test_isochronic_params_defaults() -> None:
    p = IsochronicParams()
    assert p.carrier_hz == 340.0
    assert p.pulse_hz == 40.0
    assert p.duty_cycle == 0.5
    assert p.edge_samples == 220


def test_noise_params_defaults() -> None:
    p = NoiseParams()
    assert p.color == "pink"
    assert p.amplitude == 0.3
    assert p.seed == 42


def test_spatial_params_defaults() -> None:
    p = SpatialParams()
    assert p.azimuth == 0.0
    assert p.distance == 1.0


def test_mixer_params_defaults() -> None:
    p = MixerParams()
    assert p.carriers == []
    assert p.master_amplitude == 0.85
    assert p.ramp_seconds == 2.0


def test_stereo_to_wav_bytes_valid_header() -> None:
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
    n = 1000
    left = np.random.default_rng(0).standard_normal(n).astype(np.float32) * 0.5
    right = np.random.default_rng(1).standard_normal(n).astype(np.float32) * 0.5
    wav = stereo_to_wav_bytes(left, right, 44100)
    expected_size = 44 + n * 2 * 2  # header + stereo PCM16
    assert len(wav) == expected_size


def test_stereo_to_wav_bytes_clipping() -> None:
    n = 100
    left = np.full(n, 2.0, dtype=np.float32)  # exceeds [-1, 1]
    right = np.full(n, -2.0, dtype=np.float32)
    wav = stereo_to_wav_bytes(left, right, 44100)
    # Extract PCM samples after 44-byte header
    pcm = np.frombuffer(wav[44:], dtype=np.int16)
    assert pcm.max() == 32767
    assert pcm.min() == -32768


def test_stereo_to_wav_bytes_192khz() -> None:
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
    n = 50
    left = np.full(n, 2.0, dtype=np.float32)  # exceeds [-1, 1]
    right = np.full(n, -2.0, dtype=np.float32)
    wav = stereo_to_wav_bytes(left, right, 44100, bit_depth=24)
    # 24-bit max positive = 8388607 → bytes: FF FF 7F
    # Verify data section exists with correct size
    data_size = struct.unpack_from("<I", wav, 40)[0]
    assert data_size == n * 2 * 3


def test_stereo_to_wav_bytes_32bit_clipping() -> None:
    n = 50
    left = np.full(n, 2.0, dtype=np.float32)
    right = np.full(n, -2.0, dtype=np.float32)
    wav = stereo_to_wav_bytes(left, right, 44100, bit_depth=32)
    pcm = np.frombuffer(wav[44:], dtype=np.float32)
    assert pcm[0::2].max() <= 1.0
    assert pcm[1::2].min() >= -1.0


def test_stereo_to_wav_bytes_invalid_bit_depth() -> None:
    import pytest

    n = 100
    left = np.zeros(n, dtype=np.float32)
    right = np.zeros(n, dtype=np.float32)
    with pytest.raises(ValueError, match="bit_depth must be 16, 24, or 32"):
        stereo_to_wav_bytes(left, right, 44100, bit_depth=8)


def test_audio_engine_python_binaural_backend_generates_true_beat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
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
        out = _normalize_to_amplitude(np.array([0.0, 2.0, -4.0], dtype=np.float32), 0.5)
        assert np.max(np.abs(out)) == pytest.approx(0.5, abs=1e-6)
        assert out.dtype == np.float32

    def test_normalize_to_amplitude_silent_input(self) -> None:
        out = _normalize_to_amplitude(np.zeros(8, dtype=np.float32), 0.9)
        assert np.all(out == 0.0)
        assert out.dtype == np.float32

    def test_raised_cosine_envelope_ramps(self) -> None:
        env = _raised_cosine_session_envelope(1000, 8000, ramp_seconds=0.05)
        assert env[0] == pytest.approx(0.0, abs=1e-9)
        assert env[-1] == pytest.approx(0.0, abs=1e-9)
        assert env[500] == pytest.approx(1.0, abs=1e-9)

    def test_raised_cosine_envelope_no_ramp(self) -> None:
        env = _raised_cosine_session_envelope(1000, 8000, ramp_seconds=0.0)
        assert np.all(env == 1.0)

    def test_python_isochronic_rejects_nonpositive_pulse(self) -> None:
        with pytest.raises(ValueError, match="pulse_hz must be positive"):
            _python_isochronic(IsochronicParams(pulse_hz=0.0), 800, 8000)

    def test_python_isochronic_zero_duty_is_silent(self) -> None:
        out = _python_isochronic(IsochronicParams(pulse_hz=10.0, duty_cycle=0.0), 800, 8000)
        assert np.all(out == 0.0)

    def test_python_isochronic_edge_smoothing(self) -> None:
        out = _python_isochronic(
            IsochronicParams(carrier_hz=400.0, pulse_hz=10.0, amplitude=0.6, edge_samples=40),
            8000,
            8000,
        )
        assert out.dtype == np.float32
        assert np.max(np.abs(out)) <= 0.6 + 1e-6

    @pytest.mark.parametrize("color", ["white", "pink", "brown", "blue", "violet"])
    def test_python_noise_colours(self, color: Any) -> None:
        out = _python_noise(NoiseParams(color=color, amplitude=0.3, seed=7), 4000)
        assert out.dtype == np.float32
        assert len(out) == 4000
        assert np.max(np.abs(out)) <= 0.3 + 1e-6

    def test_python_noise_unsupported_colour(self) -> None:
        with pytest.raises(ValueError, match="unsupported noise color"):
            _python_noise(NoiseParams(color=cast("Any", "green")), 100)

    def test_python_spatialize_positive_azimuth_delays_right(self) -> None:
        left, right = _python_spatialize(
            np.ones(400, dtype=np.float32), SpatialParams(azimuth=45.0, distance=1.0), 8000
        )
        assert left.dtype == np.float32
        assert right.dtype == np.float32
        assert right[0] == pytest.approx(0.0)  # leading ITD pad on the lagging ear

    def test_python_spatialize_negative_azimuth_delays_left(self) -> None:
        left, _right = _python_spatialize(
            np.ones(400, dtype=np.float32), SpatialParams(azimuth=-60.0), 8000
        )
        assert left[0] == pytest.approx(0.0)

    def test_python_spatialize_centred_has_no_delay(self) -> None:
        # Zero azimuth → zero interaural delay; neither channel is padded.
        left, right = _python_spatialize(
            np.ones(400, dtype=np.float32), SpatialParams(azimuth=0.0), 8000
        )
        assert left[0] != pytest.approx(0.0)
        assert right[0] != pytest.approx(0.0)

    def test_carrier_value_prefers_first_present(self) -> None:
        assert _carrier_value({"gain": 0.7}, "amplitude", "gain", default=1.0) == 0.7
        assert _carrier_value({}, "amplitude", default=0.4) == 0.4


class TestAudioSynthesizerRustPath:
    """Rust-backed generators (the extension is loaded in this environment)."""

    def setup_method(self) -> Any:
        if not audio_engine_module._HAS_RUST:
            pytest.skip("Rust engine not built")
        self.engine = AudioSynthesizer(sample_rate=8000)

    def test_binaural_rust(self) -> None:
        left, right = self.engine.binaural(BinauralParams(carrier_hz=300.0, beat_hz=8.0), 0.1)
        assert left.shape == right.shape == (800,)
        assert left.dtype == np.float32

    def test_isochronic_rust(self) -> None:
        assert self.engine.isochronic(IsochronicParams(), 0.1).shape == (800,)

    def test_noise_rust(self) -> None:
        assert self.engine.noise(NoiseParams(color="pink"), 0.1).shape == (800,)

    def test_spatialize_rust(self) -> None:
        left, right = self.engine.spatialize(np.zeros(800, np.float32), SpatialParams(azimuth=30.0))
        assert left.dtype == np.float32
        assert right.dtype == np.float32

    def test_generate_chaos_with_initial_state(self) -> None:
        out = self.engine.generate_chaos(ChaosParams(initial_state=(0.1, 0.1, 0.1)), 0.05)
        assert out.dtype == np.float32
        assert len(out) == 400

    def test_generate_chaos_default_state(self) -> None:
        out = self.engine.generate_chaos(ChaosParams(), 0.05)
        assert len(out) == 400

    def test_binaural_chaos_rust(self) -> None:
        left, right = self.engine.binaural_chaos(BinauralParams(), ChaosParams(), 0.5, 0.05)
        assert left.dtype == np.float32
        assert right.dtype == np.float32

    def test_binaural_chaos_with_initial_state(self) -> None:
        left, right = self.engine.binaural_chaos(
            BinauralParams(), ChaosParams(initial_state=(0.1, 0.2, 0.3)), 0.5, 0.05
        )
        assert left.dtype == np.float32
        assert right.dtype == np.float32

    def test_isochronic_chaos_rust(self) -> None:
        mono = self.engine.isochronic_chaos(IsochronicParams(), ChaosParams(), 0.5, 0.05)
        assert mono.dtype == np.float32

    def test_isochronic_chaos_with_initial_state(self) -> None:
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
        params = GenerativeParams(
            model_path=str(GENERATIVE_FIXTURES / "tile_tanh.onnx"), latent_dim=16
        )
        out = self.engine.ai_soundscape(params, 400.0, 10.0, 0.1)
        assert out.dtype == np.float32 and out.shape == (800,)
        assert np.isfinite(out).all() and np.abs(out).max() <= 1.0

    def test_ai_soundscape_refuses_model_output_of_another_duration(self) -> None:
        """Output that cannot fill the requested duration exactly is never padded or cut."""
        params = GenerativeParams(
            model_path=str(GENERATIVE_FIXTURES / "tile_tanh.onnx"), latent_dim=16
        )
        with pytest.raises(RuntimeError, match="does not match the requested duration"):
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
        params = GenerativeParams(model_path=str(GENERATIVE_FIXTURES / fixture), latent_dim=16)
        with pytest.raises(RuntimeError, match=message):
            self.engine.ai_soundscape(params, 400.0, 10.0, 0.1)

    def test_ai_soundscape_without_model_file_refuses_instead_of_silence(self) -> None:
        """A model path that names no file raises from the native engine; no audio is invented."""
        with pytest.raises(RuntimeError, match="Generative model is unavailable"):
            self.engine.ai_soundscape(GenerativeParams(model_path="procedural"), 400.0, 10.0, 0.05)

    def test_mix_rust(self) -> None:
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
        monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)
        engine = AudioSynthesizer(sample_rate=8000)
        left, right = engine.spatialize(np.ones(400, np.float32), SpatialParams(azimuth=30.0))
        assert left.dtype == np.float32
        assert len(left) == 400
        assert len(right) == 400

    def test_noise_python_brown(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)
        engine = AudioSynthesizer(sample_rate=8000)
        assert engine.noise(NoiseParams(color="brown", amplitude=0.2), 0.1).shape == (800,)

    def test_mix_python_fallback(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)
        engine = AudioSynthesizer(sample_rate=8000)
        left, right = engine.mix(
            MixerParams(
                carriers=[{"carrier_hz": 200.0, "beat_hz": 8.0, "amplitude": 0.5}],
                ramp_seconds=0.0,
            ),
            0.1,
        )
        assert left.dtype == np.float32
        assert len(left) == 800
        assert len(right) == 800

    def test_mix_python_fallback_default_carrier(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)
        engine = AudioSynthesizer(sample_rate=8000)
        # Empty carriers fall through to the built-in 400/10 carrier.
        left, right = engine.mix(MixerParams(carriers=[], ramp_seconds=0.0), 0.1)
        assert len(left) == 800
        assert len(right) == 800


class TestAudioSynthesizerGuards:
    """Constructor and duration validation, plus the Rust-exclusive guard."""

    def test_sample_rate_must_be_positive(self) -> None:
        with pytest.raises(ValueError, match="sample_rate must be positive"):
            AudioSynthesizer(sample_rate=0)

    def test_num_samples_rejects_zero_duration(self) -> None:
        with pytest.raises(ValueError, match="positive finite"):
            AudioSynthesizer(sample_rate=8000).binaural(BinauralParams(), 0.0)

    def test_num_samples_rejects_infinite_duration(self) -> None:
        with pytest.raises(ValueError, match="positive finite"):
            AudioSynthesizer(sample_rate=8000).binaural(BinauralParams(), float("inf"))

    def test_require_rust_noop_when_available(self) -> None:
        if not audio_engine_module._HAS_RUST:
            pytest.skip("Rust engine not built")
        _require_rust()  # must not raise when the extension is present

    def test_require_rust_raises_when_unavailable(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)
        with pytest.raises(RuntimeError, match="maturin"):
            _require_rust()

    def test_chaos_generators_have_numpy_floor_without_rust(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        # binaural/isochronic chaos now run on the NumPy floor; only the ONNX
        # generative soundscape remains Rust-exclusive.
        monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)
        engine = AudioSynthesizer(8000)
        left, right = engine.binaural_chaos(BinauralParams(), ChaosParams(), 0.5, 0.1)
        assert len(left) == 800 and len(right) == 800
        mono = engine.isochronic_chaos(IsochronicParams(), ChaosParams(), 0.5, 0.1)
        assert len(mono) == 800

    def test_ai_soundscape_still_requires_rust(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(audio_engine_module, "_HAS_RUST", False)
        engine = AudioSynthesizer()
        with pytest.raises(RuntimeError, match="fluctara_engine not available"):
            engine.ai_soundscape(GenerativeParams(model_path="x"), 400.0, 10.0, 0.1)


class TestWavMonoAndPerformance:
    def test_mono_to_wav_bytes_duplicates_to_stereo(self) -> None:
        wav = mono_to_wav_bytes(np.zeros(500, dtype=np.float32), 44100)
        assert wav[:4] == b"RIFF"
        channels = struct.unpack_from("<H", wav, 22)[0]
        assert channels == 2

    def test_generation_budget(self) -> None:
        if not audio_engine_module._HAS_RUST:
            pytest.skip("Rust engine not built")
        engine = AudioSynthesizer(sample_rate=44100)
        start = time.perf_counter()
        for _ in range(50):
            left, right = engine.binaural(BinauralParams(), 0.1)
            stereo_to_wav_bytes(left, right, 44100)
        elapsed = time.perf_counter() - start
        assert elapsed < perf_budget(6.0), f"binaural+encode too slow: {elapsed:.3f}s"
