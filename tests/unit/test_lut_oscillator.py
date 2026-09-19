# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Wavetable oscillator tests
"""The wavetable oscillators equal the compiled engine's generators in any range.

Reference samples were produced by ``fluctara_engine`` built from ``fluctara-rs`` at
``fb5a53da`` (binaural) and ``35d401db`` (isochronic); they pin the Python implementation
where the extension is not installed.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from fluctara.audio.lut_oscillator import (
    SIN_LUT,
    SIN_LUT_SIZE,
    fast_sin,
    initial_phase,
    lut_binaural,
    lut_isochronic,
    phase_increment,
    saturating_u32,
)

_LEFT_HEAD = [-0.5890296697616577, -0.5667121410369873, -0.5425829291343689]
_RIGHT_AT_65536 = [-0.6527169346809387, -0.6372091770172119, -0.619621753692627]
_PULSE_RISE = [9.9946279078722e-05, 0.0002359647478442639, 0.00045850276364944875]
_PULSE_AT_65536 = [-0.5363048315048218, -0.52024245262146, -0.5025168061256409]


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
    assert phase_increment(math.inf, 44_100) == 0xFFFF_FFFF


def test_saturating_cast_truncates_and_clamps() -> None:
    """Fractions truncate, NaN and negatives become zero and large values stop at 2^32 − 1."""
    assert saturating_u32(7.9) == 7
    assert saturating_u32(-0.5) == 0
    assert saturating_u32(math.nan) == 0
    assert saturating_u32(2.0**40) == 0xFFFF_FFFF
    assert saturating_u32(-math.inf) == 0


def test_fast_sin_reads_the_table_and_wraps_angles() -> None:
    """Table points are exact, any turn wraps into one, and non-finite angles give NaN."""
    angles = np.array([0.0, math.pi / 2, -math.pi / 2, 5 * math.tau + 0.25, math.tau - 1e-17])
    values = fast_sin(angles)
    assert values.dtype == np.float32
    assert values[:3].tolist() == [0.0, 1.0, -1.0]
    assert values[3] == pytest.approx(math.sin(0.25), abs=1e-6)
    assert values[4] == pytest.approx(0.0, abs=1e-6)
    assert np.isnan(fast_sin(np.array([math.nan, math.inf]))).all()
    sweep = np.linspace(-20.0, 20.0, 100_001)
    assert np.max(np.abs(fast_sin(sweep) - np.sin(sweep))) < 1e-6


def _pulse(start: int, stop: int) -> np.ndarray:
    """Return the reference pulse: 432 Hz at 7.5 Hz, 0.6 level, 40 % duty, 150-sample edges."""
    return lut_isochronic(
        carrier_hz=432.0,
        pulse_hz=7.5,
        amplitude=0.6,
        duty_cycle=0.4,
        edge_samples=150,
        sample_rate=48_000,
        start=start,
        stop=stop,
    )


def test_isochronic_samples_equal_the_compiled_generator_reference() -> None:
    """A rising edge and a range past one block match the engine's recorded output."""
    assert _pulse(3, 6).tolist() == _PULSE_RISE
    assert _pulse(65_536, 65_539).tolist() == _PULSE_AT_65536
    whole = _pulse(0, 20_000)
    pieces = [_pulse(start, min(start + 999, 20_000)) for start in range(0, 20_000, 999)]
    assert np.array_equal(np.concatenate(pieces), whole)


def test_isochronic_output_equals_the_installed_engine() -> None:
    """Edges wider than half the on-time, zero and NaN pulse rates, full duty and silence."""
    engine = pytest.importorskip("fluctara_engine")
    for rate, carrier, pulse, level, duty, edges in (
        (44_100, 340.0, 40.0, 0.6, 0.5, 220),
        (96_000, 9_000.0, 13.0, 1.0, 0.05, 4_410),
        (8_000, 200.0, 0.0, 0.4, 0.5, 100),
        (8_000, 200.0, math.nan, 0.4, 0.5, 100),
        (22_050, 500.0, 10.0, 0.7, 1.0, 0),
        (22_050, 500.0, 10.0, 0.7, 0.0, 30),
        (22_050, 500.0, 3.0, 0.7, math.nan, 30),
    ):
        expected = engine.RustIsochronicGenerator(rate).generate(
            carrier, pulse, level, duty, edges, 25_000
        )
        mine = lut_isochronic(
            carrier_hz=carrier,
            pulse_hz=pulse,
            amplitude=level,
            duty_cycle=duty,
            edge_samples=edges,
            sample_rate=rate,
            start=0,
            stop=25_000,
        )
        assert np.array_equal(np.asarray(expected, dtype=np.float32), mine, equal_nan=True)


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
    with pytest.raises(ValueError):
        lut_isochronic(
            carrier_hz=100.0,
            pulse_hz=1.0,
            amplitude=0.5,
            duty_cycle=0.5,
            edge_samples=0,
            sample_rate=rate,
            start=start,
            stop=stop,
        )
