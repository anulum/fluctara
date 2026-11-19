# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol generator audio tests
"""Signal and validation tests for the ``/api/v1/protocols/*/generate`` renderers.

Assertions are made on decoded WAV bytes, so they describe what a listener receives.
Renders use 8 kHz where the signal allows it, to keep spectra cheap to compute.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt
import pytest

from fluctara.audio.block_render import SHAPING_FRAME, shaped_noise
from fluctara.audio.pcm_stream import PcmWavStream
from fluctara.audio.rhythm_delivery import DEFAULT_CARRIER_HZ
from fluctara.protocols.protocol_generator_audio import (
    VAGUS_MODES,
    render_gamma,
    render_hrv_guide,
    render_tinnitus,
    render_vagus,
    vagal_rhythm,
)

_RATE = 8000


def _samples(stream: PcmWavStream) -> npt.NDArray[np.float64]:
    """Decode the stream to ``(frames, 2)`` samples scaled to [-1, 1]."""
    data = b"".join(stream.iter_bytes())[44:]
    return np.frombuffer(data, dtype="<i2").reshape(-1, 2).astype(np.float64) / 32767.0


def _band_power(signal: npt.NDArray[np.float64], low: float, high: float) -> float:
    """Return the mean spectral power between ``low`` and ``high`` Hz at the test rate."""
    spectrum = np.abs(np.fft.rfft(signal)) ** 2
    bins = np.fft.rfftfreq(signal.size, d=1.0 / _RATE)
    return float(np.mean(spectrum[(bins >= low) & (bins <= high)]))


def _dominant_hz(signal: npt.NDArray[np.float64]) -> float:
    """Return the frequency of the strongest spectral bin above 1 Hz at the test rate."""
    spectrum = np.abs(np.fft.rfft(signal))
    bins = np.fft.rfftfreq(signal.size, d=1.0 / _RATE)
    spectrum[bins < 1.0] = 0.0
    return float(bins[int(np.argmax(spectrum))])


def _analytic(signal: npt.NDArray[np.float64]) -> npt.NDArray[np.complex128]:
    """Return the analytic signal of ``signal`` (its positive-frequency half, doubled)."""
    spectrum = np.fft.fft(signal)
    weights = np.zeros(signal.size)
    weights[0] = 1.0
    weights[1 : (signal.size + 1) // 2] = 2.0
    if signal.size % 2 == 0:
        weights[signal.size // 2] = 1.0
    analytic: npt.NDArray[np.complex128] = np.fft.ifft(spectrum * weights)
    return analytic


def _envelope_rate(signal: npt.NDArray[np.float64]) -> float:
    """Return the strongest modulation frequency of ``signal``'s analytic-signal envelope."""
    envelope = np.abs(_analytic(signal))
    return _dominant_hz(envelope - np.mean(envelope))


def test_gamma_binaural_puts_a_40_hz_beat_between_the_ears() -> None:
    """The ears differ only by a 250 Hz tone left and a 290 Hz tone right; both pulse at 40 Hz."""
    samples = _samples(
        render_gamma(
            duration_seconds=4.0,
            carrier_frequency=250.0,
            modulation_depth=0.8,
            include_binaural=True,
            sample_rate=_RATE,
        )
    )
    difference = samples[:, 1] - samples[:, 0]
    beat = _band_power(difference, 289.0, 291.0)
    assert beat == pytest.approx(_band_power(difference, 249.0, 251.0), rel=0.05)
    assert _band_power(difference, 209.0, 211.0) < 1e-3 * beat
    assert _envelope_rate(samples[:, 0]) == pytest.approx(40.0, abs=0.5)
    assert int(np.max(np.abs(samples[:, 0])) * 32767) == int(np.float32(0.8) * 32767)


def test_gamma_without_binaural_is_a_mono_40_hz_modulated_carrier() -> None:
    """Both output channels match and the carrier's envelope pulses at 40 Hz."""
    stream = render_gamma(
        duration_seconds=2.0,
        carrier_frequency=400.0,
        modulation_depth=1.0,
        include_binaural=False,
        sample_rate=_RATE,
    )
    samples = _samples(stream)
    assert stream.channels == 1
    assert np.array_equal(samples[:, 0], samples[:, 1])
    assert _dominant_hz(samples[:, 0]) == pytest.approx(400.0, abs=1.0)
    assert _envelope_rate(samples[:, 0]) == pytest.approx(40.0, abs=0.5)


def test_gamma_refuses_depth_outside_the_unit_interval_and_unrepresentable_carriers() -> None:
    """Depth is a fraction and the beat tone must fit below Nyquist."""
    with pytest.raises(ValueError, match="modulation_depth"):
        render_gamma(
            duration_seconds=1.0,
            carrier_frequency=250.0,
            modulation_depth=1.5,
            include_binaural=True,
            sample_rate=_RATE,
        )
    with pytest.raises(ValueError, match="Nyquist"):
        render_gamma(
            duration_seconds=1.0,
            carrier_frequency=3980.0,
            modulation_depth=0.5,
            include_binaural=True,
            sample_rate=_RATE,
        )


def test_short_render_fades_over_half_its_length() -> None:
    """A render shorter than the two 30 s ramps still starts and ends in silence."""
    samples = _samples(
        render_gamma(
            duration_seconds=1.0,
            carrier_frequency=250.0,
            modulation_depth=0.8,
            include_binaural=True,
            sample_rate=_RATE,
        )
    )
    assert np.all(samples[0] == 0.0) and np.all(samples[-1] == 0.0)


def test_long_render_reaches_full_level_only_after_the_30_second_ramp() -> None:
    """With a 70 s render the level is still rising at 15 s and full from 30 s to 40 s."""
    samples = _samples(
        render_vagus(duration_seconds=70.0, mode="low_frequency", intensity=1.0, sample_rate=_RATE)
    )[:, 0]
    rising = np.max(np.abs(samples[15 * _RATE : 16 * _RATE]))
    full = np.max(np.abs(samples[30 * _RATE : 40 * _RATE]))
    assert rising == pytest.approx(0.5, abs=0.05)
    assert full == pytest.approx(1.0, abs=0.01)


def _assert_rhythm_on_audible_carrier(mode: str, rhythm_hz: float) -> None:
    """Check that ``mode`` is 432 Hz sound whose envelope pulses at ``rhythm_hz``."""
    stream = render_vagus(duration_seconds=70.0, mode=mode, intensity=0.7, sample_rate=_RATE)
    samples = _samples(stream)[30 * _RATE : 40 * _RATE, 0]
    assert stream.channels == 1
    assert _dominant_hz(samples) == pytest.approx(DEFAULT_CARRIER_HZ, abs=30.0)
    assert _band_power(samples, 0.0, 20.0) < 1e-3 * _band_power(samples, 402.0, 462.0)
    assert _envelope_rate(samples) == pytest.approx(rhythm_hz, abs=1.6)


def test_low_frequency_mode_pulses_an_audible_carrier_at_1_hz() -> None:
    """The 1 Hz rhythm is heard as the default 432 Hz carrier swelling once a second."""
    _assert_rhythm_on_audible_carrier("low_frequency", 1.0)


def test_anti_inflammatory_mode_pulses_an_audible_carrier_at_10_hz() -> None:
    """The 10 Hz rhythm is heard as the 432 Hz carrier pulsing ten times a second."""
    _assert_rhythm_on_audible_carrier("anti_inflammatory", 10.0)


def test_anti_stress_mode_pulses_an_audible_carrier_near_25_hz() -> None:
    """The 25 ± 1.5 Hz rhythm is heard as the 432 Hz carrier pulsing about 25 times a second."""
    _assert_rhythm_on_audible_carrier("anti_stress", 25.0)


@pytest.mark.parametrize("carrier_hz", [100, 257, 600])
def test_vagus_carrier_is_adjustable_across_its_range(carrier_hz: int) -> None:
    """The requested carrier is the sound's strongest frequency, at either end of the range."""
    samples = _samples(
        render_vagus(
            duration_seconds=4.0,
            mode="low_frequency",
            intensity=0.7,
            carrier_hz=carrier_hz,
            sample_rate=_RATE,
        )
    )[:, 0]
    assert _dominant_hz(samples) == pytest.approx(carrier_hz, abs=0.3)


@pytest.mark.parametrize("mode", VAGUS_MODES)
def test_binaural_vagus_makes_the_rhythm_the_difference_between_the_ears(mode: str) -> None:
    """Right minus left phase follows the mode's rhythm; each ear alone holds a steady level."""
    stream = render_vagus(
        duration_seconds=70.0,
        mode=mode,
        intensity=0.6,
        carrier_hz=300,
        delivery="binaural",
        sample_rate=_RATE,
    )
    samples = _samples(stream)
    left, right = _analytic(samples[:, 0]), _analytic(samples[:, 1])
    t = np.arange(samples.shape[0], dtype=np.float64) / _RATE
    phase, gate = vagal_rhythm(mode, t)
    steady = (t > 31.0) & (t < 39.0)
    if gate is not None:
        # Judge phase only well inside each sounding second, away from the gate edges.
        steady &= np.abs(np.sin(2 * np.pi * 0.5 * t)) > np.sin(np.pi * 0.15)
        steady &= gate > 0
    error = np.angle(right[steady] * np.conj(left[steady]) * np.exp(-1j * phase[steady]))
    assert stream.channels == 2
    assert np.max(np.abs(error)) < 0.02
    level = np.abs(left[steady])
    assert np.max(level) - np.min(level) < 0.02 * np.max(level)
    assert _dominant_hz(samples[30 * _RATE : 40 * _RATE, 0]) == pytest.approx(300.0, abs=0.1)
    codes = np.rint(np.abs(samples) * 32767.0)
    assert int(np.max(codes)) == int(np.float32(0.6) * 32767)


def test_binaural_ears_are_scaled_together() -> None:
    """Both ears reach the same peak, so neither is louder than the other."""
    samples = _samples(
        render_vagus(
            duration_seconds=40.0,
            mode="low_frequency",
            intensity=0.9,
            carrier_hz=432,
            delivery="binaural",
            sample_rate=_RATE,
        )
    )
    left_peak, right_peak = np.max(np.abs(samples[30 * _RATE :]), axis=0)
    assert left_peak == pytest.approx(right_peak, abs=2.0 / 32767)


def test_anti_inflammatory_sounds_one_second_in_two() -> None:
    """The 10 Hz pattern is gated on for a second and off for the next with 12 ms edges."""
    samples = _samples(
        render_vagus(
            duration_seconds=70.0, mode="anti_inflammatory", intensity=0.7, sample_rate=_RATE
        )
    )[:, 0]
    plateau = float(np.max(np.abs(samples[int(32.1 * _RATE) : int(32.9 * _RATE)])))
    mid_rise = float(np.max(np.abs(samples[int(32.004 * _RATE) : int(32.008 * _RATE)])))
    assert plateau > 0.3
    assert 0.1 * plateau < mid_rise < 0.8 * plateau
    assert np.max(np.abs(samples[int(33.1 * _RATE) : int(33.9 * _RATE)])) == 0.0


def test_ssp_inspired_swells_the_carrier_every_ten_seconds() -> None:
    """The carrier rises and falls once every 10 s at the requested intensity."""
    samples = _samples(
        render_vagus(duration_seconds=70.0, mode="ssp_inspired", intensity=0.5, sample_rate=_RATE)
    )[:, 0]
    crest = np.max(np.abs(samples[int(32.3 * _RATE) : int(32.7 * _RATE)]))
    trough = np.max(np.abs(samples[int(37.3 * _RATE) : int(37.7 * _RATE)]))
    assert crest == pytest.approx(0.5, abs=0.01)
    assert trough < 0.02 * crest


def test_vagus_refuses_unknown_modes_and_intensities_outside_the_unit_interval() -> None:
    """Modes are a closed list and intensity is an output level up to full scale."""
    with pytest.raises(ValueError, match="mode must be one of"):
        render_vagus(duration_seconds=1.0, mode="cardiac", intensity=0.5, sample_rate=_RATE)
    with pytest.raises(ValueError, match="intensity"):
        render_vagus(duration_seconds=1.0, mode="ssp_inspired", intensity=0.0, sample_rate=_RATE)


def test_vagus_refuses_carriers_deliveries_and_rates_it_cannot_render() -> None:
    """The carrier range, the delivery vocabulary and the Nyquist limit are enforced."""
    with pytest.raises(ValueError, match="carrier_hz must be between"):
        render_vagus(duration_seconds=1.0, mode="low_frequency", intensity=0.5, carrier_hz=99.0)
    with pytest.raises(ValueError, match="delivery must be one of"):
        render_vagus(
            duration_seconds=1.0, mode="low_frequency", intensity=0.5, delivery="isochronic"
        )
    with pytest.raises(ValueError, match="Nyquist"):
        render_vagus(
            duration_seconds=1.0,
            mode="anti_stress",
            intensity=0.5,
            carrier_hz=600.0,
            sample_rate=1250,
        )


def test_hrv_pacer_glides_from_300_to_400_hz_within_each_breath() -> None:
    """At six breaths a minute the tone is lowest at a breath's start and highest halfway."""
    samples = _samples(
        render_hrv_guide(duration_seconds=90.0, breathing_rate=6.0, sample_rate=_RATE)
    )[:, 0]
    breath_start = samples[40 * _RATE : 40 * _RATE + _RATE // 4]
    mid_breath = samples[45 * _RATE - _RATE // 8 : 45 * _RATE + _RATE // 8]
    assert _dominant_hz(breath_start) == pytest.approx(300.0, abs=8.0)
    assert _dominant_hz(mid_breath) == pytest.approx(400.0, abs=8.0)
    assert int(np.max(np.abs(samples)) * 32767) == int(np.float32(0.3) * 32767)


def test_hrv_refuses_a_non_positive_breathing_rate() -> None:
    """Breathing pace must be positive."""
    with pytest.raises(ValueError, match="breathing_rate"):
        render_hrv_guide(duration_seconds=1.0, breathing_rate=0.0, sample_rate=_RATE)


def test_notched_music_removes_the_notch_from_pink_noise() -> None:
    """Inside the notch the noise is at least 40 dB weaker; outside it falls with frequency."""
    samples = _samples(
        render_tinnitus(
            duration_seconds=70.0,
            protocol="notched_music",
            tinnitus_frequency=2000.0,
            notch_width=600.0,
            sample_rate=_RATE,
        )
    )[30 * _RATE : 40 * _RATE, 0]
    inside = _band_power(samples, 1800.0, 2200.0)
    assert inside < 1e-4 * _band_power(samples, 2400.0, 2800.0)
    assert _band_power(samples, 200.0, 400.0) > 3.0 * _band_power(samples, 2400.0, 2800.0)


def test_masking_is_pink_noise_at_the_masking_level() -> None:
    """Power halves with each octave (within tolerance) and peaks at 0.3."""
    samples = _samples(
        render_tinnitus(
            duration_seconds=70.0,
            protocol="masking",
            tinnitus_frequency=2000.0,
            notch_width=500.0,
            sample_rate=_RATE,
        )
    )[:, 0]
    window = samples[30 * _RATE : 40 * _RATE]
    ratio = _band_power(window, 400.0, 800.0) / _band_power(window, 1600.0, 3200.0)
    assert ratio == pytest.approx(4.0, rel=0.25)
    assert int(np.max(np.abs(samples)) * 32767) == int(np.float32(0.3) * 32767)


def test_neuromodulation_is_brown_noise() -> None:
    """Power falls by about a factor of four per octave above the 20 Hz floor."""
    samples = _samples(
        render_tinnitus(
            duration_seconds=70.0,
            protocol="neuromodulation",
            tinnitus_frequency=2000.0,
            notch_width=500.0,
            sample_rate=_RATE,
        )
    )[30 * _RATE : 40 * _RATE, 0]
    ratio = _band_power(samples, 200.0, 400.0) / _band_power(samples, 800.0, 1600.0)
    assert ratio == pytest.approx(16.0, rel=0.3)


def test_residual_inhibition_sounds_the_first_ten_seconds_of_each_cycle() -> None:
    """Noise plays from 30 s to 40 s of a cycle boundary and stops until 60 s."""
    samples = _samples(
        render_tinnitus(
            duration_seconds=100.0,
            protocol="residual_inhibition",
            tinnitus_frequency=2000.0,
            notch_width=500.0,
            sample_rate=_RATE,
        )
    )[:, 0]
    assert np.max(np.abs(samples[31 * _RATE : 39 * _RATE])) > 0.05
    assert np.max(np.abs(samples[41 * _RATE : 59 * _RATE])) == 0.0
    assert not np.array_equal(samples[31 * _RATE : 39 * _RATE], samples[61 * _RATE : 69 * _RATE])


def test_tinnitus_renders_are_reproducible_for_equal_parameters() -> None:
    """The same request produces the same bytes."""

    def render() -> bytes:
        """Render a short notched sound."""
        stream = render_tinnitus(
            duration_seconds=1.0,
            protocol="notched_music",
            tinnitus_frequency=2000.0,
            notch_width=500.0,
            sample_rate=_RATE,
        )
        return b"".join(stream.iter_bytes())

    assert render() == render()


def test_tinnitus_refuses_unknown_protocols_and_notches_that_do_not_fit() -> None:
    """Protocols are closed; width must be positive and the notch must fit the band."""
    with pytest.raises(ValueError, match="protocol must be one of"):
        render_tinnitus(
            duration_seconds=1.0,
            protocol="silence",
            tinnitus_frequency=2000.0,
            notch_width=500.0,
            sample_rate=_RATE,
        )
    with pytest.raises(ValueError, match="notch_width"):
        render_tinnitus(
            duration_seconds=1.0,
            protocol="masking",
            tinnitus_frequency=2000.0,
            notch_width=0.0,
            sample_rate=_RATE,
        )
    with pytest.raises(ValueError, match="notch must lie"):
        render_tinnitus(
            duration_seconds=1.0,
            protocol="notched_music",
            tinnitus_frequency=3900.0,
            notch_width=400.0,
            sample_rate=_RATE,
        )
    with pytest.raises(ValueError, match="Nyquist"):
        render_tinnitus(
            duration_seconds=1.0,
            protocol="masking",
            tinnitus_frequency=5000.0,
            notch_width=400.0,
            sample_rate=_RATE,
        )


def test_block_frame_count_refuses_a_non_positive_duration() -> None:
    """A zero-length render has no frames to stream."""
    with pytest.raises(ValueError, match="duration must be a positive finite number"):
        render_hrv_guide(duration_seconds=0.0, breathing_rate=6.0, sample_rate=_RATE)


def test_spectral_shaping_requires_one_gain_per_bin() -> None:
    """A gain vector of the wrong length is refused before any noise is drawn."""
    with pytest.raises(ValueError, match="gains must have"):
        next(shaped_noise(10, np.random.default_rng(1), np.ones(SHAPING_FRAME)))


def test_unit_spectral_gain_reconstructs_the_noise_exactly() -> None:
    """With every gain at one, the shaped noise equals the drawn noise sample for sample."""
    frames = 3 * SHAPING_FRAME + 123
    shaped = np.concatenate(
        list(shaped_noise(frames, np.random.default_rng(5), np.ones(SHAPING_FRAME // 2 + 1)))
    )
    rng = np.random.default_rng(5)
    hop = SHAPING_FRAME // 2
    drawn = np.concatenate(
        [rng.normal(0.0, 1.0, min(hop, frames - start)) for start in range(0, frames, hop)]
    )
    assert shaped.size == frames
    assert np.allclose(shaped, drawn, atol=1e-9)
