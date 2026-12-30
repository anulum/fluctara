# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Immersive audio renderer tests
"""Noise spectra, source motion, ASMR triggers, journeys and block independence.

Renders run at 16.1 kHz, just above the 8 kHz scratching band's Nyquist requirement.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

import numpy as np
import numpy.typing as npt
import pytest

from fluctara.audio import block_render
from fluctara.audio.block_render import EventTrain
from fluctara.audio.pcm_stream import PcmWavStream
from fluctara.audio.stateful_dsp import ButterworthFilter
from fluctara.immersive import immersive_audio as audio
from fluctara.immersive.immersive_audio import (
    ASMRTrigger,
    JourneyTheme,
    JourneyType,
    NoiseColour,
)

_RATE = 16_100


def _decode(stream: PcmWavStream) -> npt.NDArray[np.float64]:
    """Encode a stream and return its samples as a ``(frames, 2)`` array of codes."""
    body = b"".join(stream.iter_bytes())
    assert len(body) == stream.content_length == audio.wav_bytes(stream.frame_count)
    return np.frombuffer(body[44:], dtype="<i2").reshape(-1, 2).astype(np.float64)


def _band_energy(signal: npt.NDArray[np.float64], low: float, high: float) -> float:
    """Return the share of the signal's spectral energy between ``low`` and ``high`` hertz."""
    spectrum = np.abs(np.fft.rfft(signal)) ** 2
    frequencies = np.fft.rfftfreq(signal.size, d=1.0 / _RATE)
    return float(spectrum[(frequencies >= low) & (frequencies < high)].sum() / spectrum.sum())


def _peak_hz(signal: npt.NDArray[np.float64], low: float, high: float) -> float:
    """Return the frequency of the strongest spectral line between ``low`` and ``high``."""
    spectrum = np.abs(np.fft.rfft(signal * np.hanning(signal.size)))
    frequencies = np.fft.rfftfreq(signal.size, d=1.0 / _RATE)
    band = (frequencies >= low) & (frequencies <= high)
    return float(frequencies[band][int(np.argmax(spectrum[band]))])


def _seed() -> np.random.SeedSequence:
    """Return a fixed test seed."""
    return audio.immersive_seed("test")


def test_seeds_are_request_digests_and_children_do_not_depend_on_spawning() -> None:
    """Equal parts give equal seeds; a child seed is stable however often it is taken."""
    first, second = (
        audio.immersive_seed("asmr", "rain", 5.0),
        audio.immersive_seed("asmr", "rain", 5.0),
    )
    assert first.entropy == second.entropy
    assert audio.immersive_seed("asmr", "rain", 5).entropy != first.entropy
    one = np.random.default_rng(audio.child_seed(first, 3)).random()
    first.spawn(4)
    assert np.random.default_rng(audio.child_seed(first, 3)).random() == one


def test_octave_pink_is_the_weighted_sum_of_held_octaves_in_any_blocks() -> None:
    """Consecutive calls of any size equal the original's repeat-and-sum construction."""
    frames = 70_000
    seed = _seed()
    expected = np.zeros(frames)
    for octave in range(16):
        rng = np.random.default_rng(audio.child_seed(seed, octave))
        values = rng.standard_normal(((frames - 1) >> octave) + 1)
        expected += np.repeat(values, 2**octave)[:frames] / (octave + 1)
    pink = audio.OctavePink(seed)
    cuts = [0, 1, 2, 3, 1_000, 32_767, 32_768, 65_536, frames]
    joined = np.concatenate([pink(a, b) for a, b in zip(cuts, cuts[1:], strict=False)])
    assert np.allclose(joined, expected, rtol=0, atol=1e-12)
    expected_sigma = float(np.sqrt(np.sum(1.0 / np.arange(1, 17) ** 2)))
    sigma = audio.OctavePink.SIGMA
    assert sigma == pytest.approx(expected_sigma)


@pytest.mark.parametrize("order", [1, 2])
def test_differenced_noise_matches_the_original_prepended_differences(order: int) -> None:
    """Blue is ``diff(w, prepend=w0)``; violet differences blue with the same prepend."""
    seed = _seed()
    white = np.random.default_rng(seed).standard_normal(5_000)
    blue = np.diff(white, prepend=white[0])
    expected = blue if order == 1 else np.diff(blue, prepend=white[0])
    noise = audio.DifferencedNoise(seed, order)
    joined = np.concatenate([noise(0, 7), noise(7, 3_000), noise(3_000, 5_000)])
    assert np.allclose(joined, expected, rtol=0, atol=1e-12)


def test_inverse_a_weighting_is_bounded_and_silences_infrasound() -> None:
    """Gains are zero below 20 Hz, smallest near 2.5 kHz and held above 20 kHz."""
    frequencies = np.array([10.0, 20.0, 100.0, 1_000.0, 2_500.0, 20_000.0, 22_000.0])
    gains = audio.inverse_a_weighting(frequencies)
    assert gains[0] == 0.0
    assert gains[1] > gains[2] > gains[3] > gains[4] >= 1.0
    assert gains[5] == gains[6]
    assert np.isfinite(gains).all()


def test_grey_noise_stream_does_not_depend_on_block_sizes() -> None:
    """The shaped stream's buffered blocks equal one uninterrupted draw."""
    frames = 40_000
    whole = audio.GreyNoise(_seed(), frames, _RATE)(0, frames)
    grey = audio.GreyNoise(_seed(), frames, _RATE)
    cuts = [0, 5, 4_096, 4_097, 20_000, frames]
    joined = np.concatenate([grey(a, b) for a, b in zip(cuts, cuts[1:], strict=False)])
    assert np.array_equal(joined, whole)


def test_delay_line_delays_across_blocks_and_passes_through_at_zero() -> None:
    """A 13-sample delay starts silent and continues across blocks."""
    signal = np.arange(1.0, 101.0)
    delay = audio.DelayLine(13)
    delayed = np.concatenate([delay(signal[:5]), delay(signal[5:60]), delay(signal[60:])])
    assert np.array_equal(delayed, np.concatenate((np.zeros(13), signal[:-13])))
    assert np.array_equal(audio.DelayLine(0)(signal), signal)


def _noise(colour: NoiseColour) -> npt.NDArray[np.float64]:
    """Render 10 s of coloured noise at volume 0.5 and return one channel."""
    samples = _decode(
        audio.render_colored_noise(
            duration_minutes=10 / 60, colour=colour, volume=0.5, sample_rate=_RATE
        )
    )
    assert np.array_equal(samples[:, 0], samples[:, 1])
    assert int(np.abs(samples).max()) == int(np.float32(0.5) * 32767)
    return samples[:, 0]


def test_noise_colours_tilt_the_spectrum_as_named() -> None:
    """High-band share falls from violet to blue to white to pink to brown; grey lifts the lows."""
    signals = {colour: _noise(colour) for colour in NoiseColour}
    high = {colour: _band_energy(signal, 2_000.0, 8_050.0) for colour, signal in signals.items()}
    assert high[NoiseColour.VIOLET] > high[NoiseColour.BLUE] > high[NoiseColour.WHITE]
    assert high[NoiseColour.WHITE] > high[NoiseColour.PINK] > high[NoiseColour.BROWN]
    white_low = _band_energy(signals[NoiseColour.WHITE], 20.0, 500.0)
    assert _band_energy(signals[NoiseColour.GREY], 20.0, 500.0) > 3 * white_low
    assert _band_energy(signals[NoiseColour.GREY], 0.0, 18.0) < 1e-3


@pytest.mark.parametrize("journey", list(JourneyType))
def test_source_positions_stay_within_the_scene(journey: JourneyType) -> None:
    """Every path starts where the original starts and stays within radius 3."""
    frames = 60 * _RATE
    index = np.arange(0, frames, 97, dtype=np.float64)
    x = audio.source_x(journey, index, frames, _RATE, _seed())
    assert np.all(np.abs(x) <= 3.0)
    starts = {
        JourneyType.ORBIT: 2.0,
        JourneyType.SPIRAL: 3.0,
        JourneyType.FIGURE_EIGHT: 0.0,
        JourneyType.VERTICAL: 1.0,
    }
    if journey in starts:
        assert x[0] == pytest.approx(starts[journey])


def test_orbit_circles_every_ten_seconds_and_random_walk_glides_between_knots() -> None:
    """The orbit repeats after 10 s; the random walk is linear between whole seconds."""
    frames = 60 * _RATE
    orbit = audio.source_x(
        JourneyType.ORBIT,
        np.array([0.0, 10.0 * _RATE * (frames - 1) / frames]),
        frames,
        _RATE,
        _seed(),
    )
    assert orbit[1] == pytest.approx(orbit[0], abs=1e-3)
    index = np.array([2.0 * _RATE, 2.5 * _RATE, 3.0 * _RATE])
    walk = audio.source_x(JourneyType.RANDOM_WALK, index, frames, _RATE, _seed())
    assert walk[1] == pytest.approx((walk[0] + walk[2]) / 2.0)


def test_spatial_audio_pans_the_tone_by_position() -> None:
    """The ears carry the tone in the ratio of the pan and never exceed 0.3 together."""
    samples = _decode(
        audio.render_spatial_audio(
            duration_minutes=0.5, journey=JourneyType.ORBIT, base_frequency=300.0, sample_rate=_RATE
        )
    )
    assert _peak_hz(samples[:, 0] + samples[:, 1], 250, 350) == pytest.approx(300.0, abs=0.1)
    assert np.max(np.abs(samples[:, 0] + samples[:, 1])) <= np.float32(0.3) * 32767 + 2
    quarter = int(2.5 * _RATE)
    window = slice(quarter - 200, quarter + 200)
    assert np.max(np.abs(samples[window, 0])) == pytest.approx(
        np.max(np.abs(samples[window, 1])), rel=0.1
    )


def _asmr(trigger: ASMRTrigger, seconds: float = 20.0) -> npt.NDArray[np.float64]:
    """Render an ASMR trigger at intensity 0.5 and return one channel."""
    samples = _decode(
        audio.render_asmr(
            duration_minutes=seconds / 60, trigger=trigger, intensity=0.5, sample_rate=_RATE
        )
    )
    assert np.array_equal(samples[:, 0], samples[:, 1])
    assert int(np.abs(samples).max()) == int(np.float32(0.4) * 32767)
    return samples[:, 0]


def test_tapping_is_separate_taps_about_three_times_a_second() -> None:
    """Taps sit 0.21–0.39 s apart with silence between them."""
    layer = audio.tapping_layer(_seed(), 20 * _RATE, _RATE, 0.5)
    signal = layer(0, 20 * _RATE)
    onsets = np.flatnonzero(np.diff((np.abs(signal) > 0).astype(int)) == 1) + 1
    gaps = np.diff(onsets) / _RATE
    assert np.all((gaps >= 0.2) & (gaps <= 0.4))
    assert 40 <= onsets.size <= 100
    assert np.mean(signal == 0) > 0.8
    _asmr(ASMRTrigger.TAPPING)


def test_scratching_is_band_limited_and_moves_twice_a_second() -> None:
    """Most energy lies between 1 and 8 kHz and alternates at 2 Hz."""
    signal = _asmr(ASMRTrigger.SCRATCHING)
    assert _band_energy(signal, 900.0, 8_050.0) > 0.95
    half = _RATE // 4
    loud = np.sqrt(np.mean(signal[2 * _RATE : 2 * _RATE + half] ** 2))
    quiet = np.sqrt(np.mean(signal[2 * _RATE + half : 2 * _RATE + 2 * half] ** 2))
    assert loud / quiet == pytest.approx(1.0 / 0.3, rel=0.2)


def test_water_and_rain_have_their_bands_and_drops() -> None:
    """Water stays below 2.5 kHz with 500–800 Hz drops; rain reaches 1.2–4 kHz."""
    water = _asmr(ASMRTrigger.WATER)
    assert _band_energy(water, 0.0, 2_500.0) > 0.97
    rain = _asmr(ASMRTrigger.RAIN)
    assert _band_energy(rain, 1_200.0, 6_500.0) > _band_energy(water, 1_200.0, 6_500.0)


def test_nature_is_low_wind_swelling_at_a_tenth_of_a_hertz() -> None:
    """Wind energy stays below 1 kHz and swells over a 10 s cycle."""
    signal = _asmr(ASMRTrigger.NATURE, seconds=40.0)
    assert _band_energy(signal, 0.0, 1_000.0) > 0.9
    rms = [np.sqrt(np.mean(signal[s * _RATE : (s + 1) * _RATE] ** 2)) for s in range(10)]
    assert max(rms) > 3 * min(rms)


def test_whisper_speaks_in_syllables_and_phrases() -> None:
    """The breath band is 1.2–6 kHz and falls silent between syllables and phrases."""
    signal = _asmr(ASMRTrigger.WHISPER, seconds=30.0)
    assert _band_energy(signal, 1_100.0, 6_200.0) > 0.9
    assert np.mean(signal == 0) > 0.25


def test_fire_is_low_rumble_with_crackles() -> None:
    """Rumble keeps the low band; crackles add sharp peaks well above the rumble level."""
    signal = _asmr(ASMRTrigger.FIRE)
    assert _band_energy(signal, 0.0, 500.0) > 0.3
    assert np.max(np.abs(signal)) > 4 * np.sqrt(np.mean(signal**2))


def _journey(theme: JourneyTheme, seconds: float = 40.0) -> npt.NDArray[np.float64]:
    """Render a journey at intensity 0.6 and return both channels."""
    samples = _decode(
        audio.render_journey(
            duration_minutes=seconds / 60, theme=theme, intensity=0.6, sample_rate=_RATE
        )
    )
    assert int(np.abs(samples).max()) == int(np.float32(0.5) * 32767)
    return samples


def test_forest_places_birds_by_interaural_delay() -> None:
    """The ears differ (delayed birds and the offset stream) but share most energy."""
    samples = _journey(JourneyTheme.FOREST)
    assert not np.array_equal(samples[:, 0], samples[:, 1])
    correlation = np.corrcoef(samples[:, 0], samples[:, 1])[0, 1]
    assert 0.5 < correlation < 1.0


def test_ocean_waves_swell_every_six_seconds() -> None:
    """Loudness over 0.5 s windows repeats with a 3 s period of sin²."""
    samples = _journey(JourneyTheme.OCEAN, seconds=36.0)[:, 0]
    windows = samples[: 36 * _RATE].reshape(72, -1)
    rms = np.sqrt(np.mean(windows**2, axis=1))
    spectrum = np.abs(np.fft.rfft(rms - rms.mean()))
    assert int(np.argmax(spectrum)) == 12


@pytest.mark.parametrize(
    ("theme", "low", "high", "frequency"),
    [
        (JourneyTheme.SPACE, 40.0, 60.0, 50.0),
        (JourneyTheme.TEMPLE, 400.0, 460.0, 432.0),
        (JourneyTheme.CAVE, 45.0, 65.0, 55.0),
        (JourneyTheme.MOUNTAIN, 55.0, 75.0, 65.0),
    ],
)
def test_tonal_journeys_carry_their_fundamental(
    theme: JourneyTheme, low: float, high: float, frequency: float
) -> None:
    """Each tonal scene's fundamental is its strongest line in its band."""
    samples = _journey(theme)
    assert _peak_hz(samples[:, 0], low, high) == pytest.approx(frequency, abs=0.1)


def test_temple_rings_a_528_hertz_bell_at_fifteen_seconds() -> None:
    """The first bell starts at 15 s."""
    samples = _journey(JourneyTheme.TEMPLE, seconds=40.0)[:, 0]
    before = samples[14 * _RATE : 15 * _RATE]
    after = samples[15 * _RATE : 16 * _RATE]
    assert _band_energy(after, 520.0, 536.0) > 5 * _band_energy(before, 520.0, 536.0)


RenderCall = Callable[[], PcmWavStream]


@pytest.mark.parametrize(
    "render",
    [
        lambda: audio.render_journey(
            duration_minutes=0.1, theme=JourneyTheme.FOREST, intensity=0.5, sample_rate=_RATE
        ),
        lambda: audio.render_journey(
            duration_minutes=0.1, theme=JourneyTheme.CAVE, intensity=0.5, sample_rate=_RATE
        ),
        lambda: audio.render_asmr(
            duration_minutes=0.1, trigger=ASMRTrigger.FIRE, intensity=0.7, sample_rate=_RATE
        ),
        lambda: audio.render_asmr(
            duration_minutes=0.1, trigger=ASMRTrigger.WHISPER, intensity=0.7, sample_rate=_RATE
        ),
        lambda: audio.render_colored_noise(
            duration_minutes=0.1, colour=NoiseColour.GREY, volume=0.4, sample_rate=_RATE
        ),
        lambda: audio.render_colored_noise(
            duration_minutes=0.1, colour=NoiseColour.PINK, volume=0.4, sample_rate=_RATE
        ),
        lambda: audio.render_spatial_audio(
            duration_minutes=0.1,
            journey=JourneyType.RANDOM_WALK,
            base_frequency=150.0,
            sample_rate=_RATE,
        ),
    ],
)
def test_renders_do_not_depend_on_block_size(
    render: RenderCall, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cutting a render into 997-sample blocks yields exactly the same file."""
    whole = b"".join(render().iter_bytes())

    def small_blocks(frames: int) -> Iterator[tuple[int, int]]:
        """Yield 997-sample ranges."""
        return block_render.block_ranges(frames, 997)

    monkeypatch.setattr(audio, "block_ranges", small_blocks)
    assert b"".join(render().iter_bytes()) == whole


def test_renders_refuse_a_sample_rate_below_the_scratching_band() -> None:
    """The sample rate must carry 8 kHz."""
    with pytest.raises(ValueError, match="16001"):
        audio.render_asmr(
            duration_minutes=5.0, trigger=ASMRTrigger.RAIN, intensity=0.5, sample_rate=16_000
        )


def test_events_are_rendered_only_where_blocks_reach_them() -> None:
    """Split events equal whole events; unsorted starts and shape mismatches are refused."""
    calls: list[int] = []

    def ramp(index: int) -> npt.NDArray[np.float64]:
        """Return event ``index``'s ramp and record the call."""
        calls.append(index)
        samples: npt.NDArray[np.float64] = np.arange(1.0, 7.0) * (index + 1)
        return samples

    events = EventTrain(
        np.array([0, 5, 16], dtype=np.int64), np.array([6, 6, 6], dtype=np.int64), ramp
    )
    whole = np.zeros(20)
    events.add_to(whole, 0, 20)
    split = np.zeros(20)
    for start, stop in ((0, 3), (3, 9), (9, 17), (17, 20)):
        block = np.zeros(stop - start)
        events.add_to(block, start, stop)
        split[start:stop] = block
    assert np.array_equal(split, whole)
    assert whole[5] == 6.0 + 2.0
    empty = EventTrain(np.zeros(0, dtype=np.int64), np.zeros(0, dtype=np.int64), ramp)
    empty.add_to(np.zeros(3), 0, 3)
    with pytest.raises(ValueError, match="sorted"):
        EventTrain(np.array([5, 1], dtype=np.int64), np.array([1, 1], dtype=np.int64), ramp)
    with pytest.raises(ValueError, match="shape"):
        EventTrain(np.array([1], dtype=np.int64), np.array([1, 1], dtype=np.int64), ramp)


def test_zero_length_overlap_is_skipped() -> None:
    """An event shorter than the longest one that ends before the block adds nothing."""
    events = EventTrain(
        np.array([0, 1], dtype=np.int64), np.array([1, 10], dtype=np.int64), lambda i: np.ones(10)
    )
    block = np.zeros(5)
    events.add_to(block, 5, 10)
    assert block.tolist() == [1.0] * 5


def test_butterworth_two_passes_square_the_magnitude_and_validate_design() -> None:
    """A tone at a lowpass cutoff keeps a quarter of its power; bad designs are refused."""
    tone = np.sin(2.0 * np.pi * 1_000.0 * np.arange(64_400) / _RATE)
    filtered = ButterworthFilter(2, 1_000.0, "lowpass", _RATE).apply(tone)[32_200:]
    assert float(np.mean(filtered**2)) / 0.5 == pytest.approx(0.25, abs=0.01)
    lowpass = ButterworthFilter(4, 2_000.0, "lowpass", _RATE)
    assert lowpass.apply(np.zeros(0)).shape == (0,)
    whole = ButterworthFilter(2, (1_000.0, 3_000.0), "bandpass", _RATE).apply(tone)
    band = ButterworthFilter(2, (1_000.0, 3_000.0), "bandpass", _RATE)
    assert np.array_equal(np.concatenate((band.apply(tone[:999]), band.apply(tone[999:]))), whole)
    for order, cutoff, passes in (
        (0, 1_000.0, 2),
        (2, 1_000.0, 0),
        (2, 8_050.0, 2),
        (2, (0.0, 100.0), 2),
    ):
        with pytest.raises(ValueError):
            ButterworthFilter(
                order, cutoff, "lowpass" if isinstance(cutoff, float) else "bandpass", _RATE, passes
            )


def test_event_positions_are_empty_when_nothing_fits() -> None:
    """No events are drawn for a zero count or a render shorter than the event margin."""
    for count, frames, margin in ((0, 1_000, 10), (5, 10, 10)):
        starts, values = audio._uniform_positions(_seed(), count, frames, margin)
        assert starts.shape == (0,) and values.shape == (0, 2)
    starts, values = audio._uniform_positions(_seed(), 50, 1_000, 10)
    assert np.all(np.diff(starts) >= 0) and np.all((starts >= 0) & (starts < 990))
    assert values.shape == (50, 2)


def test_output_size_counts_frames_of_four_bytes() -> None:
    """A two-hour noise render at 44.1 kHz is 317.52 million frames."""
    assert audio.wav_bytes(audio.frames_for_minutes(120.0)) == 44 + 317_520_000 * 4
