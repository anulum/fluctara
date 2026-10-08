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
