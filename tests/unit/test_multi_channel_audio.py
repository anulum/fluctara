# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multichannel transducer renderer tests
"""Signal and archive tests for :mod:`fluctara.generation.multi_channel_audio`."""

from __future__ import annotations

import dataclasses
import io
import json
import math
import wave
import zipfile
from typing import Any

import numpy as np
import numpy.typing as npt
import pytest

from fluctara.generation.multi_channel_audio import (
    ELEMENT_HARMONIC_RATIOS,
    FM_DEVIATION,
    PHI,
    SCPN_LAYER_FREQUENCIES,
    ULTRASONIC_SAMPLE_RATE,
    BodyChannel,
    MultichannelSettings,
    UltrasonicChannel,
    Waveform,
    archive_length,
    body_modulation_hz,
    body_waveform,
    manifest,
    oversized_stems,
    render_multichannel,
    stems,
    ultrasonic_waveform,
)

Samples = npt.NDArray[np.float64]


def _settings(**changes: Any) -> MultichannelSettings:
    """Return two seconds at 8 kHz, 16-bit: ears, two body channels and one array element."""
    base = MultichannelSettings(
        ear_enabled=True,
        ear_carrier_hz=400.0,
        ear_beat_hz=10.0,
        body=(
            BodyChannel("bc_head_crown_0", 300.0, 5.0, 0.8, Waveform.SINE),
            BodyChannel("bc_core_torso_2", 250.0, 4.0, 0.5, Waveform.ISOCHRONIC),
        ),
        ultrasonic=(UltrasonicChannel("us_pelvis_root_0", 30_000.0, 40.0, 0.5),),
        duration_minutes=2.0 / 60.0,
        sample_rate=8000,
        bit_depth=16,
        master_amplitude=0.8,
        ramp_in_seconds=0.0,
        ramp_out_seconds=0.0,
    )
    return dataclasses.replace(base, **changes)


def _members(settings: MultichannelSettings) -> dict[str, bytes]:
    """Render ``settings`` and return every archive member after the CRC checks."""
    archive = render_multichannel(settings)
    data = b"".join(archive.iter_bytes())
    assert len(data) == archive.content_length == archive_length(settings)
    with zipfile.ZipFile(io.BytesIO(data)) as zipped:
        assert zipped.testzip() is None
        return {name: zipped.read(name) for name in zipped.namelist()}


def _decode(wav_bytes: bytes) -> tuple[int, int, Samples]:
    """Return a 16-bit WAV's channel count, rate and ``(frames, channels)`` samples."""
    with wave.open(io.BytesIO(wav_bytes)) as reader:
        channels, rate = reader.getnchannels(), reader.getframerate()
        frames = reader.readframes(reader.getnframes())
    return channels, rate, np.frombuffer(frames, dtype="<i2").reshape(-1, channels) / 32767.0


def test_layer_replaces_and_element_multiplies_the_modulation() -> None:
    """A layer's frequency replaces the channel's; an element's ratio applies when enabled."""
    assert body_modulation_hz(7.83, None, None, True) == 7.83
    assert body_modulation_hz(7.83, "L2", None, True) == SCPN_LAYER_FREQUENCIES["L2"] == 10.0
    assert body_modulation_hz(7.83, None, "Earth", True) == pytest.approx(7.83 * 1.5)
    assert body_modulation_hz(7.83, "L1", "Wood", True) == pytest.approx(40.0 * PHI)
    assert body_modulation_hz(7.83, None, "Metal", False) == 7.83
    assert ELEMENT_HARMONIC_RATIOS["Metal"] == pytest.approx(PHI**2)


def test_shaped_waveforms_follow_their_formulas_under_the_modulation_envelope() -> None:
    """Triangle, square and sawtooth shapes are multiplied by ½ (1 + sin 2π m t)."""
    t = np.array([0.0, 0.1, 0.25, 0.3, 0.75])
    envelope = 0.5 * (1.0 + np.sin(2.0 * np.pi * 1.0 * t))
    cycles = 1.0 * t
    expected = {
        Waveform.TRIANGLE: 2.0 * np.abs(2.0 * cycles - 1.0) - 1.0,
        Waveform.SQUARE: np.sign(np.sin(2.0 * np.pi * cycles)),
        Waveform.SAWTOOTH: 2.0 * cycles - 1.0,
        Waveform.SINE: np.sin(2.0 * np.pi * cycles),
        Waveform.AM: np.sin(2.0 * np.pi * cycles),
    }
    for waveform, shape in expected.items():
        assert body_waveform(waveform, 1.0, 1.0, t) == pytest.approx(shape * envelope), waveform


def test_isochronic_body_waveform_pulses_for_half_of_each_modulation_period() -> None:
    """The carrier sounds in the first half of each period and is silent in the second."""
    t = np.arange(8000) / 8000
    signal = body_waveform(Waveform.ISOCHRONIC, 400.0, 2.0, t)
    assert np.abs(signal[1000:1400]).max() > 0.9
    assert np.abs(signal[3000:3900]).max() == 0.0


def test_fm_body_waveform_swings_five_percent_around_the_carrier() -> None:
    """The instantaneous frequency is f + 0.05 f sin(2π m t) and the level stays constant."""
    rate = 200_000
    t = np.arange(rate) / rate
    signal = body_waveform(Waveform.FM, 1000.0, 2.0, t)
    assert np.abs(signal).max() == pytest.approx(1.0, abs=1e-6)
    phase = 2.0 * np.pi * 1000.0 * t + FM_DEVIATION * 1000.0 / 2.0 * (
        1.0 - np.cos(2.0 * np.pi * 2.0 * t)
    )
    frequency = np.gradient(phase, t) / (2.0 * np.pi)
    assert frequency.max() == pytest.approx(1050.0, rel=1e-4)
    assert frequency.min() == pytest.approx(950.0, rel=1e-4)
    assert signal == pytest.approx(np.sin(phase))


def test_ultrasonic_waveform_is_amplitude_modulated() -> None:
    """The array tone is a sine under the modulation envelope."""
    t = np.array([0.0, 1.0 / 160.0, 3.0 / 160.0])
    expected = np.sin(2 * np.pi * 30_000 * t) * 0.5 * (1 + np.sin(2 * np.pi * 40 * t))
    assert ultrasonic_waveform(30_000.0, 40.0, t) == pytest.approx(expected)


def test_stems_list_ears_body_and_array_with_their_rates_and_widths() -> None:
    """Ears come first as stereo; body and array channels are mono at their own rates."""
    planned = stems(_settings())
    assert [
        (stem.name, stem.frames, stem.sample_rate, stem.output_channels) for stem in planned
    ] == [
        ("ears_stereo.wav", 16_000, 8000, 2),
        ("bc_head_crown_0.wav", 16_000, 8000, 1),
        ("bc_core_torso_2.wav", 16_000, 8000, 1),
        ("us_pelvis_root_0.wav", 2 * ULTRASONIC_SAMPLE_RATE, ULTRASONIC_SAMPLE_RATE, 1),
    ]
    assert [stem.name for stem in stems(_settings(ear_enabled=False, body=(), ultrasonic=()))] == []


def test_oversized_stems_are_named_by_the_4_gib_limit() -> None:
    """A 32-bit array element at 192 kHz fits 93 minutes but not 94; stereo ears reach it first."""
    fits = _settings(duration_minutes=93.0, bit_depth=32, ear_enabled=False, body=())
    assert oversized_stems(fits) == []
    too_long = dataclasses.replace(fits, duration_minutes=94.0)
    assert oversized_stems(too_long) == ["us_pelvis_root_0.wav"]
    ears = _settings(duration_minutes=203.0, sample_rate=44_100, bit_depth=32, ultrasonic=())
    assert oversized_stems(ears) == ["ears_stereo.wav"]


def test_archive_holds_every_channel_and_its_manifest() -> None:
    """The archive's WAVs decode to the declared channels, rates, levels and signals."""
    settings = _settings()
    members = _members(settings)
    assert list(members) == [
        "ears_stereo.wav",
        "bc_head_crown_0.wav",
        "bc_core_torso_2.wav",
        "us_pelvis_root_0.wav",
        "manifest.json",
    ]
    channels, rate, ears = _decode(members["ears_stereo.wav"])
    t = np.arange(16_000) / 8000
    assert (channels, rate) == (2, 8000)
    assert ears[:, 0] == pytest.approx(0.8 * np.sin(2 * np.pi * 400 * t), abs=1e-4)
    assert ears[:, 1] == pytest.approx(0.8 * np.sin(2 * np.pi * 410 * t), abs=1e-4)
    channels, rate, head = _decode(members["bc_head_crown_0.wav"])
    assert (channels, rate) == (1, 8000)
    expected_head = 0.8 * 0.8 * body_waveform(Waveform.SINE, 300.0, 5.0, t)
    assert head[:, 0] == pytest.approx(expected_head, abs=1e-4)
    channels, rate, array = _decode(members["us_pelvis_root_0.wav"])
    assert (channels, rate, array.shape[0]) == (1, ULTRASONIC_SAMPLE_RATE, 384_000)
    assert np.abs(array).max() == pytest.approx(0.5 * 0.8, abs=1e-3)
    document = json.loads(members["manifest.json"])
    assert document == json.loads(manifest(settings))
    assert document["files"] == list(members)[:-1]
    assert document["body_channels"][1] == {
        "file": "bc_core_torso_2.wav",
        "carrier_hz": 250.0,
        "modulation_hz": 4.0,
        "amplitude": 0.5,
        "waveform": "isochronic",
        "sample_rate": 8000,
    }
    assert document["ultrasonic_channels"][0]["sample_rate"] == ULTRASONIC_SAMPLE_RATE


def test_every_channel_fades_at_its_own_rate() -> None:
    """Fades shorten to a channel and bring each file to silence at both ends."""
    members = _members(_settings(ramp_in_seconds=0.5, ramp_out_seconds=10.0))
    for name in ("ears_stereo.wav", "bc_head_crown_0.wav", "us_pelvis_root_0.wav"):
        _, rate, samples = _decode(members[name])
        assert np.all(samples[0] == 0.0) and np.all(samples[-1] == 0.0), name
        quarter = samples.shape[0] // 4
        assert np.abs(samples[:quarter]).max() > np.abs(samples[-rate // 100 :]).max(), name


def test_twenty_four_bit_archive_uses_three_byte_samples() -> None:
    """Every WAV takes the request's bit depth."""
    members = _members(_settings(bit_depth=24, ultrasonic=()))
    with wave.open(io.BytesIO(members["bc_head_crown_0.wav"])) as reader:
        assert reader.getsampwidth() == 3


def test_a_render_without_channels_is_refused() -> None:
    """At least one channel must be enabled."""
    with pytest.raises(ValueError, match="at least one enabled channel"):
        render_multichannel(_settings(ear_enabled=False, body=(), ultrasonic=()))
    assert math.isfinite(archive_length(_settings(ear_enabled=False, body=(), ultrasonic=())))
