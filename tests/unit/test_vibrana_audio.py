# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — VIBRANA renderer and carrier-mix rule tests
"""Signal tests for the VIBRANA block renderer and the multi-carrier mix rules.

Where the compiled engine is installed, renders are compared with the visualizer's own
engine output, which is what the route produced before it rendered in blocks.
"""

from __future__ import annotations

import math

import numpy as np
import numpy.typing as npt
import pytest

from fluctara.audio.carrier_mix import (
    GOLDEN_ANGLE,
    carrier_gain,
    golden_phase,
    iso226_compensation_db,
    mixer_ramp_gain,
    ramp_samples,
    relative_loudness_gains,
)
from fluctara.audio.lut_oscillator import lut_binaural
from fluctara.audio.synthesizer import stereo_to_wav_bytes
from fluctara.sacredgeometry.vibrana_audio import binaural_frequencies, render_vibrana
from fluctara.sacredgeometry.visualizer import (
    _HAS_RUST,
    SacredGeometryMode,
    SacredGeometryVisualizer,
)


def _codes(data: bytes) -> npt.NDArray[np.int64]:
    """Decode 16-bit stereo WAV bytes to integer sample codes."""
    return np.frombuffer(data[44:], dtype="<i2").astype(np.int64)


def _render(mode: SacredGeometryMode, **options: float) -> bytes:
    """Render five seconds of ``mode`` at 44.1 kHz, 16-bit."""
    stream = render_vibrana(
        mode=mode,
        field_strength=float(options.get("field_strength", 0.5)),
        duration_seconds=float(options.get("duration", 5.0)),
        sample_rate=44_100,
        bit_depth=16,
    )
    return b"".join(stream.iter_bytes())


def _visualizer_render(mode: SacredGeometryMode) -> bytes:
    """Render five seconds of ``mode`` with the visualizer's whole-buffer engine."""
    visualizer = SacredGeometryVisualizer()
    visualizer.configure(mode=mode.value)
    left, right = visualizer.generate_audio(5.0, 44_100)
    return stereo_to_wav_bytes(left, right, 44_100, 16)


def test_binaural_modes_are_beats_on_their_octave_carrier() -> None:
    """Modes below 20 Hz are beats at the base on its octave in 100-1000 Hz; others mix tones."""
    assert binaural_frequencies(SacredGeometryMode.MEDITATION) == (128.0, 4.0)
    assert binaural_frequencies(SacredGeometryMode.FOCUS) == (112.0, 14.0)
    assert binaural_frequencies(SacredGeometryMode.CREATIVITY) == (160.0, 10.0)
    theurgic = binaural_frequencies(SacredGeometryMode.THEURGIC)
    assert theurgic is not None
    assert theurgic[0] == pytest.approx(125.28) and theurgic[1] == 7.83
    assert binaural_frequencies(SacredGeometryMode.HEALING) is None


def test_binaural_modes_render_the_engine_generator_beat_in_both_ears() -> None:
    """A binaural mode is the wavetable beat at 0.8 in its own ear, sample for sample."""
    left, right = lut_binaural(
        carrier_hz=128.0,
        beat_hz=4.0,
        amplitude=0.8,
        phase_offset=0.0,
        sample_rate=44_100,
        start=0,
        stop=44_100,
    )
    expected = stereo_to_wav_bytes(left, right, 44_100, 16)
    assert _render(SacredGeometryMode.MEDITATION, duration=1.0) == expected


def test_render_refuses_a_field_strength_outside_the_unit_interval() -> None:
    """Field strength scales the mix and cannot exceed full scale."""
    with pytest.raises(ValueError, match="field_strength"):
        render_vibrana(
            mode=SacredGeometryMode.HEALING,
            field_strength=1.5,
            duration_seconds=1.0,
            sample_rate=8000,
            bit_depth=16,
        )


@pytest.mark.skipif(not _HAS_RUST, reason="parity is measured against the compiled engine")
def test_every_mode_matches_the_compiled_engine() -> None:
    """Block renders equal the compiled engine's whole-buffer output byte for byte, focus too."""
    for mode in SacredGeometryMode:
        assert _render(mode) == _visualizer_render(mode), mode


def test_mix_level_follows_field_strength() -> None:
    """Halving the field strength halves every sample of a tone mix."""
    full = _codes(_render(SacredGeometryMode.HEALING, field_strength=1.0, duration=1.0))
    half = _codes(_render(SacredGeometryMode.HEALING, field_strength=0.5, duration=1.0))
    assert np.max(np.abs(full - 2 * half)) <= 2


def test_iso226_compensation_boosts_low_carriers_against_1_khz() -> None:
    """1 kHz is the 0 dB reference, 100 Hz needs 16.4 dB more and 4 kHz 13 dB less."""
    assert iso226_compensation_db(1000.0) == 0.0
    assert iso226_compensation_db(100.0) == pytest.approx(16.4)
    assert iso226_compensation_db(4000.0) == pytest.approx(-13.0)
    assert iso226_compensation_db(150.0) == pytest.approx(51.45 - 40.0)
    assert iso226_compensation_db(5.0) == iso226_compensation_db(20.0)
    assert iso226_compensation_db(20_000.0) == iso226_compensation_db(12_500.0)


def test_carrier_gain_is_clamped_to_its_range() -> None:
    """20 Hz stops at 3, 4 kHz at 0.224 and unclamped gains follow the table."""
    assert carrier_gain(20.0) == 3.0
    assert carrier_gain(4000.0) == pytest.approx(10 ** (-13.0 / 20.0))
    assert carrier_gain(1000.0) == 1.0
    assert carrier_gain(12_500.0) == 3.0
    assert carrier_gain(2000.0) == pytest.approx(10 ** (-4.5 / 20.0))


def test_relative_gains_balance_carriers_without_raising_any_above_unity() -> None:
    """The carrier needing most boost keeps unity; a lone carrier is unchanged."""
    gains = relative_loudness_gains([100.0, 1000.0, 4000.0])
    assert gains[0] == 1.0
    assert gains[1] == pytest.approx(1.0 / 3.0)
    assert gains[2] == pytest.approx(10 ** (-13.0 / 20.0) / 3.0)
    assert relative_loudness_gains([250.0]) == [1.0]
    assert relative_loudness_gains([]) == []


def test_nan_frequencies_carry_through_like_the_engine() -> None:
    """A NaN frequency has a NaN gain that is skipped when the loudest gain is found."""
    assert math.isnan(iso226_compensation_db(math.nan))
    assert math.isnan(carrier_gain(math.nan))
    gains = relative_loudness_gains([math.nan, 4000.0])
    assert math.isnan(gains[0]) and gains[1] == 1.0
    assert all(math.isnan(gain) for gain in relative_loudness_gains([math.nan, math.nan]))


def test_golden_phases_advance_by_the_golden_angle() -> None:
    """Carrier zero starts at zero and each next carrier one golden angle later."""
    assert golden_phase(0) == 0.0
    assert golden_phase(1) == pytest.approx(GOLDEN_ANGLE)
    assert 0.0 <= golden_phase(7) < 2 * np.pi


def test_mixer_ramp_rises_from_silence_and_is_clamped_to_half_the_render() -> None:
    """The ramp starts at zero, reaches one after ``ramp`` samples and fits short renders."""
    gain = mixer_ramp_gain(0, 10, 10, 100)
    assert gain.dtype == np.float32
    assert gain[0] == 0.0 and gain[-1] == 0.0
    assert gain[4] == pytest.approx(0.5 * (1 - np.cos(np.pi * 4 / 5)), abs=1e-6)
    assert np.all(mixer_ramp_gain(0, 1, 1, 100) == 1.0)
    middle = mixer_ramp_gain(40, 60, 100, 10)
    assert np.all(middle == 1.0)


def test_ramp_length_truncates_like_the_engine_cast_and_fits_half_the_render() -> None:
    """Seconds times rate truncate; NaN and negatives give no ramp; infinity fills half."""
    assert ramp_samples(0.25, 8_000, 10_000) == 2_000
    assert ramp_samples(0.00001, 8_000, 10_000) == 0
    assert ramp_samples(-1.0, 8_000, 10_000) == 0
    assert ramp_samples(math.nan, 8_000, 10_000) == 0
    assert ramp_samples(math.inf, 8_000, 10_001) == 5_000
    assert ramp_samples(3.0, 8_000, 10_000) == 5_000
