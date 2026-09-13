# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Generative soundscape renderer tests
"""The streamed generative soundscape: format, determinism, layers and ornaments.

Sample-level agreement with the in-memory renderer it replaced is measured separately
(``docs/internal/reviews/avail01-20260913/evidence/soundscape_parity_*.json``).
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt
import pytest

from fluctara.voiceai import soundscape_audio
from fluctara.voiceai.soundscape_audio import (
    BELL_MULTIPLIERS,
    MOOD_TEMPLATES,
    PEAK,
    SAMPLE_RATE,
    Ornaments,
    SoundscapeMood,
    SoundscapeStyle,
    render_soundscape,
    soundscape_seed,
    soundscape_wav_bytes,
)


def _samples(
    style: SoundscapeStyle,
    mood: SoundscapeMood = SoundscapeMood.CALM,
    *,
    minutes: float = 0.5,
    evolution_rate: float = 0.5,
) -> npt.NDArray[np.int32]:
    """Render a soundscape and decode its stereo 16-bit samples."""
    stream = render_soundscape(
        duration_minutes=minutes, style=style, mood=mood, evolution_rate=evolution_rate
    )
    body = b"".join(stream.iter_bytes())
    assert len(body) == stream.content_length == soundscape_wav_bytes(minutes)
    return np.frombuffer(body[44:], dtype="<i2").reshape(-1, 2).astype(np.int32)


def _spectrum_peak_hz(signal: npt.NDArray[np.float64], low_hz: float, high_hz: float) -> float:
    """Return the frequency of the largest spectral line between two frequencies."""
    spectrum = np.abs(np.fft.rfft(signal * np.hanning(signal.size)))
    frequencies = np.fft.rfftfreq(signal.size, d=1.0 / SAMPLE_RATE)
    band = (frequencies >= low_hz) & (frequencies <= high_hz)
    return float(frequencies[band][int(np.argmax(spectrum[band]))])


@pytest.mark.parametrize("style", list(SoundscapeStyle))
def test_every_style_is_a_normalised_faded_mono_wav(style: SoundscapeStyle) -> None:
    """Both channels are equal, the peak is 0.72 and the file starts and ends silent."""
    samples = _samples(style)
    assert samples.shape == (int(0.5 * 60 * SAMPLE_RATE), 2)
    assert np.array_equal(samples[:, 0], samples[:, 1])
    assert int(np.max(np.abs(samples))) == int(np.float32(PEAK) * 32767)
    assert samples[0, 0] == samples[-1, 0] == 0


def test_header_declares_two_kilohertz_16_bit_stereo() -> None:
    """The RIFF header describes the format the samples are written in."""
    stream = render_soundscape(
        duration_minutes=0.1,
        style=SoundscapeStyle.AMBIENT,
        mood=SoundscapeMood.FOCUS,
        evolution_rate=0.2,
    )
    header = stream.header()
    assert header[22:24] == (2).to_bytes(2, "little")
    assert int.from_bytes(header[24:28], "little") == SAMPLE_RATE
    assert header[34:36] == (16).to_bytes(2, "little")


def test_a_request_always_renders_the_same_file_and_parameters_change_it() -> None:
    """Every random choice is replayed from the request's seed."""
    first = _samples(SoundscapeStyle.GENERATIVE, evolution_rate=0.4)
    assert np.array_equal(first, _samples(SoundscapeStyle.GENERATIVE, evolution_rate=0.4))
    assert not np.array_equal(first, _samples(SoundscapeStyle.GENERATIVE, evolution_rate=0.6))


def test_seed_is_the_digest_of_style_mood_duration_and_rate() -> None:
    """The seed text keeps the float spelling of the duration, as the renderer always has."""
    seed = soundscape_seed(SoundscapeStyle.NATURE, SoundscapeMood.DREAMY, 10.0, 0.5)
    assert seed == soundscape_seed(SoundscapeStyle.NATURE, SoundscapeMood.DREAMY, 10.0, 0.5)
    assert seed != soundscape_seed(SoundscapeStyle.NATURE, SoundscapeMood.DREAMY, 10.5, 0.5)
    assert 0 <= seed < 2**64


@pytest.mark.parametrize("mood", list(SoundscapeMood))
def test_minimal_soundscape_is_centred_on_the_mood_carrier(mood: SoundscapeMood) -> None:
    """The harmonic bed's fundamental is the strongest line of a minimal soundscape."""
    samples = _samples(SoundscapeStyle.MINIMAL, mood, evolution_rate=0.1)[:, 0].astype(np.float64)
    carrier = MOOD_TEMPLATES[mood].carrier
    assert _spectrum_peak_hz(samples, 60.0, 500.0) == pytest.approx(carrier, abs=0.1)


def test_drone_adds_its_64_hertz_tone() -> None:
    """The drone texture's 64 Hz tone rises above the calm bed below the carrier."""
    samples = _samples(SoundscapeStyle.DRONE)[:, 0].astype(np.float64)
    assert _spectrum_peak_hz(samples, 50.0, 90.0) == pytest.approx(64.0, abs=0.1)


def test_cosmic_adds_the_half_carrier_sweep() -> None:
    """Cosmic and generative soundscapes carry a tone at half the carrier."""
    samples = _samples(SoundscapeStyle.COSMIC, SoundscapeMood.ENERGIZE)[:, 0].astype(np.float64)
    assert _spectrum_peak_hz(samples, 100.0, 130.0) == pytest.approx(110.0, abs=0.1)


def test_ornaments_added_in_blocks_equal_ornaments_added_at_once() -> None:
    """An ornament that straddles a block boundary is split without loss or overlap."""
    waveforms = np.arange(1.0, 13.0).reshape(2, 6)
    ornaments = Ornaments(
        waveforms, np.array([0, 5, 16], dtype=np.int64), np.array([0, 1, 0], dtype=np.int64)
    )
    whole = np.zeros(20)
    ornaments.add_to(whole, 0, 20)
    split = np.zeros(20)
    for start, stop in ((0, 3), (3, 9), (9, 17), (17, 20)):
        block = np.zeros(stop - start)
        ornaments.add_to(block, start, stop)
        split[start:stop] = block
    assert np.array_equal(split, whole)
    assert whole[5] == 6.0 + 7.0
    assert whole[16:].tolist() == [1.0, 2.0, 3.0, 4.0]


def test_bells_follow_the_evolution_rate_and_draw_one_multiplier_each() -> None:
    """Faster evolution rings bells more often; each bell uses one of four multipliers."""
    frames = 60 * SAMPLE_RATE
    slow = soundscape_audio._bells(frames, np.random.default_rng(1), 100.0, 0.1)
    fast = soundscape_audio._bells(frames, np.random.default_rng(1), 100.0, 1.0)
    assert np.diff(slow.starts).tolist() == [int(8.5 * SAMPLE_RATE)] * (slow.starts.size - 1)
    assert np.diff(fast.starts).tolist() == [int(4.0 * SAMPLE_RATE)] * (fast.starts.size - 1)
    assert fast.waveforms.shape == (len(BELL_MULTIPLIERS), int(0.3 * SAMPLE_RATE))
    assert set(fast.kinds.tolist()) <= set(range(len(BELL_MULTIPLIERS)))


def test_chirps_keep_about_half_of_the_eleven_second_marks() -> None:
    """Each 11 s mark keeps its chirp with probability one half."""
    frames = 3_600 * SAMPLE_RATE
    chirps = soundscape_audio._chirps(frames, np.random.default_rng(5))
    marks = len(range(0, frames - chirps.waveforms.shape[1], 11 * SAMPLE_RATE))
    assert chirps.starts.size == pytest.approx(marks / 2, abs=3 * np.sqrt(marks) / 2)
    assert np.all(chirps.starts % (11 * SAMPLE_RATE) == 0)
    assert np.all(chirps.kinds == 0)


def test_a_render_rejects_an_evolution_rate_outside_zero_to_one() -> None:
    """The evolution rate is a fraction."""
    with pytest.raises(ValueError, match="evolution_rate"):
        render_soundscape(
            duration_minutes=5.0,
            style=SoundscapeStyle.AMBIENT,
            mood=SoundscapeMood.CALM,
            evolution_rate=1.5,
        )


def test_output_size_counts_two_kilohertz_frames_of_four_bytes() -> None:
    """A 60-minute soundscape is 7.2 million frames of two 16-bit channels."""
    assert soundscape_wav_bytes(60.0) == 44 + 7_200_000 * 4
