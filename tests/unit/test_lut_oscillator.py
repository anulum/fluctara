# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wavetable binaural oscillator tests
"""The wavetable oscillator equals the compiled engine's binaural generator in any range.

Reference samples were produced by ``fluctara_engine`` built from ``fluctara-rs`` at
``fb5a53da``; they pin the Python implementation where the extension is not installed.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from fluctara.audio.lut_oscillator import (
    SIN_LUT,
    SIN_LUT_SIZE,
    initial_phase,
    lut_binaural,
    phase_increment,
)

_LEFT_HEAD = [-0.5890296697616577, -0.5667121410369873, -0.5425829291343689]
_RIGHT_AT_65536 = [-0.6527169346809387, -0.6372091770172119, -0.619621753692627]


def _pair(start: int, stop: int) -> tuple[np.ndarray, np.ndarray]:
    """Return the reference tone pair: 432 Hz with a 4.5 Hz beat at 48 kHz, offset −1 rad."""
    return lut_binaural(
        carrier_hz=432.0,
        beat_hz=4.5,
        amplitude=0.7,
        phase_offset=-1.0,
        sample_rate=48_000,
        start=start,
        stop=stop,
    )


def test_samples_equal_the_compiled_generator_reference() -> None:
    """The head of the left ear and a range past one block of the right ear match exactly."""
    left, _ = _pair(0, 3)
    _, right = _pair(65_536, 65_539)
    assert left.dtype == np.float32
    assert left.tolist() == _LEFT_HEAD
    assert right.tolist() == _RIGHT_AT_65536


def test_ranges_concatenate_to_one_render() -> None:
    """Rendering in pieces equals rendering at once."""
    whole_left, whole_right = _pair(0, 20_000)
    pieces = [_pair(start, min(start + 777, 20_000)) for start in range(0, 20_000, 777)]
    assert np.array_equal(np.concatenate([left for left, _ in pieces]), whole_left)
    assert np.array_equal(np.concatenate([right for _, right in pieces]), whole_right)


def test_output_equals_the_installed_engine() -> None:
    """Across rates, frequencies and offsets the oscillator equals the compiled generator."""
    engine = pytest.importorskip("fluctara_engine")
    for rate, carrier, beat, level, offset in (
        (44_100, 200.0, 10.0, 0.3, 0.0),
        (192_000, 6.0, 0.5, 1.0, 7.0),
        (8_000, 3_999.0, 0.9, 0.5, -3.0),
    ):
        left, right = engine.RustBinauralGenerator(rate).generate(
            carrier, beat, level, offset, 30_000
        )
        mine = lut_binaural(
            carrier_hz=carrier,
            beat_hz=beat,
            amplitude=level,
            phase_offset=offset,
            sample_rate=rate,
            start=0,
            stop=30_000,
        )
        assert np.array_equal(np.asarray(left, dtype=np.float32), mine[0])
        assert np.array_equal(np.asarray(right, dtype=np.float32), mine[1])


def test_table_holds_sines_and_slopes_with_a_wrapped_last_entry() -> None:
    """Even entries are sines of the table angle; the guard entry's slope reads entry one."""
    assert SIN_LUT.shape == (2 * (SIN_LUT_SIZE + 1),)
    assert SIN_LUT[2 * 2048] == pytest.approx(1.0)
    guard = 2 * SIN_LUT_SIZE
    assert SIN_LUT[guard + 1] == np.float32((SIN_LUT[2] - SIN_LUT[guard]) * np.float32(1 / 524288))


def test_phase_increment_truncates_and_saturates_like_the_engine_cast() -> None:
    """Increments truncate toward zero, clamp at 2^32 − 1 and floor non-positive values at 0."""
    assert phase_increment(1.0, 4) == 1 << 30
    assert phase_increment(5.0, 4) == 0xFFFF_FFFF
    assert phase_increment(-1.0, 44_100) == 0
    assert phase_increment(math.nan, 44_100) == 0


def test_initial_phase_wraps_offsets_into_one_turn() -> None:
    """Negative and multi-turn offsets map into [0, 2^32)."""
    assert initial_phase(0.0) == 0
    assert initial_phase(math.pi) == 1 << 31
    assert initial_phase(-math.pi / 2) == 3 << 30
    assert initial_phase(2 * math.tau + math.pi) == pytest.approx(1 << 31, abs=2)


@pytest.mark.parametrize(("rate", "start", "stop"), [(0, 0, 1), (8_000, 5, 4), (8_000, -1, 2)])
def test_invalid_rates_and_ranges_are_refused(rate: int, start: int, stop: int) -> None:
    """A render needs a positive sample rate and an ordered, non-negative range."""
    with pytest.raises(ValueError):
        lut_binaural(
            carrier_hz=100.0,
            beat_hz=1.0,
            amplitude=0.5,
            phase_offset=0.0,
            sample_rate=rate,
            start=start,
            stop=stop,
        )
