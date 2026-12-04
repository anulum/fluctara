# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Stateful block DSP tests
"""Pink noise and lowpass stages equal the compiled engine and continue across blocks.

Reference samples were produced by ``fluctara_engine`` built from ``fluctara-rs`` at
``4abe48c6``; they pin the Python floor even where the extension is not installed.
"""

from __future__ import annotations

import math
import types
from collections.abc import Iterator

import numpy as np
import pytest

from fluctara.audio import stateful_dsp
from fluctara.audio.stateful_dsp import (
    ZERO_SEED_SUBSTITUTE,
    BiquadLowpass,
    BrownNoiseStream,
    PinkNoiseStream,
)
from tests.unit._module_copy import fresh_copy

_SEED_42_HEAD = [
    -0.1796359121799469,
    -0.063315749168396,
    -0.036064986139535904,
    -0.15549184381961823,
]
_SEED_42_AT_65536 = [0.19753926992416382, 0.31267014145851135, 0.22683440148830414]
_BROWN_42_HEAD = [
    -0.019999999552965164,
    -0.014947948046028614,
    -0.013183427974581718,
    -0.02686707116663456,
]
#: Samples 10 084 to 10 087 of seed 42: 16 Hz leaky HPF stays bounded instead of pinning to +1.
_BROWN_42_AT_10084 = [
    0.4019196331501007,
    0.4137495756149292,
    0.4164131283760071,
    0.41260454058647156,
]
_BROWN_42_AT_65536 = [0.23388545215129852, 0.24726131558418274, 0.24338790774345398]
_BROWN_0_HEAD = [-0.013771752826869488, -0.008336205035448074, -0.011917315423488617]
_SEED_0_HEAD = [-0.12369506806135178, -0.026023147627711296, -0.05727756768465042]
_IMPULSE_280_HZ_AT_2_KHZ = [
    0.11734478611901293,
    0.331521131521127,
    0.3563462181349466,
    0.19639740056457616,
    0.057096822218565116,
    -0.010736668188426078,
    -0.025678646483082518,
    -0.018027047600521755,
]


@pytest.fixture
def python_floor(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Run the noise stream without the compiled generator."""
    monkeypatch.setattr(stateful_dsp, "_HAS_RUST", False)
    yield


@pytest.mark.usefixtures("python_floor")
def test_python_floor_reproduces_the_compiled_generator_samples() -> None:
    """The floor's samples equal the engine's at the start and past a 65 536-sample block."""
    stream = PinkNoiseStream(42)
    head = stream.take(4)
    stream.take(65_536 - 4)
    assert head.dtype == np.float32
    assert head.tolist() == _SEED_42_HEAD
    assert stream.take(3).tolist() == _SEED_42_AT_65536


@pytest.mark.usefixtures("python_floor")
def test_python_floor_substitutes_the_engine_seed_for_zero() -> None:
    """Seed zero starts from the engine's substitute state instead of a stuck generator."""
    assert PinkNoiseStream(0).take(3).tolist() == _SEED_0_HEAD
    assert PinkNoiseStream(ZERO_SEED_SUBSTITUTE).take(3).tolist() == _SEED_0_HEAD


@pytest.mark.usefixtures("python_floor")
def test_python_floor_reproduces_the_compiled_brown_samples() -> None:
    """Brown samples equal the 16 Hz leaky-HPF engine at start, mid-stream, and past a block."""
    stream = BrownNoiseStream(42)
    assert stream.take(4).tolist() == _BROWN_42_HEAD
    stream.take(10_084 - 4)
    assert stream.take(4).tolist() == _BROWN_42_AT_10084
    stream.take(65_536 - 10_088)
    assert stream.take(3).tolist() == _BROWN_42_AT_65536
    assert BrownNoiseStream(0).take(3).tolist() == _BROWN_0_HEAD

    # Exercise the safety-clamp restart path on the Python floor as well.
    clamped = BrownNoiseStream(1)
    clamped._level = 1.0
    max_positive_states = np.full(8, (1 << 64) - 1, dtype=np.uint64)
    clamped_out = clamped._shape(max_positive_states)
    assert np.all(clamped_out == np.float32(1.0))


@pytest.mark.parametrize("colour", [PinkNoiseStream, BrownNoiseStream])
@pytest.mark.parametrize("compiled", [True, False])
def test_blocks_continue_the_stream_exactly(
    compiled: bool,
    colour: type[PinkNoiseStream] | type[BrownNoiseStream],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Uneven blocks, including an empty one, concatenate to one uninterrupted draw."""
    if compiled:
        pytest.importorskip("fluctara_engine")
    else:
        monkeypatch.setattr(stateful_dsp, "_HAS_RUST", False)
    whole = colour(7).take(25_000)
    stream = colour(7)
    parts = [stream.take(size) for size in (1, 0, 1_234, 3_765, 20_000)]
    assert np.array_equal(np.concatenate(parts), whole)


def test_python_floor_equals_the_installed_engine(monkeypatch: pytest.MonkeyPatch) -> None:
    """Across colours, seeds and block sizes the floor and the engine agree bit for bit."""
    pytest.importorskip("fluctara_engine")
    for colour in (PinkNoiseStream, BrownNoiseStream):
        for seed in (1, 123_456_789, 2**64 - 1):
            compiled = colour(seed)
            with monkeypatch.context() as floor:
                floor.setattr(stateful_dsp, "_HAS_RUST", False)
                python = colour(seed)
            for size in (17, 4_096, 99_999):
                assert np.array_equal(python.take(size), compiled.take(size))


def test_stream_uses_the_compiled_generator_when_present(monkeypatch: pytest.MonkeyPatch) -> None:
    """With the extension available the stream asks it for pink noise of unit amplitude."""
    calls: list[tuple[str, float, int]] = []

    class Generator:
        """Records the stream's requests."""

        def __init__(self, seed: int) -> None:
            """Accept the stream's seed."""
            assert seed == 9

        def generate(self, color: str, amplitude: float, frames: int) -> list[float]:
            """Record the request and return a ramp."""
            calls.append((color, amplitude, frames))
            return [float(index) for index in range(frames)]

    monkeypatch.setattr(stateful_dsp, "_HAS_RUST", True)
    monkeypatch.setattr(stateful_dsp, "RustNoiseGenerator", Generator, raising=False)
    samples = PinkNoiseStream(9).take(3)
    assert samples.dtype == np.float32
    assert samples.tolist() == [0.0, 1.0, 2.0]
    assert BrownNoiseStream(9).take(2).tolist() == [0.0, 1.0]
    assert calls == [("pink", 1.0, 3), ("brown", 1.0, 2)]


@pytest.mark.parametrize("seed", [-1, 2**64])
def test_stream_rejects_a_seed_outside_64_bits(seed: int) -> None:
    """Seeds must fit the engine's unsigned 64-bit state."""
    with pytest.raises(ValueError, match="unsigned 64-bit"):
        PinkNoiseStream(seed)


def test_stream_rejects_a_negative_block() -> None:
    """A block cannot have fewer than zero samples."""
    with pytest.raises(ValueError, match="negative"):
        PinkNoiseStream(1).take(-1)


def test_module_detects_the_compiled_extension(monkeypatch: pytest.MonkeyPatch) -> None:
    """The flag follows whether ``fluctara_engine`` imports, checked on fresh module copies."""
    installed = stateful_dsp._HAS_RUST
    fake = types.ModuleType("fluctara_engine")
    fake.__dict__["RustNoiseGenerator"] = object
    absent = {"fluctara_engine": None}
    assert fresh_copy(stateful_dsp, monkeypatch, modules=absent)._HAS_RUST is False
    present = {"fluctara_engine": fake}
    assert fresh_copy(stateful_dsp, monkeypatch, modules=present)._HAS_RUST is True
    assert fresh_copy(stateful_dsp, monkeypatch)._HAS_RUST is installed


def test_lowpass_impulse_response_matches_the_compiled_filter() -> None:
    """The first samples of the 280 Hz impulse response at 2 kHz equal the engine's."""
    impulse = np.zeros(8)
    impulse[0] = 1.0
    response = BiquadLowpass(2_000.0, 280.0, 0.707).apply(impulse)
    assert response.dtype == np.float64
    assert np.max(np.abs(response - np.asarray(_IMPULSE_280_HZ_AT_2_KHZ))) < 1e-15


def test_lowpass_equals_the_installed_engine_over_blocks() -> None:
    """Filtering noise in uneven blocks, one empty, agrees with the compiled filter to 1e-15."""
    engine = pytest.importorskip("fluctara_engine")
    signal = np.random.default_rng(3).normal(size=20_000)
    compiled = engine.RustBiquadFilter("lowpass", 2_000.0, 420.0, 0.707).filter(signal.tolist())
    lowpass = BiquadLowpass(2_000.0, 420.0, 0.707)
    cuts = [1, 1, 7_000, 7_001]
    blocks = np.concatenate([lowpass.apply(part) for part in np.split(signal, cuts)])
    assert np.max(np.abs(blocks - np.asarray(compiled))) < 1e-15


def test_lowpass_keeps_its_state_across_an_empty_block() -> None:
    """An empty block neither returns samples nor disturbs the filter's memory."""
    signal = np.random.default_rng(4).normal(size=300)
    whole = BiquadLowpass(2_000.0, 300.0, 0.707).apply(signal)
    lowpass = BiquadLowpass(2_000.0, 300.0, 0.707)
    head = lowpass.apply(signal[:100])
    assert lowpass.apply(signal[:0]).shape == (0,)
    assert np.array_equal(np.concatenate((head, lowpass.apply(signal[100:]))), whole)


def test_lowpass_passes_dc_and_halves_power_at_the_cutoff_for_butterworth_q() -> None:
    """A unit step settles at one and a cutoff tone keeps half its power at Q = 1/√2."""
    lowpass = BiquadLowpass(8_000.0, 500.0, 1.0 / math.sqrt(2.0))
    assert lowpass.apply(np.ones(4_000))[-1] == pytest.approx(1.0, abs=1e-12)
    tone = np.sin(2.0 * np.pi * 500.0 * np.arange(80_000) / 8_000.0)
    settled = BiquadLowpass(8_000.0, 500.0, 1.0 / math.sqrt(2.0)).apply(tone)[40_000:]
    assert float(np.mean(settled**2)) / 0.5 == pytest.approx(0.5, abs=1e-3)


@pytest.mark.parametrize(
    ("sample_rate", "cutoff_hz", "q", "message"),
    [
        (0.0, 100.0, 0.7, "sample_rate"),
        (math.inf, 100.0, 0.7, "sample_rate"),
        (2_000.0, 0.0, 0.7, "cutoff_hz"),
        (2_000.0, 1_000.0, 0.7, "cutoff_hz"),
        (2_000.0, 100.0, 0.0, "q"),
        (2_000.0, 100.0, math.nan, "q"),
    ],
)
def test_lowpass_rejects_an_invalid_design(
    sample_rate: float, cutoff_hz: float, q: float, message: str
) -> None:
    """Sample rate, cutoff below Nyquist and quality factor are checked before design."""
    with pytest.raises(ValueError, match=message):
        BiquadLowpass(sample_rate, cutoff_hz, q)
