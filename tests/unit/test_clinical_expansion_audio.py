# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical expansion audio renderer tests
"""Beats, phases, rhythm delivery, cues and block independence of clinical expansion renders.

Renders run at 2 kHz, above twice the highest partial, to stay fast. Sample-level
agreement with the in-memory renderers these replace is measured separately
(``docs/internal/reviews/avail01-20260913/evidence/expansion_parity.json``).
"""

from __future__ import annotations

from collections.abc import Callable, Iterator

import numpy as np
import numpy.typing as npt
import pytest

from fluctara.audio import block_render
from fluctara.audio.pcm_stream import PcmWavStream
from fluctara.expansion import clinical_expansion_audio as audio
from fluctara.expansion.clinical_expansion_audio import (
    PAIN_PROTOCOLS,
    AddictionType,
    PainProtocol,
    PainType,
    PsychedelicSubstance,
)

_RATE = 2_000


def _decode(stream: PcmWavStream) -> npt.NDArray[np.float64]:
    """Encode a stream and return its samples as a ``(frames, 2)`` array of codes."""
    body = b"".join(stream.iter_bytes())
    assert len(body) == stream.content_length == audio.wav_bytes(stream.frame_count)
    return np.frombuffer(body[44:], dtype="<i2").reshape(-1, 2).astype(np.float64)


def _peak_hz(signal: npt.NDArray[np.float64], low: float, high: float) -> float:
    """Return the frequency of the strongest spectral line between ``low`` and ``high``."""
    spectrum = np.abs(np.fft.rfft(signal * np.hanning(signal.size)))
    frequencies = np.fft.rfftfreq(signal.size, d=1.0 / _RATE)
    band = (frequencies >= low) & (frequencies <= high)
    return float(frequencies[band][int(np.argmax(spectrum[band]))])


def _assert_peak(samples: npt.NDArray[np.float64], peak: float) -> None:
    """The loudest sample of either channel is the render's peak and both ends are silent."""
    assert int(np.max(np.abs(samples))) == int(np.float32(peak) * 32767)
    assert np.all(samples[0] == 0) and np.all(samples[-1] == 0)


def _beat(t: npt.NDArray[np.float64], protocol: PainProtocol) -> npt.NDArray[np.float64]:
    """Return the instantaneous beat of a pain protocol, written out directly."""
    primary, secondary = protocol.primary, protocol.secondary
    if protocol.modulation == "alternating":
        return np.where((t % 240.0) < 120.0, primary, secondary)
    if protocol.modulation in {"pulsed", "wave"}:
        rate = 0.5 if protocol.modulation == "pulsed" else 1.0 / 60.0
        blend = (np.sin(2.0 * np.pi * rate * t) + 1.0) / 2.0
        return primary * blend + secondary * (1.0 - blend)
    if protocol.modulation == "bilateral":
        return np.full(t.size, secondary)
    return np.full(t.size, primary)


@pytest.mark.parametrize("pain_type", list(PainType))
def test_pain_beat_cycles_integrate_the_instantaneous_beat(pain_type: PainType) -> None:
    """The closed-form integral's slope equals the beat at every time, including switches."""
    protocol = PAIN_PROTOCOLS[pain_type]
    t = np.array([0.0, 30.0, 119.0, 121.0, 250.0, 359.0, 361.0, 1_000.0])
    step = 1e-4
    slope = (
        audio.pain_beat_cycles(t + step, protocol) - audio.pain_beat_cycles(t, protocol)
    ) / step
    assert slope == pytest.approx(_beat(t + step / 2.0, protocol), abs=1e-3)
    assert audio.pain_beat_cycles(np.array([0.0]), protocol)[0] == 0.0


def test_pain_management_alternates_the_right_ear_every_two_minutes() -> None:
    """Chronic pain puts 538 Hz in the right ear for two minutes, then 532 Hz."""
    samples = _decode(
        audio.render_pain_management(
            duration_minutes=4.0,
            pain_type=PainType.CHRONIC_GENERAL,
            intensity=4.0,
            sample_rate=_RATE,
        )
    )
    _assert_peak(samples, 0.32)
    first, second = slice(30 * _RATE, 110 * _RATE), slice(130 * _RATE, 210 * _RATE)
    assert _peak_hz(samples[first, 1], 530, 545) == pytest.approx(538.0, abs=0.05)
    assert _peak_hz(samples[second, 1], 530, 545) == pytest.approx(532.0, abs=0.05)
    assert _peak_hz(samples[first, 0], 500, 560) == pytest.approx(528.0, abs=0.05)


def test_phantom_pain_puts_the_secondary_beat_in_the_right_ear() -> None:
    """Phantom pain is bilateral: the right ear sits 12 Hz above the 528 Hz left ear."""
    samples = _decode(
        audio.render_pain_management(
            duration_minutes=1.0, pain_type=PainType.PHANTOM, intensity=10.0, sample_rate=_RATE
        )
    )
    middle = samples[35 * _RATE : 55 * _RATE, 1]
    assert _peak_hz(middle, 535, 560) == pytest.approx(540.0, abs=0.1)


def test_endorphin_release_is_a_four_and_a_half_hertz_binaural() -> None:
    """Left 200 Hz, right 204.5 Hz, with 40 Hz and 528 Hz in both."""
    samples = _decode(audio.render_endorphin_release(duration_minutes=0.5, sample_rate=_RATE))
    _assert_peak(samples, 0.32)
    assert _peak_hz(samples[:, 1], 190, 220) == pytest.approx(204.5, abs=0.05)
    assert _peak_hz(samples[:, 0], 20, 60) == pytest.approx(40.0, abs=0.05)


def test_session_phases_follow_their_shares_and_integration_takes_the_rest() -> None:
    """Shares round down, integration absorbs the remainder, tiny sessions stop early."""
    phases = audio.session_phases(1_000)
    assert [(phase.name, phase.start, phase.length) for phase in phases] == [
        ("onset", 0, 150),
        ("ascent", 150, 150),
        ("peak", 300, 300),
        ("plateau", 600, 200),
        ("descent", 800, 150),
        ("integration", 950, 50),
    ]
    assert [phase.name for phase in audio.session_phases(4)] == [
        "onset",
        "ascent",
        "peak",
        "plateau",
    ]


def _session(substance: PsychedelicSubstance, delivery: str) -> npt.NDArray[np.float64]:
    """Render a 0.02-hour session of ``substance`` with ``delivery``."""
    return _decode(
        audio.render_psychedelic_session(
            substance=substance, duration_hours=0.02, delivery=delivery, sample_rate=_RATE
        )
    )


def test_psychedelic_session_phases_sound_as_described() -> None:
    """Onset is 200 Hz, the peak 300 Hz, the plateau 280 Hz and integration 136.1 Hz."""
    samples = _session(PsychedelicSubstance.PSILOCYBIN, "amplitude_modulation")
    _assert_peak(samples, 0.30)
    phases = {phase.name: phase for phase in audio.session_phases(samples.shape[0])}
    expected = {"onset": 200.0, "peak": 300.0, "plateau": 280.0, "integration": 136.1}
    for name, frequency in expected.items():
        phase = phases[name]
        part = samples[phase.start + 200 : phase.start + phase.length - 200, 0]
        assert _peak_hz(part, 100, 400) == pytest.approx(frequency, abs=1.0), name
    integration = phases["integration"]
    tail = slice(integration.start, integration.start + integration.length)
    assert np.array_equal(samples[tail, 0], samples[tail, 1])


def test_binaural_psychedelic_integration_puts_the_rhythm_between_the_ears() -> None:
    """With binaural delivery the integration phase differs between the ears."""
    samples = _session(PsychedelicSubstance.KETAMINE, "binaural")
    integration = audio.session_phases(samples.shape[0])[-1]
    tail = slice(integration.start + 100, integration.start + integration.length - 100)
    assert _peak_hz(samples[tail, 1], 130, 150) == pytest.approx(143.93, abs=1.0)
    assert not np.array_equal(samples[tail, 0], samples[tail, 1])


@pytest.mark.parametrize(
    ("substance", "opposite"),
    [
        (PsychedelicSubstance.MDMA, False),
        (PsychedelicSubstance.AYAHUASCA, False),
        (PsychedelicSubstance.DMT, True),
        (PsychedelicSubstance.LSD, False),
    ],
)
def test_substance_styles_add_their_tone(substance: PsychedelicSubstance, opposite: bool) -> None:
    """Only the hyper-ambient shimmer separates the ears during the descent."""
    samples = _session(substance, "amplitude_modulation")
    descent = audio.session_phases(samples.shape[0])[4]
    part = slice(descent.start + 200, descent.start + descent.length - 10)
    difference = float(np.max(np.abs(samples[part, 0] - samples[part, 1])))
    assert (difference > 500.0) is opposite


def test_integration_render_carries_the_schumann_rhythm_on_each_ear() -> None:
    """Amplitude modulation keeps the 10 Hz binaural and adds 7.83 Hz sidebands."""
    samples = _decode(
        audio.render_psychedelic_integration(
            duration_minutes=0.5, delivery="amplitude_modulation", sample_rate=_RATE
        )
    )
    _assert_peak(samples, 0.28)
    assert _peak_hz(samples[:, 0], 140, 150) == pytest.approx(143.93, abs=0.05)
    assert _peak_hz(samples[:, 1], 150, 160) == pytest.approx(153.93, abs=0.05)


def test_binaural_integration_render_replaces_the_ten_hertz_beat() -> None:
    """Binaural delivery puts 136.1 Hz left and 143.93 Hz right."""
    samples = _decode(
        audio.render_psychedelic_integration(
            duration_minutes=0.5, delivery="binaural", sample_rate=_RATE
        )
    )
    assert _peak_hz(samples[:, 0], 120, 160) == pytest.approx(136.1, abs=0.05)
    assert _peak_hz(samples[:, 1], 120, 160) == pytest.approx(143.93, abs=0.05)


def test_craving_reduction_and_neuroplasticity_binaurals() -> None:
    """Opioid craving reduction is a 4 Hz binaural; neuroplasticity is 300 / 340 Hz."""
    craving = _decode(
        audio.render_craving_reduction(
            duration_minutes=0.5, addiction_type=AddictionType.OPIOIDS, sample_rate=_RATE
        )
    )
    _assert_peak(craving, 0.30)
    assert _peak_hz(craving[:, 1], 150, 250) == pytest.approx(204.0, abs=0.05)
    neuro = _decode(audio.render_neuroplasticity(duration_minutes=0.5, sample_rate=_RATE))
    assert _peak_hz(neuro[:, 1], 250, 400) == pytest.approx(340.0, abs=0.05)


def test_sine_running_sum_matches_an_explicit_sum() -> None:
    """The closed form equals ``cumsum(sin(ω j))``."""
    index = np.arange(50_000, dtype=np.int64)
    omega = 2.0 * np.pi * 0.3 / 44_100
    expected = np.cumsum(np.sin(omega * index))
    assert np.allclose(audio._sine_running_sum(index, omega), expected, rtol=1e-9, atol=1e-6)


def test_vagal_toning_pans_the_prosodic_tone_between_the_ears() -> None:
    """The ears sum to the tone; the 500 Hz harmonic is present; bad intensity is refused."""
    samples = _decode(
        audio.render_vagal_toning(duration_minutes=0.5, intensity="gentle", sample_rate=_RATE)
    )
    _assert_peak(samples, 0.28)
    assert _peak_hz(samples[:, 0] + samples[:, 1], 450, 550) == pytest.approx(500.0, abs=0.05)
    with pytest.raises(ValueError, match="intensity"):
        audio.render_vagal_toning(duration_minutes=1.0, intensity="strong")


def test_heartbeat_envelope_beats_once_a_second() -> None:
    """The envelope spans 2/3 to 1 and repeats every second."""
    t = np.linspace(0.0, 3.0, 3_001)
    for power in (2, 4):
        beat = audio.heartbeat(t, power)
        assert beat.min() == pytest.approx(2.0 / 3.0) and beat.max() == pytest.approx(1.0)
        assert np.allclose(beat[:1_000], beat[1_000:2_000])


def test_grounding_delivers_the_schumann_rhythm_on_100_hertz() -> None:
    """Amplitude modulation is mono with 107.83 Hz sidebands; binaural puts 107.83 Hz right."""
    mono = _decode(
        audio.render_grounding(
            duration_minutes=0.5, delivery="amplitude_modulation", sample_rate=_RATE
        )
    )
    _assert_peak(mono, 0.28)
    assert np.array_equal(mono[:, 0], mono[:, 1])
    assert _peak_hz(mono[:, 0], 104, 112) == pytest.approx(107.83, abs=0.05)
    assert _peak_hz(np.abs(mono[:, 0]), 0.5, 1.5) == pytest.approx(1.0, abs=0.05)
    binaural = _decode(
        audio.render_grounding(duration_minutes=0.5, delivery="binaural", sample_rate=_RATE)
    )
    assert _peak_hz(binaural[:, 1], 90, 120) == pytest.approx(107.83, abs=0.05)
    assert _peak_hz(binaural[:, 0], 90, 120) == pytest.approx(100.0, abs=0.05)


@pytest.mark.parametrize(
    ("state", "frequency"),
    [("overstimulated", 150.0), ("understimulated", 250.0), ("regulated", 200.0)],
)
def test_sensory_regulation_states(state: str, frequency: float) -> None:
    """Each state has its tone; the understimulated tone is silent half the time."""
    samples = _decode(
        audio.render_sensory_regulation(state=state, duration_minutes=0.5, sample_rate=_RATE)
    )
    _assert_peak(samples, 0.25)
    assert np.array_equal(samples[:, 0], samples[:, 1])
    assert _peak_hz(samples[:, 0], 100, 300) == pytest.approx(frequency, abs=0.05)
    silent = float(np.mean(samples[_RATE : 29 * _RATE, 0] == 0))
    assert (silent > 0.45) is (state == "understimulated")


def test_social_anxiety_support_is_a_ten_hertz_binaural() -> None:
    """Left 200 Hz, right 210 Hz."""
    samples = _decode(audio.render_social_anxiety_support(duration_minutes=0.5, sample_rate=_RATE))
    _assert_peak(samples, 0.25)
    assert _peak_hz(samples[:, 1], 190, 220) == pytest.approx(210.0, abs=0.05)


@pytest.mark.parametrize(
    ("cue_type", "frequency"), [("metronome", 600.0), ("drum", 90.0), ("tone", 440.0)]
)
def test_gait_entrainment_places_its_cue_at_the_cadence(cue_type: str, frequency: float) -> None:
    """Cues start every 60 / cadence seconds and carry the cue type's frequency."""
    cue = audio.gait_cue(cue_type, _RATE)
    assert cue.size == 100
    spectrum = np.abs(np.fft.rfft(cue, 8_192))
    assert np.fft.rfftfreq(8_192, d=1.0 / _RATE)[int(np.argmax(spectrum))] == pytest.approx(
        frequency, abs=10.0
    )
    samples = _decode(
        audio.render_gait_entrainment(
            duration_minutes=0.2, cadence=120, cue_type=cue_type, sample_rate=_RATE
        )
    )
    _assert_peak(samples, 0.50)
    for beat in range(1, 11):
        start = beat * 1_000
        assert np.any(samples[start : start + 100, 0] != 0)
        assert not np.any(samples[start + 100 : start + 1_000, 0])


def test_gait_cue_refuses_an_unknown_type() -> None:
    """Only metronome, drum and tone cues exist."""
    with pytest.raises(ValueError, match="cue_type"):
        audio.gait_cue("clap", _RATE)


def test_adaptive_gait_spacing_follows_the_moving_cadence() -> None:
    """From 60 to 120 steps per minute the gaps shrink from one second towards half a second."""
    starts = audio.adaptive_gait_starts(60 * _RATE, 60, 120, 100, _RATE)
    gaps = np.diff(starts)
    assert gaps[0] == _RATE
    assert np.all(np.diff(gaps) <= 0)
    assert 1_000 <= gaps[-1] < 1_030
    samples = _decode(
        audio.render_adaptive_gait(
            duration_minutes=0.2, starting_cadence=60, target_cadence=120, sample_rate=_RATE
        )
    )
    _assert_peak(samples, 0.50)


RenderCall = Callable[[], PcmWavStream]


@pytest.mark.parametrize(
    "render",
    [
        lambda: audio.render_psychedelic_session(
            substance=PsychedelicSubstance.PSILOCYBIN,
            duration_hours=0.005,
            delivery="binaural",
            sample_rate=_RATE,
        ),
        lambda: audio.render_craving_reduction(
            duration_minutes=0.2, addiction_type=AddictionType.CANNABIS, sample_rate=_RATE
        ),
        lambda: audio.render_vagal_toning(
            duration_minutes=0.2, intensity="moderate", sample_rate=_RATE
        ),
        lambda: audio.render_adaptive_gait(
            duration_minutes=0.2, starting_cadence=50, target_cadence=140, sample_rate=_RATE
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


def test_renders_refuse_a_sample_rate_that_cannot_carry_900_hertz() -> None:
    """The highest partial must lie below Nyquist."""
    with pytest.raises(ValueError, match="1800"):
        audio.render_neuroplasticity(duration_minutes=1.0, sample_rate=1_800)


def test_frames_sizes_and_seed() -> None:
    """The longest session fits a WAV header; seeds are 64-bit request digests."""
    assert audio.frames_for_hours(audio.MAX_PSYCHEDELIC_HOURS) == 1_071_630_000
    assert audio.wav_bytes(audio.frames_for_hours(audio.MAX_PSYCHEDELIC_HOURS)) <= 0xFFFF_FFFF
    assert audio.frames_for_minutes(1.0, 1_000) == 60_000
    assert audio.expansion_seed("craving", "alcohol", 15.0) != audio.expansion_seed(
        "craving", "alcohol", 15
    )
    assert 0 <= audio.expansion_seed("x") < 2**64
