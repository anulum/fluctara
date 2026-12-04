# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Test generator streams
"""The block-by-block generator streams write the bytes of the whole renders they replace.

The oracle is :class:`~fluctara.audio.synthesizer.AudioSynthesizer` followed by
``stereo_to_wav_bytes``, the path the ``/api/v1/audio`` routes took before they streamed.
Every render here spans more than one 65 536-frame block, so a discontinuity at a block
boundary changes the bytes. Each case runs on the NumPy floor and, when it is installed,
on the compiled engine; recorded engine stand-ins cover the engine branches without it.
"""

from __future__ import annotations

import io
import zipfile
from collections.abc import Iterator
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest

from fluctara.audio import generator_streams as streams
from fluctara.audio import synthesizer
from fluctara.audio.chaos import ChaosTrajectory
from fluctara.audio.lut_mixer import mixer_carriers, mixer_stereo
from fluctara.audio.pcm_stream import PcmWavStream
from fluctara.audio.synthesizer import (
    AudioSynthesizer,
    BinauralParams,
    ChaosParams,
    IsochronicParams,
    MixerParams,
    MonauralParams,
    NoiseParams,
    mono_to_wav_bytes,
    stereo_to_wav_bytes,
)
from fluctara.audio.zip_stream import StoredZipStream

#: 8.5 s at 8 kHz: 68 000 frames, one full block and a partial one.
RATE = 8000
SECONDS = 8.5
BACKENDS = [
    "floor",
    pytest.param(
        "engine",
        marks=pytest.mark.skipif(not synthesizer._HAS_RUST, reason="needs fluctara_engine"),
    ),
]
CARRIERS: list[dict[str, Any]] = [
    {"type": "binaural", "carrier_hz": 210.0, "beat_hz": 7.5, "amplitude": 0.45},
    {
        "type": "isochronic",
        "carrier_hz": 330.0,
        "beat_hz": 11.0,
        "amplitude": 0.35,
        "duty_cycle": 0.4,
        "edge_samples": 90,
    },
]


@pytest.fixture(params=BACKENDS)
def backend(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> str:
    """Run a case on the NumPy floor or the compiled engine."""
    name: str = request.param
    if name == "floor":
        monkeypatch.setattr(synthesizer, "_HAS_RUST", False)
    return name


def _body(stream: PcmWavStream | StoredZipStream) -> bytes:
    """Encode a stream completely and check it is exactly its declared size."""
    body = b"".join(stream.iter_bytes())
    assert len(body) == stream.content_length
    return body


def _synthesizer() -> AudioSynthesizer:
    """A whole-render synthesizer on the backend the fixture selected."""
    return AudioSynthesizer(RATE)


@pytest.mark.parametrize("bit_depth", [16, 24, 32])
def test_binaural_matches_the_whole_render(backend: str, bit_depth: Any) -> None:
    """A binaural beat with a phase offset writes the whole render's bytes."""
    params = BinauralParams(carrier_hz=440.0, beat_hz=6.25, amplitude=0.7, phase_offset=1.3)
    left, right = _synthesizer().binaural(params, SECONDS)
    stream = streams.binaural_stream(
        carrier_hz=440.0,
        beat_hz=6.25,
        amplitude=0.7,
        phase_offset=1.3,
        duration_s=SECONDS,
        sample_rate=RATE,
        bit_depth=bit_depth,
    )
    assert _body(stream) == stereo_to_wav_bytes(left, right, RATE, bit_depth)


@pytest.mark.parametrize(("amplitude", "bit_depth"), [(0.8, 16), (0.35, 24), (0.0, 32)])
def test_monaural_matches_the_whole_render(backend: str, amplitude: float, bit_depth: Any) -> None:
    """A monaural beat is normalised over the whole render; silence keeps each zero's sign."""
    params = MonauralParams(carrier_hz=200.0, beat_hz=9.0, amplitude=amplitude, phase_offset=0.4)
    mono = _synthesizer().monaural(params, SECONDS)
    stream = streams.monaural_stream(
        carrier_hz=200.0,
        beat_hz=9.0,
        amplitude=amplitude,
        phase_offset=0.4,
        duration_s=SECONDS,
        sample_rate=RATE,
        bit_depth=bit_depth,
    )
    assert _body(stream) == stereo_to_wav_bytes(mono, mono, RATE, bit_depth)


@pytest.mark.parametrize("bit_depth", [16, 32])
def test_isochronic_matches_the_whole_render(backend: str, bit_depth: Any) -> None:
    """An isochronic tone with shaped edges writes the whole render's bytes."""
    params = IsochronicParams(
        carrier_hz=340.0, pulse_hz=13.0, amplitude=0.6, duty_cycle=0.3, edge_samples=120
    )
    mono = _synthesizer().isochronic(params, SECONDS)
    stream = streams.isochronic_stream(
        carrier_hz=340.0,
        pulse_hz=13.0,
        amplitude=0.6,
        duty_cycle=0.3,
        edge_samples=120,
        duration_s=SECONDS,
        sample_rate=RATE,
        bit_depth=bit_depth,
    )
    assert _body(stream) == stereo_to_wav_bytes(mono, mono, RATE, bit_depth)


@pytest.mark.parametrize("color", ["white", "pink", "brown", "blue", "violet"])
def test_noise_matches_the_whole_render(backend: str, color: Any) -> None:
    """Every noise colour continues its filters across blocks exactly."""
    mono = _synthesizer().noise(NoiseParams(color=color, amplitude=0.4, seed=7), SECONDS)
    stream = streams.noise_stream(
        color=color, amplitude=0.4, seed=7, duration_s=SECONDS, sample_rate=RATE, bit_depth=24
    )
    assert _body(stream) == stereo_to_wav_bytes(mono, mono, RATE, 24)


def test_mix_matches_the_whole_render(backend: str) -> None:
    """The stereo mix, with its fades over block boundaries, writes the whole render's bytes."""
    params = MixerParams(carriers=CARRIERS, master_amplitude=0.9, ramp_seconds=5.0)
    left, right = _synthesizer().mix(params, SECONDS)
    stream = streams.mix_stream(
        CARRIERS,
        master_amplitude=0.9,
        ramp_seconds=5.0,
        duration_s=SECONDS,
        sample_rate=RATE,
        bit_depth=16,
    )
    assert _body(stream) == stereo_to_wav_bytes(left, right, RATE, 16)


def test_multichannel_stems_match_the_whole_render(backend: str) -> None:
    """Each stem is the whole render's stem WAV, in carrier order, at the declared size."""
    params = MixerParams(carriers=CARRIERS, master_amplitude=0.9, ramp_seconds=2.0)
    channels = _synthesizer().mix_multichannel(params, SECONDS)
    carriers = mixer_carriers(CARRIERS)
    archive = streams.multichannel_archive(
        carriers, master_amplitude=0.9, duration_s=SECONDS, sample_rate=RATE, bit_depth=32
    )
    body = _body(archive)
    assert len(body) == streams.multichannel_archive_bytes(
        carriers, duration_s=SECONDS, sample_rate=RATE, bit_depth=32
    )
    with zipfile.ZipFile(io.BytesIO(body)) as unpacked:
        assert unpacked.testzip() is None
        assert unpacked.namelist() == [f"{name}.wav" for name in channels]
        for name, samples in channels.items():
            assert unpacked.read(f"{name}.wav") == mono_to_wav_bytes(samples, RATE, 32)


@pytest.mark.parametrize(
    ("attractor", "dt", "initial_state"),
    [
        ("lorenz", 0.01, None),
        ("rossler", 0.05, (0.5, -1.0, 2.0)),
        ("lorenz", 0.01, (0.0, 0.0, 0.0)),
    ],
)
def test_chaos_matches_the_whole_render(
    backend: str, attractor: str, dt: float, initial_state: tuple[float, float, float] | None
) -> None:
    """A modulation is normalised over its whole trajectory; one at a fixed point is silent."""
    params = ChaosParams(attractor_type=attractor, dt=dt, initial_state=initial_state)
    mono = _synthesizer().generate_chaos(params, SECONDS)
    stream = streams.chaos_stream(
        attractor_type=attractor,
        dt=dt,
        initial_state=initial_state,
        duration_s=SECONDS,
        sample_rate=RATE,
        bit_depth=16,
    )
    assert _body(stream) == stereo_to_wav_bytes(mono, mono, RATE, 16)


def test_fixed_point_chaos_is_silent(backend: str) -> None:
    """At the Lorenz fixed point the modulation has no range and is written as silence."""
    stream = streams.chaos_stream(
        attractor_type="lorenz",
        dt=0.01,
        initial_state=(0.0, 0.0, 0.0),
        duration_s=0.1,
        sample_rate=RATE,
        bit_depth=16,
    )
    assert _body(stream)[44:] == bytes(800 * 4)


def test_diverging_chaos_is_refused(backend: str) -> None:
    """A step at which the attractor leaves the finite numbers has no modulation to write."""
    with pytest.raises(streams.ChaosDivergence, match="the chen attractor diverges at dt=0.1"):
        streams.chaos_stream(
            attractor_type="chen",
            dt=0.1,
            initial_state=None,
            duration_s=SECONDS,
            sample_rate=RATE,
            bit_depth=16,
        )


def test_a_non_finite_block_from_any_chaos_source_is_refused(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The stream refuses a non-finite block even if a chaos source ever lets one through.

    Both shipped sources already refuse divergence before yielding, so this guards the
    stream's own contract against a future source that does not.
    """

    def leaky_source(
        attractor_type: str, dt: float, initial_state: object, frames: int
    ) -> Iterator[npt.NDArray[np.float64]]:
        del attractor_type, dt, initial_state, frames
        yield np.array([0.25, np.nan, -0.25], dtype=np.float64)

    monkeypatch.setattr(streams, "_raw_chaos", leaky_source)
    with pytest.raises(streams.ChaosDivergence, match="the lorenz attractor diverges at dt=0.01"):
        streams.chaos_stream(
            attractor_type="lorenz",
            dt=0.01,
            initial_state=None,
            duration_s=SECONDS,
            sample_rate=RATE,
            bit_depth=16,
        )


def test_over_ceiling_and_runtime_diverging_chaos_are_refused(backend: str) -> None:
    """Per-attractor dt ceilings and runtime blow-ups raise ChaosDivergence on both backends."""
    with pytest.raises(streams.ChaosDivergence, match="the lorenz attractor diverges at dt=0.1"):
        streams.chaos_stream(
            attractor_type="lorenz",
            dt=0.1,
            initial_state=None,
            duration_s=0.1,
            sample_rate=RATE,
            bit_depth=16,
        )
    with pytest.raises(streams.ChaosDivergence, match="the chen attractor diverges at dt=0.01"):
        streams.chaos_stream(
            attractor_type="chen",
            dt=0.01,
            initial_state=(1e5, 1e5, 1e5),
            duration_s=0.1,
            sample_rate=RATE,
            bit_depth=16,
        )


def test_unknown_attractor_is_refused(backend: str) -> None:
    """Every chaos stream refuses an attractor neither backend knows."""
    with pytest.raises(ValueError, match="duffing"):
        streams.chaos_stream(
            attractor_type="duffing",
            dt=0.01,
            initial_state=None,
            duration_s=0.1,
            sample_rate=RATE,
            bit_depth=16,
        )
    with pytest.raises(ValueError, match="duffing"):
        streams.binaural_chaos_stream(
            carrier_hz=200.0,
            beat_hz=5.0,
            amplitude=0.5,
            phase_offset=0.0,
            chaos_type="duffing",
            chaos_intensity=0.5,
            duration_s=0.1,
            sample_rate=RATE,
            bit_depth=16,
        )
    with pytest.raises(ValueError, match="duffing"):
        streams.isochronic_chaos_stream(
            carrier_hz=200.0,
            pulse_hz=5.0,
            amplitude=0.5,
            duty_cycle=0.5,
            edge_samples=10,
            chaos_type="duffing",
            chaos_intensity=0.5,
            duration_s=0.1,
            sample_rate=RATE,
            bit_depth=16,
        )


def test_binaural_chaos_matches_the_whole_render(backend: str) -> None:
    """The modulated beat continues one trajectory and both phases across blocks."""
    params = BinauralParams(carrier_hz=250.0, beat_hz=4.0, amplitude=0.6, phase_offset=0.7)
    left, right = _synthesizer().binaural_chaos(params, ChaosParams("rossler"), 0.8, SECONDS)
    stream = streams.binaural_chaos_stream(
        carrier_hz=250.0,
        beat_hz=4.0,
        amplitude=0.6,
        phase_offset=0.7,
        chaos_type="rossler",
        chaos_intensity=0.8,
        duration_s=SECONDS,
        sample_rate=RATE,
        bit_depth=32,
    )
    assert _body(stream) == stereo_to_wav_bytes(left, right, RATE, 32)


def test_isochronic_chaos_matches_the_whole_render(backend: str) -> None:
    """The modulated tone continues one trajectory and the pulse clock across blocks."""
    params = IsochronicParams(
        carrier_hz=300.0, pulse_hz=9.0, amplitude=0.5, duty_cycle=0.6, edge_samples=40
    )
    mono = _synthesizer().isochronic_chaos(params, ChaosParams("lorenz"), 0.5, SECONDS)
    stream = streams.isochronic_chaos_stream(
        carrier_hz=300.0,
        pulse_hz=9.0,
        amplitude=0.5,
        duty_cycle=0.6,
        edge_samples=40,
        chaos_type="lorenz",
        chaos_intensity=0.5,
        duration_s=SECONDS,
        sample_rate=RATE,
        bit_depth=24,
    )
    assert _body(stream) == stereo_to_wav_bytes(mono, mono, RATE, 24)


class _RecordedChaosEngine:
    """Stand-in for the engine integrator: the NumPy trajectory behind its block interface."""

    def __init__(self, attractor_type: str, dt: float) -> None:
        """Start at the engine's default state."""
        self.attractor_type, self.dt = attractor_type, dt
        self.trajectory = ChaosTrajectory(attractor_type, dt, None)

    def set_state(self, x: float, y: float, z: float) -> None:
        """Restart the trajectory at ``(x, y, z)``."""
        self.trajectory = ChaosTrajectory(self.attractor_type, self.dt, (x, y, z))

    def raw_modulation(self, n: int) -> list[float]:
        """Continue the trajectory by ``n`` projections."""
        values: list[float] = self.trajectory.take(n).tolist()
        return values


def _level(engine: _RecordedChaosEngine, amplitude: float, intensity: float, n: int) -> Any:
    """The floor's amplitude law over the stand-in's next ``n`` values."""
    values = engine.trajectory.take(n)
    return amplitude * np.maximum(0.0, 1.0 + intensity * (values / 20.0))


class _RecordedBinauralGenerator:
    """Stand-in for the engine's block binaural generator, computing the floor's samples."""

    def __init__(self, sample_rate: int) -> None:
        """Bind the sample rate."""
        self.sample_rate = sample_rate

    def generate_chaos_modulated_from(
        self,
        carrier_hz: float,
        beat_hz: float,
        amplitude: float,
        phase_offset: float,
        engine: _RecordedChaosEngine,
        intensity: float,
        start: int,
        count: int,
    ) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]:
        """Samples ``start`` to ``start + count`` of the modulated beat."""
        level = _level(engine, amplitude, intensity, count)
        t = np.arange(start, start + count, dtype=np.float64) / self.sample_rate
        left = level * np.sin(2.0 * np.pi * carrier_hz * t + phase_offset)
        right = level * np.sin(2.0 * np.pi * (carrier_hz + beat_hz) * t + phase_offset)
        return left.astype(np.float32), right.astype(np.float32)


class _RecordedIsochronicGenerator:
    """Stand-in for the engine's block isochronic generator, computing the floor's samples."""

    def __init__(self, sample_rate: int) -> None:
        """Bind the sample rate."""
        self.sample_rate = sample_rate

    def generate_chaos_modulated_from(
        self,
        carrier_hz: float,
        pulse_hz: float,
        amplitude: float,
        duty_cycle: float,
        edge_samples: int,
        engine: _RecordedChaosEngine,
        intensity: float,
        start: int,
        count: int,
    ) -> npt.NDArray[np.float32]:
        """Samples ``start`` to ``start + count`` of the modulated tone."""
        unit = IsochronicParams(carrier_hz, pulse_hz, 1.0, duty_cycle, edge_samples)
        base = synthesizer.python_isochronic_range(unit, start, start + count, self.sample_rate)
        level = _level(engine, amplitude, intensity, count)
        samples: npt.NDArray[np.float32] = (level * base.astype(np.float64)).astype(np.float32)
        return samples


def _floor_and_recorded(monkeypatch: pytest.MonkeyPatch, render: Any) -> Iterator[bytes]:
    """Render once on the floor and once through the recorded engine stand-ins."""
    monkeypatch.setattr(synthesizer, "_HAS_RUST", False)
    yield _body(render())
    monkeypatch.setattr(synthesizer, "_HAS_RUST", True)
    monkeypatch.setattr(synthesizer, "RustChaosEngine", _RecordedChaosEngine, raising=False)
    monkeypatch.setattr(
        synthesizer, "RustBinauralGenerator", _RecordedBinauralGenerator, raising=False
    )
    monkeypatch.setattr(
        synthesizer, "RustIsochronicGenerator", _RecordedIsochronicGenerator, raising=False
    )
    yield _body(render())


@pytest.mark.parametrize(
    "render",
    [
        lambda: streams.chaos_stream(
            attractor_type="lorenz",
            dt=0.01,
            initial_state=(1.5, 0.5, 3.0),
            duration_s=SECONDS,
            sample_rate=RATE,
            bit_depth=16,
        ),
        lambda: streams.binaural_chaos_stream(
            carrier_hz=250.0,
            beat_hz=4.0,
            amplitude=0.6,
            phase_offset=0.7,
            chaos_type="lorenz",
            chaos_intensity=0.8,
            duration_s=SECONDS,
            sample_rate=RATE,
            bit_depth=16,
        ),
        lambda: streams.isochronic_chaos_stream(
            carrier_hz=300.0,
            pulse_hz=9.0,
            amplitude=0.5,
            duty_cycle=0.6,
            edge_samples=40,
            chaos_type="lorenz",
            chaos_intensity=0.5,
            duration_s=SECONDS,
            sample_rate=RATE,
            bit_depth=16,
        ),
    ],
    ids=["chaos", "binaural_chaos", "isochronic_chaos"],
)
def test_engine_block_calls_continue_one_trajectory(
    monkeypatch: pytest.MonkeyPatch, render: Any
) -> None:
    """Engine blocks share one integrator and pass each block's start sample.

    Stand-ins that compute the floor's samples behind the engine's block interface write the
    floor's bytes only if every block continues the same integrator from the right sample.
    """
    floor, recorded = _floor_and_recorded(monkeypatch, render)
    assert recorded == floor


class _RecordedMixer:
    """Stand-in for the engine mixer: the exact NumPy port behind its range interface."""

    def __init__(
        self,
        carriers: list[dict[str, Any]],
        sample_rate: int,
        master_amplitude: float,
        ramp_seconds: float,
    ) -> None:
        """Hold the mix settings."""
        self.carriers = mixer_carriers(carriers)
        self.sample_rate, self.master, self.ramp = sample_rate, master_amplitude, ramp_seconds

    def generate_range(
        self, frames: int, start: int, count: int
    ) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]:
        """Samples ``start`` to ``start + count`` of the mix of ``frames`` samples."""
        return mixer_stereo(
            self.carriers,
            sample_rate=self.sample_rate,
            master_amplitude=self.master,
            ramp_seconds=self.ramp,
            frames=frames,
            start=start,
            stop=start + count,
        )


def test_engine_mixer_ranges_are_written_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """With the engine the mix is read from its mixer range by range, from the first sample."""

    def render() -> PcmWavStream:
        """Mix the test carriers across a block boundary."""
        return streams.mix_stream(
            CARRIERS,
            master_amplitude=0.9,
            ramp_seconds=5.0,
            duration_s=SECONDS,
            sample_rate=RATE,
            bit_depth=16,
        )

    monkeypatch.setattr(synthesizer, "_HAS_RUST", False)
    floor = _body(render())
    monkeypatch.setattr(synthesizer, "_HAS_RUST", True)
    monkeypatch.setattr(synthesizer, "RustMultiCarrierMixer", _RecordedMixer, raising=False)
    assert _body(render()) == floor


def test_engine_class_follows_the_engine_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    """An engine class is offered only while the engine is marked installed."""
    monkeypatch.setattr(synthesizer, "_HAS_RUST", False)
    assert synthesizer.engine_class("RustChaosEngine") is None
    monkeypatch.setattr(synthesizer, "_HAS_RUST", True)
    monkeypatch.setattr(synthesizer, "RustChaosEngine", _RecordedChaosEngine, raising=False)
    assert synthesizer.engine_class("RustChaosEngine") is _RecordedChaosEngine
