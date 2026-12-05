# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multi-carrier mixer port tests
"""The NumPy mixer equals the compiled multi-carrier mixer sample for sample.

Reference samples were produced by ``fluctara_engine`` built from ``fluctara-rs`` at
``35d401db``; they pin the port where the extension is not installed. Where it is
installed, renders and refusals are compared with the engine directly.
"""

from __future__ import annotations

import math
from collections.abc import Callable, Mapping
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest

from fluctara.audio.lut_mixer import (
    MixerCarrier,
    channel_names,
    mixer_carriers,
    mixer_channels,
    mixer_stereo,
)

_CARRIERS: list[dict[str, Any]] = [
    {"type": "binaural", "carrier_hz": 250.0, "beat_hz": 6.0, "amplitude": 0.8},
    {
        "type": "isochronic",
        "carrier_hz": 3000.0,
        "beat_hz": 40.0,
        "amplitude": 0.5,
        "duty_cycle": 0.3,
        "edge_samples": 64,
    },
]
_LEFT_AT_100 = [-2.8760219720425084e-05, -3.153429497615434e-05, -3.659231151686981e-05]
_RIGHT_AT_30000 = [0.44472670555114746, 0.45760378241539, 0.4593108892440796]
_CHANNELS_AT_1500 = {
    "ch_0_L": [-0.014531183987855911, -0.03873220831155777],
    "ch_0_R": [-0.6558796167373657, -0.661989152431488],
    "ch_1": [0.0, 0.0],
}

#: Mixes that exercise every branch of the engine: loudness balance, a pulse whose
#: edges exceed half its on-time and clamp cleanly, a zero pulse rate, a ramp
#: longer than half the render, a NaN carrier and an amplitude beyond 32-bit float.
_ENGINE_CASES: list[tuple[list[dict[str, Any]], int, float, float, int]] = [
    (_CARRIERS, 44_100, 0.85, 0.25, 44_100),
    (
        [
            {"type": "binaural", "carrier_hz": 100.0, "beat_hz": 4.0, "amplitude": 0.7},
            {"type": "binaural", "carrier_hz": 1000.0, "beat_hz": 7.0, "amplitude": 0.3},
            {
                "type": "isochronic",
                "carrier_hz": 4000.0,
                "beat_hz": 13.3,
                "amplitude": 0.9,
                "duty_cycle": 0.003,
                "edge_samples": 300,
            },
        ],
        48_000,
        1.0,
        0.3,
        50_001,
    ),
    (
        [
            {
                "type": "isochronic",
                "carrier_hz": 340.0,
                "beat_hz": 0.0,
                "amplitude": 0.6,
                "duty_cycle": 1.0,
                "edge_samples": 0,
            }
        ],
        8_000,
        0.5,
        10.0,
        7_777,
    ),
    (
        [
            {"type": "binaural", "carrier_hz": math.nan, "beat_hz": 1.0, "amplitude": 0.5},
            {"type": "binaural", "carrier_hz": 440.0, "beat_hz": 1.0, "amplitude": 1e300},
            {
                "type": "isochronic",
                "carrier_hz": 90.0,
                "beat_hz": 5.0,
                "amplitude": 0.4,
                "duty_cycle": math.nan,
            },
        ],
        22_050,
        0.7,
        math.nan,
        3_001,
    ),
]


def _stereo(
    carriers: list[dict[str, Any]], rate: int, master: float, ramp: float, frames: int
) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.float32]]:
    """Render a whole mix with the port."""
    return mixer_stereo(
        mixer_carriers(carriers),
        sample_rate=rate,
        master_amplitude=master,
        ramp_seconds=ramp,
        frames=frames,
        start=0,
        stop=frames,
    )


def test_stereo_samples_equal_the_compiled_mixer_reference() -> None:
    """Samples inside the fade and past it match the engine's recorded output."""
    left, right = _stereo(_CARRIERS, 44_100, 0.85, 0.25, 44_100)
    assert left.dtype == np.float32
    assert left[100:103].tolist() == _LEFT_AT_100
    assert right[30_000:30_003].tolist() == _RIGHT_AT_30000
    assert left[-1] == 0.0


def test_channels_equal_the_compiled_mixer_reference_in_carrier_order() -> None:
    """Each carrier's own channel matches the engine; names follow the carriers."""
    channels = mixer_channels(
        mixer_carriers(_CARRIERS), sample_rate=44_100, master_amplitude=0.85, start=0, stop=2_000
    )
    assert list(channels) == ["ch_0_L", "ch_0_R", "ch_1"]
    assert {name: values[1500:1502].tolist() for name, values in channels.items()} == (
        _CHANNELS_AT_1500
    )


@pytest.mark.parametrize(("carriers", "rate", "master", "ramp", "frames"), _ENGINE_CASES)
def test_port_equals_the_installed_engine(
    carriers: list[dict[str, Any]], rate: int, master: float, ramp: float, frames: int
) -> None:
    """Stereo and per-carrier renders equal the compiled mixer, NaNs included."""
    engine = pytest.importorskip("fluctara_engine")
    mixer = engine.RustMultiCarrierMixer(carriers, rate, master, ramp)
    left, right = mixer.generate(frames)
    mine = _stereo(carriers, rate, master, ramp, frames)
    assert np.array_equal(np.asarray(left, dtype=np.float32), mine[0], equal_nan=True)
    assert np.array_equal(np.asarray(right, dtype=np.float32), mine[1], equal_nan=True)
    raw = mixer.generate_multichannel(frames)
    channels = mixer_channels(
        mixer_carriers(carriers), sample_rate=rate, master_amplitude=master, start=0, stop=frames
    )
    assert set(raw) == set(channels)
    for name, values in channels.items():
        assert np.array_equal(np.asarray(raw[name], dtype=np.float32), values, equal_nan=True)


def test_ranges_concatenate_to_one_render() -> None:
    """Rendering in pieces equals rendering at once, fade included."""
    parsed = mixer_carriers(_CARRIERS)
    whole = _stereo(_CARRIERS, 8_000, 0.9, 0.4, 9_000)
    pieces = [
        mixer_stereo(
            parsed,
            sample_rate=8_000,
            master_amplitude=0.9,
            ramp_seconds=0.4,
            frames=9_000,
            start=start,
            stop=min(start + 1_001, 9_000),
        )
        for start in range(0, 9_000, 1_001)
    ]
    assert np.array_equal(np.concatenate([left for left, _ in pieces]), whole[0])
    assert np.array_equal(np.concatenate([right for _, right in pieces]), whole[1])
    channel_pieces = [
        mixer_channels(parsed, sample_rate=8_000, master_amplitude=0.9, start=start, stop=stop)
        for start, stop in ((0, 400), (400, 1_000))
    ]
    whole_channels = mixer_channels(
        parsed, sample_rate=8_000, master_amplitude=0.9, start=0, stop=1_000
    )
    for name, values in whole_channels.items():
        assert np.array_equal(np.concatenate([piece[name] for piece in channel_pieces]), values)


def test_no_carriers_give_silence_and_no_channels() -> None:
    """An empty mix is silent at the requested length and has no channels."""
    left, right = _stereo([], 8_000, 0.85, 1.0, 64)
    assert left.shape == right.shape == (64,)
    assert not left.any() and not right.any()
    assert mixer_channels([], sample_rate=8_000, master_amplitude=0.85, start=0, stop=64) == {}


def test_a_pulse_without_edges_gates_its_tone_on_and_off() -> None:
    """With no edge samples the gate is exactly one during the on-phase and zero after it."""
    carrier = {
        "type": "isochronic",
        "carrier_hz": 500.0,
        "beat_hz": 8.0,
        "amplitude": 1.0,
        "duty_cycle": 0.5,
        "edge_samples": 0,
    }
    left, right = _stereo([carrier], 8_000, 1.0, 0.0, 1_000)
    tone = mixer_channels(
        mixer_carriers([{**carrier, "type": "binaural", "beat_hz": 0.0}]),
        sample_rate=8_000,
        master_amplitude=1.0,
        start=0,
        stop=1_000,
    )["ch_0_L"]
    assert np.array_equal(left, right)
    # The pulse increment truncates to 4 294 967, so sample 500 is still inside the half turn.
    assert np.array_equal(left[:501], tone[:501])
    assert not left[501:].any()


def test_isochronic_edges_scale_with_beat_rate_and_clamp_to_half_on_time() -> None:
    """Raised-cosine pulse edges span edge_samples frames at beat_hz and clamp on short pulses."""
    carrier = {
        "type": "isochronic",
        "carrier_hz": 1000.0,
        "beat_hz": 40.0,
        "amplitude": 1.0,
        "duty_cycle": 0.5,
        "edge_samples": 220,
    }
    left, right = _stereo([carrier], 44_100, 1.0, 0.0, 2_000)
    assert np.array_equal(left, right)
    assert float(np.max(np.abs(left[20:70]))) < 0.45
    assert float(np.max(np.abs(left[250:300]))) > 0.95

    short_pulse = {
        "type": "isochronic",
        "carrier_hz": 1000.0,
        "beat_hz": 40.0,
        "amplitude": 1.0,
        "duty_cycle": 0.01,
        "edge_samples": 500,
    }
    short_l, _ = _stereo([short_pulse], 48_000, 1.0, 0.0, 2_000)
    assert np.all(np.isfinite(short_l)) and float(np.max(np.abs(short_l))) <= 1.01


def test_isochronic_defaults_and_ignored_keys() -> None:
    """Isochronic carriers default to half duty and 220 edge samples; phase_offset is ignored."""
    parsed = mixer_carriers(
        [
            {"type": "isochronic", "carrier_hz": 1, "beat_hz": 2, "amplitude": 1, "gain": 9},
            {
                "type": "binaural",
                "carrier_hz": 3.0,
                "beat_hz": 4.0,
                "amplitude": True,
                "phase_offset": 1.0,
                "duty_cycle": "ignored",
            },
        ]
    )
    assert parsed == [
        MixerCarrier("isochronic", 1.0, 2.0, np.float32(1.0), 0.5, 220),
        MixerCarrier("binaural", 3.0, 4.0, np.float32(1.0)),
    ]
    assert channel_names(parsed) == ["ch_0", "ch_1_L", "ch_1_R"]


_REFUSALS: list[tuple[Mapping[str, object], type[Exception], str]] = [
    ({}, ValueError, "carrier missing 'type'"),
    ({"type": 5}, TypeError, "'type' must be a string"),
    ({"type": "binaural", "carrier_hz": 1.0}, ValueError, "carrier missing 'beat_hz'"),
    ({"type": "binaural", "carrier_hz": 1.0, "beat_hz": 1.0}, ValueError, "missing 'amplitude'"),
    (
        {"type": "binaural", "carrier_hz": "x", "beat_hz": 1.0, "amplitude": 1.0},
        TypeError,
        "'carrier_hz' must be a number",
    ),
    (
        {"type": "chaos", "carrier_hz": 1.0, "beat_hz": 1.0, "amplitude": 1.0},
        ValueError,
        "unknown carrier type 'chaos'",
    ),
    (
        {
            "type": "isochronic",
            "carrier_hz": 1.0,
            "beat_hz": 1.0,
            "amplitude": 1.0,
            "edge_samples": -1,
        },
        OverflowError,
        "unsigned 64-bit",
    ),
    (
        {
            "type": "isochronic",
            "carrier_hz": 1.0,
            "beat_hz": 1.0,
            "amplitude": 1.0,
            "edge_samples": 2**64,
        },
        OverflowError,
        "unsigned 64-bit",
    ),
    (
        {
            "type": "isochronic",
            "carrier_hz": 1.0,
            "beat_hz": 1.0,
            "amplitude": 1.0,
            "edge_samples": 2.0,
        },
        TypeError,
        "'edge_samples' must be an integer",
    ),
    (
        {
            "type": "isochronic",
            "carrier_hz": 1.0,
            "beat_hz": 1.0,
            "amplitude": 1.0,
            "duty_cycle": None,
        },
        TypeError,
        "'duty_cycle' must be a number",
    ),
]


@pytest.mark.parametrize(("carrier", "error", "message"), _REFUSALS)
def test_carriers_are_refused_with_the_engine_exception_class(
    carrier: Mapping[str, object], error: type[Exception], message: str
) -> None:
    """Every carrier the binding refuses is refused here with the same exception class."""
    with pytest.raises(error, match=message):
        mixer_carriers([carrier])
    try:
        import fluctara_engine
    except ImportError:
        return
    # The refused carriers are invalid on purpose, so the binding is called untyped.
    mixer_untyped: Callable[..., object] = fluctara_engine.RustMultiCarrierMixer
    with pytest.raises(error):
        mixer_untyped([dict(carrier)], 44_100, 0.85, 1.0)


@pytest.mark.parametrize(
    ("rate", "start", "stop", "frames"),
    [(0, 0, 1, 1), (8_000, 2, 1, 4), (8_000, -1, 1, 4), (8_000, 0, 5, 4)],
)
def test_invalid_rates_and_ranges_are_refused(
    rate: int, start: int, stop: int, frames: int
) -> None:
    """A render needs a positive rate and a range inside the render."""
    with pytest.raises(ValueError):
        mixer_stereo(
            [],
            sample_rate=rate,
            master_amplitude=0.5,
            ramp_seconds=0.0,
            frames=frames,
            start=start,
            stop=stop,
        )
