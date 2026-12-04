# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Public Studio stream parity qualification
"""Compare real compiled streams with the declared Python reference, without success skips."""

import math
from typing import cast

import numpy as np
import pytest
from pydantic import ValidationError

from fluctara.studio.export_streams import (
    NoiseColour,
    NoiseConfiguration,
    NoiseStream,
    StreamBackend,
    TonalConfiguration,
    TonalStream,
)


def tonal_config(rate: int, pulse: float, isochronic: bool, edge: int = 220) -> TonalConfiguration:
    """Declare exact current-player Hz, pulse envelope and nonzero inherited phases."""
    return TonalConfiguration(
        sample_rate=rate,
        left_hz=220,
        right_hz=220 if isochronic else 220 + pulse,
        pulse_hz=pulse,
        amplitude=0.25,
        isochronic=isochronic,
        duty_cycle=0.5,
        edge_samples=edge,
        initial_phase=(0.5, 1.0, 2.0),
    )


@pytest.mark.parametrize("rate", [44100, 48000])
@pytest.mark.parametrize("pulse", [0.1, 1.6, 100.0])
@pytest.mark.parametrize("isochronic", [False, True])
@pytest.mark.parametrize("edge", [0, 220, 48000])
def test_native_tonal_pcm_phase_and_partitioning_match_reference(
    rate: int,
    pulse: float,
    isochronic: bool,
    edge: int,
) -> None:
    """Actual PyO3 calls preserve every sample and phase, independent of block partitioning."""
    config = tonal_config(rate, pulse, isochronic, edge)
    native, reference = TonalStream(config), TonalStream(config, backend="python")
    actual, expected = native.generate(4096), reference.generate(4096)
    np.testing.assert_array_equal(actual, expected)
    assert native.phase() == reference.phase()
    assert np.max(np.abs(actual)) <= config.amplitude
    for stream in (native, reference):
        stream.reset()
        first = stream.generate(127)
        before_empty = stream.phase()
        assert stream.generate(0).shape == (2, 0)
        assert stream.phase() == before_empty
        second = stream.generate(3969)
        np.testing.assert_array_equal(np.concatenate((first, second), axis=1), expected)
        phase = stream.phase()
        for frames in (-1, 65537, True, cast(int, 1.5)):
            with pytest.raises(ValueError):
                stream.generate(frames)
        assert stream.phase() == phase


@pytest.mark.parametrize("color", ["white", "pink", "brown", "blue", "violet"])
@pytest.mark.parametrize("seed", [0, 42, 0xFFFFFFFF])
def test_native_noise_exactly_matches_reference_and_replays(
    color: NoiseColour,
    seed: int,
) -> None:
    """Every original worklet colour uses the same seed, filter state and float32 samples."""
    config = NoiseConfiguration(color=color, seed=seed, amplitude=0.25)
    native, reference = NoiseStream(config), NoiseStream(config, backend="python")
    expected = reference.generate(4096)
    np.testing.assert_array_equal(native.generate(4096), expected)
    for stream in (native, reference):
        stream.reset()
        first = stream.generate(127)
        assert stream.generate(0).size == 0
        np.testing.assert_array_equal(np.concatenate((first, stream.generate(3969))), expected)
        stream.reset()
        for frames in (-1, 65537, True):
            with pytest.raises(ValueError):
                stream.generate(frames)
        np.testing.assert_array_equal(stream.generate(4096), expected)


@pytest.mark.parametrize(
    "changes",
    [
        {"sample_rate": 7999},
        {"sample_rate": 192001},
        {"sample_rate": 44100.0},
        {"left_hz": 24001.0},
        {"right_hz": float("nan")},
        {"pulse_hz": -0.1},
        {"amplitude": float("nan")},
        {"amplitude": -0.1},
        {"amplitude": 1.1},
        {"duty_cycle": 0.0},
        {"duty_cycle": 1.0},
        {"isochronic": 1},
        {"initial_phase": (math.tau, 0.0, 0.0)},
        {"initial_phase": (0.0, float("nan"), 0.0)},
        {"edge_samples": True},
    ],
)
def test_invalid_tonal_declarations_refuse_before_stream_creation(
    changes: dict[str, object],
) -> None:
    """Ambiguous or unsupported rates/phases/gain/envelopes cannot reach native dispatch."""
    original = tonal_config(48000, 1.6, True).model_dump()
    with pytest.raises(ValidationError):
        TonalConfiguration.model_validate({**original, **changes})


@pytest.mark.parametrize(
    "changes",
    [
        {"seed": -1},
        {"seed": 0x100000000},
        {"seed": True},
        {"color": "rain"},
        {"amplitude": float("inf")},
        {"sample_rate": 7999},
        {"sample_rate": 192001},
        {"sample_rate": 48000.0},
        {"sample_rate": True},
    ],
)
def test_noise_schema_refuses_unknown_random_sequence_or_colour(changes: dict[str, object]) -> None:
    """Strict seed and colour declarations cannot silently select a different source."""
    with pytest.raises(ValidationError):
        NoiseConfiguration.model_validate({"color": "pink", "amplitude": 0.25, **changes})


def test_unknown_backend_is_not_a_silent_reference_fallback() -> None:
    """A misspelled backend cannot receive a success claim from Python execution."""
    unknown = cast(StreamBackend, "unknown")
    with pytest.raises(ValueError, match="backend"):
        TonalStream(tonal_config(44100, 1.6, True), backend=unknown)
    with pytest.raises(ValueError, match="backend"):
        NoiseStream(NoiseConfiguration(color="pink", amplitude=0.25), backend=unknown)


def test_native_and_reference_tonal_streams_match_across_smoothed_parameter_ramps() -> None:
    """Mid-stream frequency and amplitude steps ramp identically across Rust and Python."""
    config = TonalConfiguration(
        sample_rate=48000,
        left_hz=200.0,
        right_hz=210.0,
        pulse_hz=10.0,
        amplitude=0.1,
        isochronic=False,
        duty_cycle=0.5,
        edge_samples=220,
        initial_phase=(math.pi / 2, math.pi / 2, 0.0),
    )
    native, reference = TonalStream(config), TonalStream(config, backend="python")
    assert native.ramp_frames() == reference.ramp_frames() == 576

    pre_n, pre_r = native.generate(1), reference.generate(1)
    np.testing.assert_array_equal(pre_n, pre_r)

    for stream in (native, reference):
        # Hostile retune refuses without disturbing state.
        with pytest.raises(ValueError):
            stream.set_frequencies_and_amplitude(0.0, 210.0, 10.0, 0.5)
        with pytest.raises(ValueError):
            stream.set_frequencies_and_amplitude(200.0, 210.0, 10.0, 1.5)
        with pytest.raises(ValueError):
            stream.set_frequencies_and_amplitude(cast(float, True), 210.0, 10.0, 0.5)
        stream.set_frequencies_and_amplitude(260.0, 272.0, 12.0, 0.9)

    chunk_a_n, chunk_a_r = native.generate(128), reference.generate(128)
    np.testing.assert_allclose(chunk_a_n, chunk_a_r, atol=1e-6, rtol=0.0)
    # Re-applying identical targets mid-ramp does not reset progression.
    native.set_frequencies_and_amplitude(260.0, 272.0, 12.0, 0.9)
    reference.set_frequencies_and_amplitude(260.0, 272.0, 12.0, 0.9)
    chunk_b_n, chunk_b_r = native.generate(600), reference.generate(600)
    np.testing.assert_allclose(chunk_b_n, chunk_b_r, atol=1e-6, rtol=0.0)

    joined = np.concatenate((pre_n, chunk_a_n, chunk_b_n), axis=1)
    ramp_bound = (math.tau * 260.0 / 48000.0) * 0.9 + (0.8 / 576.0) + 1e-4
    max_jump = float(np.max(np.abs(np.diff(joined[0]))))
    assert max_jump <= ramp_bound
    assert float(np.max(np.abs(joined[0, 577:]))) == pytest.approx(0.9, abs=0.01)


def test_native_and_reference_noise_streams_match_across_smoothed_amplitude_ramp() -> None:
    """Mid-stream noise amplitude changes ramp identically without resetting filter state."""
    config = NoiseConfiguration(color="pink", seed=42, amplitude=0.1)
    native, reference = NoiseStream(config), NoiseStream(config, backend="python")
    assert native.ramp_frames() == reference.ramp_frames() == 576

    pre_n, pre_r = native.generate(64), reference.generate(64)
    np.testing.assert_array_equal(pre_n, pre_r)
    for stream in (native, reference):
        with pytest.raises(ValueError):
            stream.set_amplitude(float("nan"))
        with pytest.raises(ValueError):
            stream.set_amplitude(1.2)
        with pytest.raises(ValueError):
            stream.set_amplitude(cast(float, True))
        stream.set_amplitude(0.8)

    ramped_n, ramped_r = native.generate(700), reference.generate(700)
    np.testing.assert_allclose(ramped_n, ramped_r, atol=1e-6, rtol=0.0)


@pytest.mark.parametrize("sample_rate", [8000, 44100, 48000, 192000])
@pytest.mark.parametrize("color", ["pink", "brown"])
def test_native_and_reference_noise_match_with_rate_scaled_filters(
    sample_rate: int,
    color: NoiseColour,
) -> None:
    """Rate-scaled Kellet pink poles and 16 Hz leaky brown HPF match across Rust and Python."""
    config = NoiseConfiguration(color=color, seed=42, amplitude=0.5, sample_rate=sample_rate)
    native, reference = NoiseStream(config), NoiseStream(config, backend="python")
    actual = native.generate(4096)
    expected = reference.generate(4096)
    np.testing.assert_array_equal(actual, expected)
    if color == "pink" and sample_rate != 44100:
        default_44 = NoiseStream(NoiseConfiguration(color="pink", seed=42, amplitude=0.5)).generate(
            4096
        )
        assert not np.array_equal(actual, default_44)
    if color == "brown":
        # Measure over 2 physical seconds so DC mean converges at every rate up to 192 kHz.
        total = sample_rate * 2
        chunks = [actual]
        rem = total - len(actual)
        while rem > 0:
            step = min(rem, 65536)
            chunks.append(native.generate(step))
            rem -= step
        two_sec = np.concatenate(chunks)
        assert float(np.max(np.abs(two_sec))) < 0.5
        assert abs(float(np.mean(two_sec))) < 0.04


def test_timeline_wav_export_correlated_crossfade_holds_unity_peak() -> None:
    """Correlated raised-cosine scenes in Studio WAV export crossfade without a +3 dB bump."""
    from fluctara.contracts.studio_timeline import StudioTimelineContent
    from fluctara.studio.export_timeline import timeline_wav_stream

    content = StudioTimelineContent.model_validate(
        {
            "schema_version": "fluctara.studio-project.v2",
            "title": "Correlated crossfade parity",
            "sample_rate_hz": 48000,
            "master_volume": 1.0,
            "loop": False,
            "scenes": [
                {
                    "id": "a",
                    "label": "A",
                    "duration_frames": 4800,
                    "transition_frames": 2400,
                    "transition_curve": "raised-cosine",
                    "body": {
                        "type": "binaural",
                        "carrier_hz": 200.0,
                        "beat_hz": 12.0,
                        "amplitude": 0.6,
                    },
                    "muted": False,
                    "solo": False,
                    "volume": [{"frame": 0, "value": 1.0, "rule": "step"}],
                },
                {
                    "id": "b",
                    "label": "B",
                    "duration_frames": 4800,
                    "transition_frames": 2400,
                    "transition_curve": "raised-cosine",
                    "body": {
                        "type": "binaural",
                        "carrier_hz": 200.0,
                        "beat_hz": 10.0,
                        "amplitude": 0.6,
                    },
                    "muted": False,
                    "solo": False,
                    "volume": [{"frame": 0, "value": 1.0, "rule": "step"}],
                },
            ],
            "markers": [],
        }
    )
    for backend in ("native", "python"):
        stream = timeline_wav_stream(
            content, cycles=1, bit_depth=32, checkpoint=lambda: None, backend=backend
        )
        rendered = np.concatenate(list(stream.blocks()), axis=1)
        # Correlated left channel (both 200 Hz, phase-continuous) stays at unity <= 0.6;
        # an equal-power sin/cos crossfade would spike to 0.6 * sqrt(2) ~= 0.8485.
        assert float(np.max(np.abs(rendered[0]))) <= 0.6 + 1e-5
        assert float(np.max(np.abs(rendered[0]))) >= 0.59
