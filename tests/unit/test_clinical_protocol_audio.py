# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical protocol audio renderer tests
"""Signal, validation and resource tests for the clinical-protocol block renderers.

Every render is decoded from the WAV bytes the stream produces, so each assertion is
about audio a listener would receive.
"""

from __future__ import annotations

import tracemalloc

import numpy as np
import numpy.typing as npt
import pytest

from fluctara.audio.pcm_stream import PcmWavStream
from fluctara.protocols.clinical_protocol_audio import (
    VAGUS_DEFAULT_CARRIERS_HZ,
    VAGUS_PROTOCOLS,
    VAGUS_RHYTHMS,
    frame_count,
    render_gamma,
    render_hrv,
    render_tinnitus,
    render_vagus,
)

_RATE = 8000


def _samples(stream: PcmWavStream) -> npt.NDArray[np.float64]:
    """Decode the stream to ``(frames, 2)`` samples scaled to [-1, 1]."""
    data = b"".join(stream.iter_bytes())[44:]
    return np.frombuffer(data, dtype="<i2").reshape(-1, 2).astype(np.float64) / 32767.0


def _band_power(signal: npt.NDArray[np.float64], rate: int, low: float, high: float) -> float:
    """Return the mean spectral power of ``signal`` between ``low`` and ``high`` Hz."""
    spectrum = np.abs(np.fft.rfft(signal)) ** 2
    bins = np.fft.rfftfreq(signal.size, d=1.0 / rate)
    return float(np.mean(spectrum[(bins >= low) & (bins <= high)]))


def _dominant_hz(signal: npt.NDArray[np.float64], rate: int) -> float:
    """Return the frequency of the strongest spectral bin above 1 Hz."""
    spectrum = np.abs(np.fft.rfft(signal))
    bins = np.fft.rfftfreq(signal.size, d=1.0 / rate)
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


def _peak_code(stream: PcmWavStream) -> int:
    """Return the largest absolute 16-bit sample code in the stream."""
    data = b"".join(stream.iter_bytes())[44:]
    return int(np.max(np.abs(np.frombuffer(data, dtype="<i2").astype(np.int32))))


def test_frame_count_follows_duration_and_sample_rate() -> None:
    """One minute at 8 kHz is 480 000 frames; a vanishing duration still renders one."""
    assert frame_count(1.0, _RATE) == 480_000
    assert frame_count(1e-9, _RATE) == 1


def test_frame_count_rejects_non_positive_or_non_finite_durations() -> None:
    """Zero, negative and non-finite durations are not renderable."""
    for duration in (0.0, -1.0, float("inf")):
        with pytest.raises(ValueError, match="duration_minutes must be"):
            frame_count(duration, _RATE)


def test_frame_count_rejects_a_non_positive_sample_rate() -> None:
    """A render needs a positive sample rate."""
    with pytest.raises(ValueError, match="sample_rate must be positive"):
        frame_count(1.0, 0)


def test_renders_start_and_end_in_silence() -> None:
    """The linear fade takes every render from and back to silence."""
    samples = _samples(
        render_gamma(
            duration_minutes=0.05, frequency=40.0, modulation_type="continuous", sample_rate=_RATE
        )
    )
    assert np.all(samples[0] == 0.0)
    assert np.all(samples[-1] == 0.0)
    assert np.max(np.abs(samples[_RATE : 2 * _RATE])) > 0.5


def test_two_frame_render_fades_over_a_single_sample() -> None:
    """With one fade sample per end, the first and last frames are both silent."""
    stream = render_vagus(
        duration_minutes=2.0 / (_RATE * 60),
        protocol="anti_stress",
        intensity="gentle",
        sample_rate=_RATE,
    )
    assert stream.frame_count == 2
    assert np.all(_samples(stream) == 0.0)


def test_single_frame_render_is_not_faded() -> None:
    """A single frame has no room for a fade and is written at the target peak."""
    stream = render_hrv(
        duration_minutes=1e-9, breathing_rate=6.0, target_coherence=0.8, sample_rate=_RATE
    )
    assert stream.frame_count == 1
    assert _peak_code(stream) == int(np.float32(0.85) * 32767)


def test_gamma_continuous_carries_the_carrier_left_and_the_beat_right() -> None:
    """Left is a 250 Hz carrier; right adds a tone at carrier plus the gamma frequency."""
    samples = _samples(
        render_gamma(
            duration_minutes=0.1, frequency=40.0, modulation_type="continuous", sample_rate=_RATE
        )
    )
    assert _dominant_hz(samples[:, 0], _RATE) == pytest.approx(250.0, abs=0.5)
    right_beat = _band_power(samples[:, 1], _RATE, 289.5, 290.5)
    right_quiet = _band_power(samples[:, 1], _RATE, 330.0, 400.0)
    assert right_beat > 1e4 * right_quiet


def test_gamma_pulsed_gates_the_carrier_at_the_gamma_frequency() -> None:
    """The pulsed envelope alternates between full and 15 % level forty times a second."""
    samples = _samples(
        render_gamma(
            duration_minutes=0.05, frequency=40.0, modulation_type="pulsed", sample_rate=_RATE
        )
    )
    envelope = np.abs(samples[_RATE : 2 * _RATE, 0])
    half_cycle = _RATE // 80
    gated_on = np.max(envelope[10 : half_cycle - 10])
    gated_off = np.max(envelope[half_cycle + 10 : 2 * half_cycle - 10])
    assert gated_on == pytest.approx(0.85, abs=0.01)
    assert gated_off == pytest.approx(0.15 * gated_on, rel=0.05)


def test_gamma_alternating_moves_the_louder_side_every_half_cycle() -> None:
    """Each gamma cycle one ear is at full level and the other at 20 %, then they swap."""
    samples = _samples(
        render_gamma(
            duration_minutes=0.05,
            frequency=40.0,
            modulation_type="alternating",
            sample_rate=_RATE,
        )
    )
    cycle = _RATE // 40
    left_turn = np.max(np.abs(samples[_RATE + 10 : _RATE + cycle - 10]), axis=0)
    right_turn = np.max(np.abs(samples[_RATE + cycle + 10 : _RATE + 2 * cycle - 10]), axis=0)
    assert left_turn[0] == pytest.approx(0.85, abs=0.01)
    assert left_turn[1] == pytest.approx(0.2 * 0.85, rel=0.05)
    assert right_turn[1] == pytest.approx(0.85, abs=0.01)
    assert right_turn[0] == pytest.approx(0.2 * 0.85, rel=0.05)


def test_gamma_rejects_an_unknown_modulation() -> None:
    """Only the three documented modulation types render."""
    with pytest.raises(ValueError, match="modulation_type must be one of"):
        render_gamma(
            duration_minutes=1, frequency=40.0, modulation_type="random", sample_rate=_RATE
        )


def test_gamma_rejects_a_frequency_at_or_above_nyquist() -> None:
    """A stimulus frequency the sample rate cannot carry is refused, not aliased."""
    with pytest.raises(ValueError, match="below the Nyquist frequency"):
        render_gamma(
            duration_minutes=1, frequency=4000.0, modulation_type="pulsed", sample_rate=_RATE
        )


def test_vagus_intensity_sets_the_output_level() -> None:
    """Gentle, moderate and strong renders peak at 0.35, 0.55 and 0.75 of full scale."""
    levels = {
        intensity: _peak_code(
            render_vagus(
                duration_minutes=0.02,
                protocol="digestive",
                intensity=intensity,
                sample_rate=_RATE,
            )
        )
        for intensity in ("gentle", "moderate", "strong")
    }
    assert levels == {
        "gentle": int(np.float32(0.35) * 32767),
        "moderate": int(np.float32(0.55) * 32767),
        "strong": int(np.float32(0.75) * 32767),
    }


def test_vagus_anti_stress_is_a_slowly_swelling_500_hz_tone() -> None:
    """Anti-stress carries 500 Hz under a 0.1 Hz swell: loudest at 2.5 s, silent at 7.5 s."""
    samples = _samples(
        render_vagus(
            duration_minutes=0.2, protocol="anti_stress", intensity="moderate", sample_rate=_RATE
        )
    )
    assert _dominant_hz(samples[:, 0], _RATE) == pytest.approx(500.0, abs=0.5)
    crest = np.max(np.abs(samples[int(2.3 * _RATE) : int(2.7 * _RATE), 0]))
    trough = np.max(np.abs(samples[int(7.3 * _RATE) : int(7.7 * _RATE), 0]))
    assert crest == pytest.approx(0.55, abs=0.01)
    assert trough < 0.02 * crest


def test_vagus_anti_inflammatory_pulses_a_10_hz_tone_every_other_second() -> None:
    """Anti-inflammatory sounds 10 Hz for one second and rests with 12 ms edges."""
    samples = _samples(
        render_vagus(
            duration_minutes=0.1,
            protocol="anti_inflammatory",
            intensity="moderate",
            sample_rate=_RATE,
        )
    )
    assert np.max(np.abs(samples[int(2.1 * _RATE) : int(2.9 * _RATE), 0])) > 0.3
    assert np.max(np.abs(samples[int(3.1 * _RATE) : int(3.9 * _RATE), 0])) == 0.0
    # Verify 12 ms raised-cosine de-click edge around t = 2.0 s: mid-rise at 2.006 s is attenuated.
    mid_rise = float(np.max(np.abs(samples[int(2.004 * _RATE) : int(2.008 * _RATE), 0])))
    plateau = float(np.max(np.abs(samples[int(2.1 * _RATE) : int(2.9 * _RATE), 0])))
    assert 0.1 * plateau < mid_rise < 0.8 * plateau


def test_vagus_anti_inflammatory_rhythm_modulates_an_audible_carrier() -> None:
    """The 10 Hz rhythm is carried by the 432 Hz default carrier, not an inaudible 10 Hz tone."""
    samples = _samples(
        render_vagus(
            duration_minutes=0.1,
            protocol="anti_inflammatory",
            intensity="moderate",
            sample_rate=_RATE,
        )
    )[:, 0]
    assert _dominant_hz(samples, _RATE) == pytest.approx(432.0, abs=15.0)
    assert _band_power(samples, _RATE, 0.0, 20.0) < 1e-3 * _band_power(samples, _RATE, 412.0, 452.0)


def test_vagus_digestive_and_sleep_preparation_use_their_carriers() -> None:
    """Digestive centres on 240 Hz and sleep preparation on 180 Hz."""
    digestive = _samples(
        render_vagus(
            duration_minutes=0.1, protocol="digestive", intensity="moderate", sample_rate=_RATE
        )
    )
    sleep = _samples(
        render_vagus(
            duration_minutes=0.1, protocol="sleep_prep", intensity="moderate", sample_rate=_RATE
        )
    )
    assert _dominant_hz(digestive[:, 0], _RATE) == pytest.approx(240.0, abs=0.5)
    assert _dominant_hz(sleep[:, 0], _RATE) == pytest.approx(180.0, abs=0.5)


def test_vagus_protocol_defaults_keep_the_original_carriers_except_anti_inflammatory() -> None:
    """Only anti-inflammatory, inaudible in the original engine, moves to the 432 Hz default."""
    assert VAGUS_DEFAULT_CARRIERS_HZ == {
        "anti_stress": 500.0,
        "anti_inflammatory": 432.0,
        "digestive": 240.0,
        "sleep_prep": 180.0,
    }


@pytest.mark.parametrize("protocol", VAGUS_PROTOCOLS)
def test_vagus_named_carrier_replaces_the_protocol_carrier(protocol: str) -> None:
    """Any protocol sounds on a requested carrier, here 317 Hz."""
    samples = _samples(
        render_vagus(
            duration_minutes=0.1,
            protocol=protocol,
            intensity="moderate",
            sample_rate=_RATE,
            carrier_hz=317,
        )
    )[:, 0]
    assert _dominant_hz(samples, _RATE) == pytest.approx(317.0, abs=0.3)


@pytest.mark.parametrize("protocol", VAGUS_PROTOCOLS)
def test_binaural_vagus_makes_the_rhythm_the_difference_between_the_ears(protocol: str) -> None:
    """Right minus left phase is the protocol rhythm; the stream is stereo at the intensity peak."""
    stream = render_vagus(
        duration_minutes=0.5,
        protocol=protocol,
        intensity="strong",
        sample_rate=_RATE,
        carrier_hz=250,
        delivery="binaural",
    )
    samples = _samples(stream)
    t = np.arange(samples.shape[0], dtype=np.float64) / _RATE
    offset = -np.pi / 2 if protocol == "sleep_prep" else 0.0
    phase = 2 * np.pi * VAGUS_RHYTHMS[protocol] * t + offset
    steady = (t > 5.0) & (t < 25.0)
    if protocol == "anti_inflammatory":
        steady &= np.sin(2 * np.pi * 0.5 * t) > np.sin(np.pi * 0.15)
    left, right = _analytic(samples[:, 0]), _analytic(samples[:, 1])
    error = np.angle(right[steady] * np.conj(left[steady]) * np.exp(-1j * phase[steady]))
    assert stream.channels == 2
    assert np.max(np.abs(error)) < 0.02
    assert _peak_code(stream) == int(np.float32(0.75) * 32767)


def test_vagus_rejects_carriers_and_deliveries_it_cannot_render() -> None:
    """The carrier range and the delivery vocabulary are enforced."""
    with pytest.raises(ValueError, match="carrier_hz must be between"):
        render_vagus(
            duration_minutes=1,
            protocol="digestive",
            intensity="gentle",
            sample_rate=_RATE,
            carrier_hz=601,
        )
    with pytest.raises(ValueError, match="delivery must be one of"):
        render_vagus(
            duration_minutes=1,
            protocol="digestive",
            intensity="gentle",
            sample_rate=_RATE,
            delivery="monaural",
        )


def test_vagus_rejects_an_unknown_protocol_or_intensity() -> None:
    """Protocol and intensity come from closed vocabularies."""
    with pytest.raises(ValueError, match="protocol must be one of"):
        render_vagus(duration_minutes=1, protocol="cardiac", intensity="gentle", sample_rate=_RATE)
    with pytest.raises(ValueError, match="intensity must be one of"):
        render_vagus(duration_minutes=1, protocol="digestive", intensity="max", sample_rate=_RATE)


def test_hrv_pitch_glides_between_base_and_base_plus_90_hz_each_breath() -> None:
    """At full coherence the tone glides 360–450 Hz, lowest at breath start, highest mid-breath."""
    samples = _samples(
        render_hrv(
            duration_minutes=0.5, breathing_rate=6.0, target_coherence=1.0, sample_rate=_RATE
        )
    )
    breath_start = samples[10 * _RATE : 10 * _RATE + _RATE // 4, 0]
    mid_breath = samples[15 * _RATE - _RATE // 8 : 15 * _RATE + _RATE // 8, 0]
    assert _dominant_hz(breath_start, _RATE) == pytest.approx(360.0, abs=8.0)
    assert _dominant_hz(mid_breath, _RATE) == pytest.approx(450.0, abs=8.0)


def test_hrv_phase_is_continuous_across_block_boundaries() -> None:
    """The glide carries its phase into the next block: no click at a block edge."""
    samples = _samples(
        render_hrv(
            duration_minutes=0.3, breathing_rate=6.0, target_coherence=0.8, sample_rate=_RATE
        )
    )[:, 0]
    boundary = 1 << 16
    step_at_boundary = abs(samples[boundary] - samples[boundary - 1])
    typical_step = float(np.max(np.abs(np.diff(samples[boundary - 400 : boundary - 1]))))
    assert step_at_boundary <= typical_step * 1.05


def test_hrv_rejects_a_non_positive_breathing_rate_or_non_finite_coherence() -> None:
    """Breathing pace must be positive and coherence a real number."""
    with pytest.raises(ValueError, match="breathing_rate must be"):
        render_hrv(duration_minutes=1, breathing_rate=0.0, target_coherence=0.8, sample_rate=_RATE)
    with pytest.raises(ValueError, match="target_coherence must be finite"):
        render_hrv(
            duration_minutes=1, breathing_rate=6.0, target_coherence=float("nan"), sample_rate=_RATE
        )


def test_tinnitus_notched_noise_removes_the_band_around_the_tinnitus_frequency() -> None:
    """Inside ±200 Hz of the tinnitus frequency the noise is at least 40 dB weaker."""
    samples = _samples(
        render_tinnitus(
            duration_minutes=0.1,
            tinnitus_frequency=2000.0,
            protocol_type="notched",
            sample_rate=_RATE,
        )
    )[:, 0]
    inside = _band_power(samples, _RATE, 1800.0, 2200.0)
    below = _band_power(samples, _RATE, 1000.0, 1600.0)
    above = _band_power(samples, _RATE, 2400.0, 3000.0)
    assert inside < 1e-4 * below
    assert inside < 1e-4 * above
    assert below == pytest.approx(above, rel=0.25)


def test_tinnitus_notched_noise_is_reproducible_and_parameter_specific() -> None:
    """The same request renders the same bytes; another frequency renders different noise."""
    first = render_tinnitus(
        duration_minutes=0.02, tinnitus_frequency=2000.0, protocol_type="notched", sample_rate=_RATE
    )
    again = render_tinnitus(
        duration_minutes=0.02, tinnitus_frequency=2000.0, protocol_type="notched", sample_rate=_RATE
    )
    other = render_tinnitus(
        duration_minutes=0.02, tinnitus_frequency=2500.0, protocol_type="notched", sample_rate=_RATE
    )
    assert b"".join(first.iter_bytes()) == b"".join(again.iter_bytes())
    assert b"".join(first.iter_bytes()) != b"".join(other.iter_bytes())


def test_tinnitus_masking_is_broadband_noise() -> None:
    """Masking noise has comparable power across the spectrum, including the tinnitus band."""
    samples = _samples(
        render_tinnitus(
            duration_minutes=0.1,
            tinnitus_frequency=2000.0,
            protocol_type="masking",
            sample_rate=_RATE,
        )
    )[:, 0]
    inside = _band_power(samples, _RATE, 1800.0, 2200.0)
    outside = _band_power(samples, _RATE, 500.0, 1500.0)
    assert inside == pytest.approx(outside, rel=0.25)


def test_tinnitus_residual_inhibition_sounds_ten_seconds_of_every_thirty() -> None:
    """The same noise burst plays for 10 s at the start of each 30 s cycle."""
    samples = _samples(
        render_tinnitus(
            duration_minutes=1.0,
            tinnitus_frequency=2000.0,
            protocol_type="residual_inhibition",
            sample_rate=_RATE,
        )
    )[:, 0]
    assert np.max(np.abs(samples[1 * _RATE : 9 * _RATE])) > 0.1
    assert np.max(np.abs(samples[11 * _RATE : 29 * _RATE])) == 0.0
    assert np.array_equal(samples[31 * _RATE : 39 * _RATE], samples[1 * _RATE : 9 * _RATE])


def test_gamma_tones_stay_spectrally_pure_late_in_a_long_render() -> None:
    """Twelve minutes in, the carrier and its sidebands remain lines instead of smearing.

    With float32 seconds (61 µs resolution at twelve minutes) a tone's phase jitters and its
    power spreads between the lines; the float64 time base keeps that band near zero.
    """
    stream = render_gamma(
        duration_minutes=12.5, frequency=40.0, modulation_type="continuous", sample_rate=_RATE
    )
    late = _samples(stream)[12 * 60 * _RATE : 12 * 60 * _RATE + 10 * _RATE, 0]
    lines = sum(_band_power(late, _RATE, f - 5.0, f + 5.0) for f in (210.0, 250.0, 290.0))
    between = _band_power(late, _RATE, 400.0, 1400.0)
    assert between < 1e-8 * lines


def test_tinnitus_does_not_render_tones_at_the_tinnitus_pitch() -> None:
    """The withdrawn neuromodulation mode is not a protocol the renderer knows."""
    with pytest.raises(ValueError, match="protocol_type must be one of"):
        render_tinnitus(
            duration_minutes=1,
            tinnitus_frequency=2000.0,
            protocol_type="neuromodulation",
            sample_rate=_RATE,
        )


def test_tinnitus_rejects_an_unknown_protocol_or_unrepresentable_frequency() -> None:
    """Protocol names are closed and the frequency must fit below Nyquist."""
    with pytest.raises(ValueError, match="protocol_type must be one of"):
        render_tinnitus(
            duration_minutes=1,
            tinnitus_frequency=2000.0,
            protocol_type="silence",
            sample_rate=_RATE,
        )
    with pytest.raises(ValueError, match="tinnitus_frequency must be positive"):
        render_tinnitus(
            duration_minutes=1,
            tinnitus_frequency=4000.0,
            protocol_type="masking",
            sample_rate=_RATE,
        )


def test_tinnitus_notch_must_fit_below_nyquist() -> None:
    """A notch reaching past the Nyquist frequency cannot be rendered faithfully."""
    with pytest.raises(ValueError, match="notch around tinnitus_frequency"):
        render_tinnitus(
            duration_minutes=1,
            tinnitus_frequency=3800.0,
            protocol_type="notched",
            sample_rate=_RATE,
        )


def test_long_render_holds_one_block_of_samples_at_a_time() -> None:
    """Ten minutes of 44.1 kHz stereo gamma stream through less than 32 MB of allocations.

    The former in-memory renderer allocated well over a gigabyte for the same request.
    """
    tracemalloc.start()
    try:
        stream = render_gamma(
            duration_minutes=10.0,
            frequency=40.0,
            modulation_type="continuous",
            sample_rate=44_100,
        )
        written = sum(len(chunk) for chunk in stream.iter_bytes())
        _, peak = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert written == stream.content_length == 44 + 10 * 60 * 44_100 * 4
    assert peak < 32 * 1024 * 1024
