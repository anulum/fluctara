# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
"""Tests for file-based EBU Mode measurements."""

import numpy as np
import pytest

from fluctara.audio.conformance import (
    ChannelRole,
    default_channel_roles,
    four_phase_true_peak_estimate,
    integrated_loudness,
    loudness_range,
    maximum_momentary_loudness,
    maximum_short_term_loudness,
    measure_ebu_mode,
    true_peak_linear,
)


def _stereo_tone(
    level_dbfs: float,
    seconds: float,
    sample_rate: int = 48_000,
    frequency_hz: float = 1_000.0,
) -> np.ndarray:
    """Synthesise a stereo sine wave at ``frequency_hz`` and ``level_dbfs``."""
    time = np.arange(round(seconds * sample_rate), dtype=np.float64) / sample_rate
    tone = 10.0 ** (level_dbfs / 20.0) * np.sin(2.0 * np.pi * frequency_hz * time)
    return np.column_stack((tone, tone))


def test_file_meter_exposes_integrated_momentary_short_term_and_range() -> None:
    samples = np.concatenate((_stereo_tone(-20.0, 4.0), _stereo_tone(-30.0, 4.0)))
    result = measure_ebu_mode(samples, 48_000)
    assert result.integrated_lufs is not None
    assert result.maximum_momentary_lufs == pytest.approx(-20.0, abs=0.1)
    assert result.maximum_short_term_lufs == pytest.approx(-20.0, abs=0.1)
    assert result.loudness_range_lu == pytest.approx(10.0, abs=1.0)
    assert result.maximum_true_peak_dbtp is not None
    assert "not certification" in result.authority
    assert maximum_momentary_loudness(samples, 48_000) == pytest.approx(-20.0, abs=0.1)
    assert maximum_short_term_loudness(samples, 48_000) == pytest.approx(-20.0, abs=0.1)


def test_channel_roles_are_explicit_and_lfe_is_not_counted() -> None:
    stereo = _stereo_tone(-23.0, 1.0)
    with_lfe = np.column_stack((stereo, stereo[:, 0], np.ones(stereo.shape[0]), stereo[:, 1]))
    roles = (
        ChannelRole.LEFT,
        ChannelRole.RIGHT,
        ChannelRole.CENTRE,
        ChannelRole.LOW_FREQUENCY_EFFECTS,
        ChannelRole.LEFT_SURROUND,
    )
    assert integrated_loudness(with_lfe, 48_000, roles) is not None
    assert default_channel_roles(5)[-1] is ChannelRole.RIGHT_SURROUND
    assert default_channel_roles(6)[3] is ChannelRole.LOW_FREQUENCY_EFFECTS
    with pytest.raises(ValueError, match="roles are required"):
        default_channel_roles(4)
    with pytest.raises(ValueError, match="one channel role"):
        integrated_loudness(stereo, 48_000, [ChannelRole.LEFT])


def test_silence_short_files_and_invalid_inputs_fail_closed() -> None:
    silence = np.zeros((1_000, 2), dtype=np.float64)
    assert integrated_loudness(silence, 48_000) is None
    assert loudness_range(silence, 48_000) is None
    result = measure_ebu_mode(silence, 48_000)
    assert result.integrated_lufs is None
    assert result.maximum_momentary_lufs is None
    assert result.maximum_short_term_lufs is None
    assert result.loudness_range_lu is None
    assert result.maximum_true_peak_dbtp is None
    with pytest.raises(ValueError, match="frame-by-channel"):
        integrated_loudness(np.zeros(10), 48_000)
    invalid = np.zeros((10, 1))
    invalid[0, 0] = np.nan
    with pytest.raises(ValueError, match="finite"):
        integrated_loudness(invalid, 48_000)
    with pytest.raises(ValueError, match="positive"):
        integrated_loudness(np.zeros((10, 1)), 0)


def test_true_peak_support_remains_bounded_to_validated_rate() -> None:
    """True-peak and EBU Mode accept declared rate profiles and reject unsupported rates."""
    samples = _stereo_tone(-6.0, 0.1)
    assert true_peak_linear(samples, 48_000) > 0.0
    samples_44k1 = _stereo_tone(-20.0, 4.0, sample_rate=44_100)
    assert true_peak_linear(samples_44k1, 44_100) > 0.0
    ebu_44k1 = measure_ebu_mode(samples_44k1, 44_100)
    assert ebu_44k1.integrated_lufs == pytest.approx(-20.0, abs=0.15)
    assert ebu_44k1.maximum_true_peak_dbtp is not None

    # At 10 kHz the BS.1770-4 K-weighting high-shelf boosts by +4.04 dB over the
    # unweighted -20.691 LUFS stereo sine (-16.65 LUFS); bilinear tan(pi * f / fs)
    # adaptation keeps 44.1 kHz, 48 kHz, and high rates within 0.12 LU.
    shelf_48k = measure_ebu_mode(_stereo_tone(-20.0, 4.0, 48_000, 10_000.0), 48_000)
    shelf_44k1 = measure_ebu_mode(_stereo_tone(-20.0, 4.0, 44_100, 10_000.0), 44_100)
    assert shelf_48k.integrated_lufs is not None
    assert shelf_44k1.integrated_lufs is not None
    assert shelf_48k.integrated_lufs == pytest.approx(-16.65, abs=0.2)
    assert shelf_44k1.integrated_lufs == pytest.approx(shelf_48k.integrated_lufs, abs=0.12)

    for high_rate in (88_200, 96_000, 192_000):
        high_tone = _stereo_tone(-20.0, 1.0, sample_rate=high_rate)
        assert true_peak_linear(high_tone, high_rate) > 0.0
        ebu_high = measure_ebu_mode(high_tone, high_rate)
        assert ebu_high.integrated_lufs == pytest.approx(-20.0, abs=0.15)
        assert ebu_high.maximum_true_peak_dbtp == pytest.approx(-20.0, abs=0.1)

    with pytest.raises(ValueError, match="unsupported audio quality rate"):
        true_peak_linear(samples, 32_000)
    with pytest.raises(ValueError, match="frame-by-channel"):
        four_phase_true_peak_estimate(np.zeros(10))
    invalid = np.zeros((10, 1))
    invalid[0, 0] = np.inf
    with pytest.raises(ValueError, match="finite"):
        four_phase_true_peak_estimate(invalid)


def test_cross_rate_k_weighting_anchor_and_cancellation_free_windows() -> None:
    """1 kHz -20 dBFS tracks the 48 kHz BS.1770-5 Table 2 anchor across 8..192 kHz cleanly."""
    from fluctara.audio.conformance import _maximum_window_loudness, _window_energies

    with pytest.raises(ValueError, match="8000 Hz"):
        integrated_loudness(np.zeros((100, 2), dtype=np.float64), 4_000)

    ref_48k = integrated_loudness(_stereo_tone(-20.0, 1.0, 48_000, 1_000.0), 48_000)
    assert ref_48k is not None
    assert ref_48k == pytest.approx(-19.9933, abs=0.01)

    for rate in (44_100, 48_000, 88_200, 96_000, 192_000):
        reading = integrated_loudness(_stereo_tone(-20.0, 1.0, rate, 1_000.0), rate)
        assert reading is not None
        assert abs(reading - ref_48k) < 0.01

    reading_8k = integrated_loudness(_stereo_tone(-20.0, 2.0, 8_000, 1_000.0), 8_000)
    assert reading_8k is not None
    assert reading_8k == pytest.approx(-20.0, abs=0.25)

    # Exact-length window exercises count == 1 branch and max_off == 0 branch.
    exact = np.ones(16, dtype=np.float64)
    assert _window_energies(exact, 16, 16) == pytest.approx([1.0])
    assert _maximum_window_loudness(exact, 16) == pytest.approx(-0.691, abs=1e-12)
    assert _window_energies(exact, 0, 1).size == 0
    assert _maximum_window_loudness(exact, 0) is None

    # Disjoint hop > frames skips empty block while avoiding cancellation after 1e16 impulse.
    power = np.ones(64, dtype=np.float64)
    power[0] = 1.0e16
    energies_h1 = _window_energies(power, 16, 1)
    assert np.allclose(energies_h1[1:], 1.0, atol=1e-12)
    energies_skip = _window_energies(power, 8, 20)
    assert np.allclose(energies_skip[1:], 1.0, atol=1e-12)
