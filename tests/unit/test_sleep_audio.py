# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Advanced sleep audio renderer tests
"""Formats, phases, timelines and block independence of the advanced sleep renderers.

Renders use low sample rates to stay fast; every partial stays below their Nyquist
frequency. Sample-level agreement with the in-memory renderers these replace is
measured separately (``docs/internal/reviews/avail01-20260913/evidence/``).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

import numpy as np
import numpy.typing as npt
import pytest

from fluctara.audio import block_render
from fluctara.audio.pcm_stream import PcmWavStream
from fluctara.audio.stateful_dsp import BrownNoiseStream, PinkNoiseStream
from fluctara.sleep import sleep_audio
from fluctara.sleep.sleep_audio import (
    STAGE_SOUNDS,
    PowerNapTimeline,
    SleepStage,
    WakeBackToBedTimeline,
    frames_for_hours,
    frames_for_minutes,
    render_core_sleep,
    render_power_nap,
    render_reality_check,
    render_rem_enhancement,
    render_sleep_induction,
    render_wake_back_to_bed,
    sleep_seed,
    wav_bytes,
)

_RATE = 2_000


def _decode(stream: PcmWavStream) -> npt.NDArray[np.float64]:
    """Encode a stream and return its samples as a ``(frames, 2)`` array of codes."""
    body = b"".join(stream.iter_bytes())
    assert len(body) == stream.content_length == wav_bytes(stream.frame_count)
    return np.frombuffer(body[44:], dtype="<i2").reshape(-1, 2).astype(np.float64)


def _peak_hz(signal: npt.NDArray[np.float64], rate: int, low: float, high: float) -> float:
    """Return the frequency of the strongest spectral line between ``low`` and ``high``."""
    spectrum = np.abs(np.fft.rfft(signal * np.hanning(signal.size)))
    frequencies = np.fft.rfftfreq(signal.size, d=1.0 / rate)
    band = (frequencies >= low) & (frequencies <= high)
    return float(frequencies[band][int(np.argmax(spectrum[band]))])


def _assert_linked_peak(samples: npt.NDArray[np.float64], peak: float) -> None:
    """The loudest sample of either channel sits at the render's peak, both ends silent."""
    assert int(np.max(np.abs(samples))) == int(np.float32(peak) * 32767)
    assert np.all(samples[0] == 0) and np.all(samples[-1] == 0)


@pytest.mark.parametrize("count", [1, 2, 7, 1_000])
def test_linear_sum_is_the_running_sum_of_linspace(count: int) -> None:
    """The closed form equals ``cumsum(linspace)`` at every index."""
    index = np.arange(count, dtype=np.int64)
    expected = np.cumsum(np.linspace(200.0, 150.0, count))
    assert np.allclose(sleep_audio._linear_sum(index, 200.0, 150.0, count), expected, rtol=1e-13)


def test_induction_glides_carrier_and_beat_from_start_to_end_stage() -> None:
    """Left starts near the wake carrier and ends near N3's; right stays a beat above."""
    rate = 1_000
    stream = render_sleep_induction(
        duration_minutes=10.0,
        start_stage=SleepStage.WAKE,
        end_stage=SleepStage.N3,
        sample_rate=rate,
    )
    samples = _decode(stream)
    assert samples.shape == (600 * rate, 2)
    _assert_linked_peak(samples, 0.32)
    for centre in (52, 548):
        window = slice((centre - 2) * rate, (centre + 2) * rate)
        carrier = 200.0 - 100.0 * centre / 600
        beat = 10.0 - 8.0 * centre / 600
        assert _peak_hz(samples[window, 0], rate, 90, 250) == pytest.approx(carrier, abs=0.5)
        assert _peak_hz(samples[window, 1], rate, 90, 250) == pytest.approx(carrier + beat, abs=0.5)


def test_stage_sounds_choose_pink_or_brown_noise() -> None:
    """Deep stages get brown noise; wake, N1 and REM get pink."""
    brown = {stage for stage, sound in STAGE_SOUNDS.items() if sound.noise is BrownNoiseStream}
    pink = {stage for stage, sound in STAGE_SOUNDS.items() if sound.noise is PinkNoiseStream}
    assert brown == {SleepStage.N2, SleepStage.N3}
    assert pink == {SleepStage.WAKE, SleepStage.N1, SleepStage.REM}


def test_rem_enhancement_is_a_six_hertz_binaural_with_forty_hertz_bursts() -> None:
    """200 Hz left, 206 Hz right, and a 40 Hz component common to both ears."""
    samples = _decode(render_rem_enhancement(duration_minutes=0.5, sample_rate=_RATE))
    _assert_linked_peak(samples, 0.30)
    assert _peak_hz(samples[:, 0], _RATE, 150, 250) == pytest.approx(200.0, abs=0.1)
    assert _peak_hz(samples[:, 1], _RATE, 150, 250) == pytest.approx(206.0, abs=0.1)
    assert _peak_hz(samples[:, 0], _RATE, 20, 60) == pytest.approx(40.0, abs=0.1)


def test_wake_back_to_bed_timeline_overlaps_the_phases_by_thirty_seconds() -> None:
    """The render lasts both phases minus the transition they share."""
    timeline = WakeBackToBedTimeline.of(15, 30, 1_000)
    assert (timeline.wake, timeline.back, timeline.transition) == (900_000, 1_800_000, 30_000)
    assert timeline.frames == 2_670_000


def test_gliding_phase_integrates_the_rhythm_frequency() -> None:
    """The phase's slope is 10 Hz before, 6 Hz after and midway at the middle of the glide."""
    t = np.array([1.0, 1.001, 11.0, 11.001, 21.0, 21.001])
    phase = sleep_audio._gliding_phase(t, 10.0, 2.0, 10.0, 6.0)
    slopes = np.diff(phase)[::2] / 0.001 / (2.0 * np.pi)
    assert slopes == pytest.approx([10.0, 8.0, 6.0], abs=0.01)


def test_amplitude_modulated_wake_back_to_bed_is_mono_with_rhythm_sidebands() -> None:
    """Awake the 200 Hz carrier has 10 Hz sidebands; on return 6 Hz sidebands."""
    samples = _decode(
        render_wake_back_to_bed(
            wake_minutes=1, return_minutes=1, delivery="amplitude_modulation", sample_rate=_RATE
        )
    )
    assert samples.shape == (90 * _RATE, 2)
    assert np.array_equal(samples[:, 0], samples[:, 1])
    _assert_linked_peak(samples, 0.30)
    awake, back = samples[2 * _RATE : 28 * _RATE, 0], samples[62 * _RATE : 88 * _RATE, 0]
    assert _peak_hz(awake, _RATE, 205, 220) == pytest.approx(210.0, abs=0.1)
    assert _peak_hz(back, _RATE, 203, 220) == pytest.approx(206.0, abs=0.1)


def test_binaural_wake_back_to_bed_puts_the_rhythm_between_the_ears() -> None:
    """Left keeps 200 Hz; right is 210 Hz awake and 206 Hz on return."""
    samples = _decode(
        render_wake_back_to_bed(
            wake_minutes=1, return_minutes=1, delivery="binaural", sample_rate=_RATE
        )
    )
    awake, back = slice(2 * _RATE, 28 * _RATE), slice(62 * _RATE, 88 * _RATE)
    assert _peak_hz(samples[awake, 0], _RATE, 150, 250) == pytest.approx(200.0, abs=0.1)
    assert _peak_hz(samples[awake, 1], _RATE, 150, 250) == pytest.approx(210.0, abs=0.1)
    assert _peak_hz(samples[back, 1], _RATE, 150, 250) == pytest.approx(206.0, abs=0.1)
    assert _peak_hz(np.abs(samples[back, 0]), _RATE, 30, 50) == pytest.approx(40.0, abs=0.1)


def test_wake_back_to_bed_rejects_an_unknown_delivery() -> None:
    """Delivery is validated by the rhythm delivery module before rendering."""
    with pytest.raises(ValueError, match="delivery"):
        render_wake_back_to_bed(wake_minutes=1, return_minutes=1, delivery="mono")


@pytest.mark.parametrize(("descent", "plateau", "arousal"), [(5, 10, 6), (1, 3, 1)])
def test_power_nap_beat_sum_and_volume_follow_the_three_phases(
    descent: int, plateau: int, arousal: int
) -> None:
    """The closed forms equal running sums and levels built phase by phase."""
    timeline = PowerNapTimeline(descent, plateau, arousal)
    beat = np.concatenate(
        (np.linspace(10.0, 4.0, descent), np.full(plateau, 4.0), np.linspace(4.0, 12.0, arousal))
    )
    volume = np.concatenate(
        (np.linspace(0.1, 0.3, descent), np.full(plateau, 0.3), np.linspace(0.3, 0.5, arousal))
    )
    index = np.arange(timeline.frames, dtype=np.int64)
    assert np.allclose(timeline.beat_sum(index), np.cumsum(beat), rtol=1e-13)
    assert np.allclose(timeline.volume(index), volume, rtol=1e-13)


def test_power_nap_splits_whole_minutes_into_quarter_half_and_quarter() -> None:
    """Ten minutes at 1 kHz is 150 s of descent, 300 s of plateau and 150 s of arousal."""
    timeline = PowerNapTimeline.of(10, 1_000)
    assert (timeline.descent, timeline.plateau, timeline.arousal) == (150_000, 300_000, 150_000)


def test_power_nap_beat_descends_holds_and_rises() -> None:
    """Right minus left phase advances at 10→4 Hz, 4 Hz, then 4→12 Hz."""
    samples = _decode(render_power_nap(duration_minutes=1, sample_rate=_RATE))
    _assert_linked_peak(samples, 0.30)
    plateau = slice(20 * _RATE, 40 * _RATE)
    assert _peak_hz(samples[plateau, 1], _RATE, 150, 250) == pytest.approx(204.0, abs=0.1)
    assert _peak_hz(samples[plateau, 0], _RATE, 150, 250) == pytest.approx(200.0, abs=0.1)
    ending = slice(int(57.5 * _RATE), int(59.5 * _RATE))
    assert _peak_hz(samples[ending, 1], _RATE, 150, 250) == pytest.approx(211.2, abs=0.6)


def test_core_sleep_beat_sum_repeats_the_ninety_minute_cycle() -> None:
    """At 1 Hz sampling the closed form equals the running sum of two explicit cycles."""
    pattern = np.concatenate(
        [np.full(seconds, beat) for seconds, beat in sleep_audio._CORE_SLEEP_CYCLE]
    )
    index = np.arange(2 * pattern.size + 700, dtype=np.int64)
    explicit = np.cumsum(np.resize(pattern, index.size))
    assert np.allclose(sleep_audio._core_sleep_beat_sum(index, 1), explicit, rtol=1e-13)


def test_core_sleep_is_a_150_hertz_binaural_starting_at_six_hertz() -> None:
    """The first five minutes put 156 Hz in the right ear."""
    samples = _decode(render_core_sleep(duration_hours=0.05, sample_rate=_RATE))
    _assert_linked_peak(samples, 0.28)
    assert _peak_hz(samples[: 120 * _RATE, 0], _RATE, 100, 200) == pytest.approx(150.0, abs=0.1)
    assert _peak_hz(samples[: 120 * _RATE, 1], _RATE, 100, 200) == pytest.approx(156.0, abs=0.1)


def test_reality_cue_sweeps_linearly_from_200_to_400_hertz() -> None:
    """The left cue's phase slope rises from 200 Hz to 400 Hz; the right is 10 Hz above."""
    cues = sleep_audio._reality_cues(20 * _RATE, 0.1, _RATE)
    assert cues.starts.tolist() == [0, 12_000, 24_000]
    left, right = cues.waveforms[0]
    t = np.arange(left.size) / _RATE
    top = t[-1]
    phase = 2.0 * np.pi * (200.0 * t + 100.0 * t**2 / top)
    envelope = np.sin(np.pi * t / top) ** 2 * 0.1
    assert np.allclose(left, np.sin(phase) * envelope)
    assert np.allclose(right, np.sin(phase + 2.0 * np.pi * 10.0 * t) * envelope)
    assert np.gradient(phase, t)[[1, -2]] / (2.0 * np.pi) == pytest.approx([200.0, 400.0], abs=0.2)


def test_reality_check_is_quiet_noise_with_cues_at_each_interval() -> None:
    """Noise is identical in both ears between cues; each cue is louder than the bed."""
    samples = _decode(
        render_reality_check(interval_minutes=0.5, duration_hours=0.025, sample_rate=_RATE)
    )
    _assert_linked_peak(samples, 0.25)
    between = slice(10 * _RATE, 25 * _RATE)
    assert np.array_equal(samples[between, 0], samples[between, 1])
    cue = slice(31 * _RATE, 32 * _RATE)
    assert np.max(np.abs(samples[cue, 0])) > 3 * np.max(np.abs(samples[between, 0]))


def test_reality_check_rejects_a_non_positive_interval() -> None:
    """Cues need a positive interval."""
    with pytest.raises(ValueError, match="interval_minutes"):
        render_reality_check(interval_minutes=0.0, duration_hours=0.1)


def test_renders_refuse_a_sample_rate_that_cannot_carry_410_hertz() -> None:
    """The highest partial must lie below Nyquist."""
    with pytest.raises(ValueError, match="820"):
        render_rem_enhancement(duration_minutes=1.0, sample_rate=820)


RenderCall = Callable[[], PcmWavStream]


@pytest.mark.parametrize(
    "render",
    [
        lambda: render_sleep_induction(
            duration_minutes=0.2,
            start_stage=SleepStage.N1,
            end_stage=SleepStage.N2,
            sample_rate=_RATE,
        ),
        lambda: render_reality_check(
            interval_minutes=0.05, duration_hours=0.004, sample_rate=_RATE
        ),
        lambda: render_power_nap(duration_minutes=1, sample_rate=_RATE),
        lambda: render_wake_back_to_bed(
            wake_minutes=1, return_minutes=1, delivery="binaural", sample_rate=_RATE
        ),
        lambda: render_core_sleep(duration_hours=0.004, sample_rate=_RATE),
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

    monkeypatch.setattr(sleep_audio, "block_ranges", small_blocks)
    assert b"".join(render().iter_bytes()) == whole


def test_frame_counts_and_sizes() -> None:
    """Minutes and hours convert to frames like the renders; WAV size adds a 44-byte header."""
    assert frames_for_minutes(405) == 1_071_630_000
    assert wav_bytes(frames_for_minutes(405)) <= 0xFFFF_FFFF
    assert frames_for_hours(0.5, 1_000) == 1_800_000
    assert wav_bytes(10) == 84


def test_seed_is_a_64_bit_digest_of_its_parts() -> None:
    """Equal parts give equal seeds; any change gives another seed."""
    assert sleep_seed("reality_check", 30.0, 6.0) == sleep_seed("reality_check", 30.0, 6.0)
    assert sleep_seed("reality_check", 30.0, 6.0) != sleep_seed("reality_check", 30, 6.0)
    assert 0 <= sleep_seed("x") < 2**64
