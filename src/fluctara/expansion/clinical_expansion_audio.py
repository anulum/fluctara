# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical expansion audio renderers
"""Block renderers for the ``/api/v3/clinical-expansion`` audio routes.

Every render is a 16-bit stereo WAV (44.1 kHz by default) whose memory does not grow
with its duration: blocks are computed from their sample indices with closed-form
phases, and noise and filters continue from block to block. Both channels share one
scale, so the loudest sample of either equals the render's peak; fades are linear.
``t`` is the time of a sample in seconds, ``Σ`` a running sum over samples up to and
including the current one divided by the sample rate, and ``vol`` a linear volume ramp
over the render or phase.

* **Pain management** plays 528 Hz in the left ear and ``528 Hz + beat`` in the right,
  both at ``max(0.07, 0.4 − intensity / 30)``, plus 396, 528 and 639 Hz at 0.05 in both.
  The beat follows the pain type: alternating two minutes each of its primary and
  secondary frequency, a 0.5 Hz (pulsed) or 1/60 Hz (wave) blend between them, the
  primary alone (continuous, gentle) or the secondary alone (bilateral). The right
  ear's phase is ``2π(528 t + ∫beat)``. Fade ``min(max(5 intensity, 1), 30)`` s,
  peak 0.32.
* **Endorphin release** is a 4.5 Hz binaural (200 / 204.5 Hz, volume 0.3→0.4) with 40 Hz
  and 528 Hz at 0.1 in both ears. Fade ``min(3 s, duration / 8)``, peak 0.32.
* **Psychedelic session** runs onset (15 %), ascent (15 %), peak (30 %), plateau (20 %),
  descent (15 %) and integration (the rest): 200 Hz rising from silence to 0.2 under a
  heartbeat; a 200→300 Hz glide (0.2→0.35) with a 180 Hz shimmer swelling at 0.5 Hz in
  opposite phase between the ears; 300 Hz at 0.4 with harmonics at 1.5, 2, 2.5 and 3 ×
  (0.1 / n) panning at 0.05 Hz; 280 Hz (0.4→0.35) undulating ±10 % at 0.1 Hz in opposite
  directions; a 280→200 Hz glide (0.35→0.2); 136.1 Hz (0.2→0.1) carrying the 7.83 Hz
  Schumann rhythm. The substance adds a 90 Hz (0.03) or 64 Hz (0.04) tone, or a 220 Hz
  shimmer (0.02) in opposite phase, and every channel is lowpassed at the substance's
  frequency ceiling (Q 0.707). Fade ``min(10 s, duration / 20)``, peak 0.30.
* **Psychedelic integration** carries the 7.83 Hz rhythm on 136.1 Hz (left) and
  146.1 Hz (right), volume 0.12→0.08; with binaural delivery the right ear is
  ``136.1 Hz + 7.83 Hz`` instead, so the rhythm is the difference between the ears.
  Fade ``min(3 s, duration / 8)``, peak 0.28.
* **Craving reduction** is a binaural at the addiction's craving frequency on 200 Hz,
  ears at ``0.3 (0.5 ± 0.2 sin 2π0.1t)``, with the compiled engine's pink noise at 0.1.
  **Neuroplasticity** is a 40 Hz binaural (300 / 340 Hz) at 0.3 pulsing at 1 Hz.
  Fade ``min(2 s, duration / 10)``, peak 0.30.
* **Vagal toning** is a tone gliding ``250 + 50 sin 2π0.3t`` Hz (0.2 gentle, 0.3
  moderate) with 500 Hz (0.1) and 900 Hz (0.05), panned between the ears at 1 Hz.
  Fade ``min(3 s, duration / 10)``, peak 0.28.
* **Grounding** carries the 7.83 Hz rhythm on 100 Hz under a heartbeat. Fade
  ``min(2 s, duration / 10)``, peak 0.28.
* **Sensory regulation** is 150 Hz swelling at 0.05 Hz (overstimulated), 250 Hz gated on
  and off at 2 Hz (understimulated) or a steady 200 Hz, the same in both ears.
  **Social anxiety support** is a 10 Hz binaural (200 / 210 Hz). Fade
  ``min(2 s, duration / 10)``, peak 0.25.
* **Gait entrainment** repeats a 50 ms cue at the cadence: a 600 Hz click decaying
  ``exp(−5x)`` (metronome), 90 Hz plus 180 Hz at half level decaying ``exp(−3x)``
  (drum) or 440 Hz fading linearly (tone). **Adaptive gait** moves the cadence linearly
  from the starting to the target cadence with a 500 Hz metronome cue. Fade
  ``min(1 s, duration / 20)``, peak 0.50.

A 7.83 Hz Schumann rhythm is delivered by :mod:`fluctara.audio.rhythm_delivery`:
amplitude modulation (default) makes it the carrier's loudness, binaural delivery the
frequency difference between the ears. A heartbeat is a loudness envelope
``2/3 + sin⁴(πt) / 3`` (grounding) or ``2/3 + sin²(πt) / 3`` (onset), one beat per
second. Every partial lies at or below 900 Hz, so a render needs a sample rate above
1.8 kHz.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from enum import StrEnum

import numpy as np

from fluctara.audio.block_render import (
    SampleIndex,
    ScheduledWaveforms,
    Signal,
    block_ranges,
    fade_gain,
    frame_count,
    linear_running_sum,
    sample_indices,
)
from fluctara.audio.pcm_stream import PcmWavStream
from fluctara.audio.rhythm_delivery import deliver, delivery_channels
from fluctara.audio.stateful_dsp import BiquadLowpass, PinkNoiseStream

SAMPLE_RATE = 44_100
#: Longest psychedelic session: a longer 44.1 kHz stereo 16-bit file exceeds the 4 GiB WAV limit.
MAX_PSYCHEDELIC_HOURS = 6.75
HIGHEST_PARTIAL_HZ = 900.0
SCHUMANN_HZ = 7.83
HEARTBEAT_DEPTH = 1.0 / 3.0
_TAU = 2.0 * np.pi
_WAV_HEADER_BYTES = 44
_BYTES_PER_FRAME = 4
_PAIN_CARRIER_HZ = 528.0
_PAIN_HARMONICS_HZ = (396.0, 528.0, 639.0)
_ALTERNATION_SECONDS = 120.0


class PainType(StrEnum):
    """Pain the gate-control render is shaped for."""

    CHRONIC_GENERAL = "chronic_general"
    NEUROPATHIC = "neuropathic"
    INFLAMMATORY = "inflammatory"
    FIBROMYALGIA = "fibromyalgia"
    MIGRAINE = "migraine"
    ACUTE = "acute"
    PHANTOM = "phantom"
    CANCER = "cancer"


class PsychedelicSubstance(StrEnum):
    """Substance whose session profile shapes the psychedelic soundscape."""

    PSILOCYBIN = "psilocybin"
    MDMA = "mdma"
    LSD = "lsd"
    KETAMINE = "ketamine"
    AYAHUASCA = "ayahuasca"
    DMT = "dmt"


class AddictionType(StrEnum):
    """Addiction whose craving frequency the craving-reduction binaural uses."""

    ALCOHOL = "alcohol"
    OPIOIDS = "opioids"
    STIMULANTS = "stimulants"
    NICOTINE = "nicotine"
    CANNABIS = "cannabis"
    BEHAVIORAL = "behavioral"


@dataclass(frozen=True)
class PainProtocol:
    """Primary and secondary beat in hertz and how the beat moves between them."""

    primary: float
    secondary: float
    modulation: str


PAIN_PROTOCOLS: dict[PainType, PainProtocol] = {
    PainType.CHRONIC_GENERAL: PainProtocol(10.0, 4.0, "alternating"),
    PainType.NEUROPATHIC: PainProtocol(40.0, 10.0, "pulsed"),
    PainType.INFLAMMATORY: PainProtocol(7.83, 10.5, "continuous"),
    PainType.FIBROMYALGIA: PainProtocol(10.0, 2.0, "wave"),
    PainType.MIGRAINE: PainProtocol(10.0, 0.5, "gentle"),
    PainType.ACUTE: PainProtocol(12.0, 8.0, "continuous"),
    PainType.PHANTOM: PainProtocol(40.0, 12.0, "bilateral"),
    PainType.CANCER: PainProtocol(8.0, 4.0, "wave"),
}


@dataclass(frozen=True)
class SubstanceSound:
    """Session style and lowpass ceiling in hertz of a psychedelic substance."""

    style: str
    frequency_ceiling: float


SUBSTANCE_SOUNDS: dict[PsychedelicSubstance, SubstanceSound] = {
    PsychedelicSubstance.PSILOCYBIN: SubstanceSound("orchestral_ambient", 800.0),
    PsychedelicSubstance.MDMA: SubstanceSound("warm_electronic", 900.0),
    PsychedelicSubstance.KETAMINE: SubstanceSound("deep_ambient", 650.0),
    PsychedelicSubstance.LSD: SubstanceSound("progressive_ambient", 1000.0),
    PsychedelicSubstance.AYAHUASCA: SubstanceSound("ceremonial_icaros", 800.0),
    PsychedelicSubstance.DMT: SubstanceSound("hyper_ambient", 1200.0),
}

CRAVING_FREQUENCIES_HZ: dict[AddictionType, float] = {
    AddictionType.ALCOHOL: 10.0,
    AddictionType.OPIOIDS: 4.0,
    AddictionType.STIMULANTS: 10.0,
    AddictionType.NICOTINE: 10.0,
    AddictionType.CANNABIS: 8.0,
    AddictionType.BEHAVIORAL: 9.0,
}

#: Share of a psychedelic session per phase, in order; integration takes the rest.
SESSION_PHASES = (
    ("onset", 0.15),
    ("ascent", 0.15),
    ("peak", 0.30),
    ("plateau", 0.20),
    ("descent", 0.15),
    ("integration", 0.05),
)

Blocks = Callable[[], Iterator[Signal]]


def expansion_seed(*parts: object) -> int:
    """Return the noise seed of a render named by ``parts``."""
    text = "::".join(str(part) for part in parts)
    return int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:8], "big")


def wav_bytes(frames: int) -> int:
    """Return the size in bytes of a 16-bit stereo WAV of ``frames`` frames."""
    return _WAV_HEADER_BYTES + frames * _BYTES_PER_FRAME


def frames_for_minutes(duration_minutes: float, sample_rate: int = SAMPLE_RATE) -> int:
    """Return the frames of a render lasting ``duration_minutes``."""
    return frame_count(duration_minutes * 60.0, sample_rate)


def frames_for_hours(duration_hours: float, sample_rate: int = SAMPLE_RATE) -> int:
    """Return the frames of a render lasting ``duration_hours``."""
    return frame_count(duration_hours * 3600.0, sample_rate)


def _check_rate(sample_rate: int) -> None:
    """Refuse a sample rate whose Nyquist frequency does not exceed every partial."""
    if sample_rate <= 2.0 * HIGHEST_PARTIAL_HZ:
        raise ValueError(f"sample_rate must exceed {2.0 * HIGHEST_PARTIAL_HZ:g} Hz")


def _ramp(sample_rate: int, seconds: float) -> int:
    """Return a fade length in samples, at least one."""
    return max(1, int(sample_rate * seconds))


def _measure(
    blocks: Blocks, *, frames: int, channels: int, peak: float, sample_rate: int
) -> PcmWavStream:
    """Measure a render whose channels share one scale."""
    return PcmWavStream.measure(
        sample_rate=sample_rate,
        frame_count=frames,
        channels=channels,
        peak=peak,
        blocks=blocks,
        linked=True,
    )


def _tone(frequency: float, t: Signal) -> Signal:
    """Return a unit sine at ``frequency`` hertz."""
    return np.sin(_TAU * frequency * t)


def _ramp_over(index: SampleIndex, first: float, last: float, count: int) -> Signal:
    """Return ``numpy.linspace(first, last, count)`` at each index."""
    return first + (last - first) * index / max(count - 1, 1)


def heartbeat(t: Signal, power: int) -> Signal:
    """Return the heartbeat loudness envelope ``2/3 + sin^power(πt) / 3``, one beat per second."""
    pulse: Signal = np.sin(np.pi * t) ** power
    return (1.0 - HEARTBEAT_DEPTH) + HEARTBEAT_DEPTH * pulse


def _blend_integral(t: Signal, rate: float, first: float, second: float) -> Signal:
    """Return ``∫ second + (first − second)(1 + sin 2πrτ)/2 dτ`` from 0 to ``t``."""
    swell = t / 2.0 + (1.0 - np.cos(_TAU * rate * t)) / (2.0 * _TAU * rate)
    return second * t + (first - second) * swell


def pain_beat_cycles(t: Signal, protocol: PainProtocol) -> Signal:
    """Return ``∫beat`` in cycles from the start of a pain render to each time."""
    primary, secondary = protocol.primary, protocol.secondary
    if protocol.modulation == "alternating":
        period = 2.0 * _ALTERNATION_SECONDS
        whole = np.floor(t / period)
        within = t - whole * period
        first = np.minimum(within, _ALTERNATION_SECONDS)
        second = np.maximum(within - _ALTERNATION_SECONDS, 0.0)
        return (
            whole * _ALTERNATION_SECONDS * (primary + secondary)
            + primary * first
            + secondary * second
        )
    if protocol.modulation == "pulsed":
        return _blend_integral(t, 0.5, primary, secondary)
    if protocol.modulation == "wave":
        return _blend_integral(t, 1.0 / 60.0, primary, secondary)
    if protocol.modulation == "bilateral":
        return secondary * t
    return primary * t


def render_pain_management(
    *,
    duration_minutes: float,
    pain_type: PainType,
    intensity: float,
    sample_rate: int = SAMPLE_RATE,
) -> PcmWavStream:
    """Render the gate-control binaural for ``pain_type``."""
    _check_rate(sample_rate)
    frames = frames_for_minutes(duration_minutes, sample_rate)
    protocol = PAIN_PROTOCOLS[pain_type]
    volume = max(0.07, 0.4 - intensity / 30.0)
    ramp = _ramp(sample_rate, min(max(intensity * 5.0, 1.0), 30.0))

    def blocks() -> Iterator[Signal]:
        """Yield both ears of the gate-control binaural."""
        for start, stop in block_ranges(frames):
            t = sample_indices(start, stop) / sample_rate
            harmonics = sum(_tone(frequency, t) * 0.05 for frequency in _PAIN_HARMONICS_HZ)
            carrier = _TAU * _PAIN_CARRIER_HZ * t
            beat = _TAU * pain_beat_cycles(t, protocol)
            gain = fade_gain(start, stop, frames, ramp)
            yield np.stack(
                (
                    (np.sin(carrier) * volume + harmonics) * gain,
                    (np.sin(carrier + beat) * volume + harmonics) * gain,
                )
            )

    return _measure(blocks, frames=frames, channels=2, peak=0.32, sample_rate=sample_rate)


def render_endorphin_release(
    *, duration_minutes: float, sample_rate: int = SAMPLE_RATE
) -> PcmWavStream:
    """Render the 4.5 Hz binaural with 40 Hz and 528 Hz beds."""
    _check_rate(sample_rate)
    frames = frames_for_minutes(duration_minutes, sample_rate)
    ramp = _ramp(sample_rate, min(3.0, duration_minutes * 60.0 / 8.0))

    def blocks() -> Iterator[Signal]:
        """Yield both ears of the endorphin binaural."""
        for start, stop in block_ranges(frames):
            index = sample_indices(start, stop)
            t = index / sample_rate
            volume = _ramp_over(index, 0.3, 0.4, frames)
            bed = _tone(40.0, t) * 0.1 + _tone(528.0, t) * 0.1
            gain = fade_gain(start, stop, frames, ramp)
            yield np.stack(
                (
                    (_tone(200.0, t) * volume + bed) * gain,
                    (_tone(204.5, t) * volume + bed) * gain,
                )
            )

    return _measure(blocks, frames=frames, channels=2, peak=0.32, sample_rate=sample_rate)


@dataclass(frozen=True)
class SessionPhase:
    """A psychedelic session phase and the samples it covers."""

    name: str
    start: int
    length: int


def session_phases(frames: int) -> tuple[SessionPhase, ...]:
    """Split a session of ``frames`` samples into its phases."""
    phases: list[SessionPhase] = []
    current = 0
    for name, share in SESSION_PHASES:
        remaining = frames - current
        if remaining <= 0:
            break
        length = remaining if name == "integration" else max(1, min(int(frames * share), remaining))
        phases.append(SessionPhase(name, current, length))
        current += length
    return tuple(phases)


def _phase_sound(
    phase: SessionPhase, index: SampleIndex, sample_rate: int, delivery: str
) -> Signal:
    """Return ``(2, frames)`` samples of one session phase before style and filtering."""
    t = index / sample_rate
    local = index - phase.start
    if phase.name == "onset":
        mono = _tone(200.0, t) * _ramp_over(local, 0.0, 0.2, phase.length) * heartbeat(t, 2)
        return np.stack((mono, mono))
    if phase.name == "ascent":
        glide = _TAU * linear_running_sum(local, 200.0, 300.0, phase.length) / sample_rate
        base = np.sin(glide) * _ramp_over(local, 0.2, 0.35, phase.length)
        shimmer = _tone(0.5, t) * _tone(180.0, t) * 0.05
        return np.stack((base + shimmer, base - shimmer))
    if phase.name == "peak":
        tones = _tone(300.0, t) * 0.4
        for order, multiple in enumerate((1.5, 2.0, 2.5, 3.0), start=1):
            tones = tones + _tone(300.0 * multiple, t) * (0.1 / order)
        pan = _tone(0.05, t)
        return np.stack((tones * (0.5 + 0.3 * pan), tones * (0.5 - 0.3 * pan)))
    if phase.name == "plateau":
        base = _tone(280.0, t) * _ramp_over(local, 0.4, 0.35, phase.length)
        undulation = _tone(0.1, t) * 0.1
        return np.stack((base * (1.0 + undulation), base * (1.0 - undulation)))
    if phase.name == "descent":
        glide = _TAU * linear_running_sum(local, 280.0, 200.0, phase.length) / sample_rate
        mono = np.sin(glide) * _ramp_over(local, 0.35, 0.2, phase.length)
        return np.stack((mono, mono))
    rhythm = deliver(t, carrier_hz=136.1, rhythm_phase=_TAU * SCHUMANN_HZ * t, delivery=delivery)
    sound = rhythm * _ramp_over(local, 0.2, 0.1, phase.length)
    return np.stack((sound[0], sound[-1]))


def _style_layer(
    style: str, phase: SessionPhase, t: Signal, sample_rate: int, block: Signal
) -> None:
    """Add the substance's style tone of one phase to ``block`` in place.

    The hyper-ambient shimmer's phase offset in radians equals the phase's start time
    in seconds, as the original renderer defined it.
    """
    if style == "warm_electronic":
        block += _tone(90.0, t) * 0.03
    elif style == "ceremonial_icaros":
        block += _tone(64.0, t) * 0.04
    elif style == "hyper_ambient":
        shimmer = np.sin(_TAU * 220.0 * t + phase.start / sample_rate) * 0.02
        block[0] += shimmer
        block[1] -= shimmer


def render_psychedelic_session(
    *,
    substance: PsychedelicSubstance,
    duration_hours: float,
    delivery: str,
    sample_rate: int = SAMPLE_RATE,
) -> PcmWavStream:
    """Render the phased soundscape of a psychedelic session."""
    _check_rate(sample_rate)
    delivery_channels(
        carrier_hz=136.1, delivery=delivery, highest_rhythm_hz=SCHUMANN_HZ, sample_rate=sample_rate
    )
    frames = frames_for_hours(duration_hours, sample_rate)
    phases = session_phases(frames)
    sound = SUBSTANCE_SOUNDS[substance]
    ramp = _ramp(sample_rate, min(10.0, duration_hours * 3600.0 / 20.0))
    filtered = sound.frequency_ceiling < sample_rate / 2.0

    def blocks() -> Iterator[Signal]:
        """Yield both ears of every phase, filtered and faded."""
        lowpasses = (
            [BiquadLowpass(sample_rate, sound.frequency_ceiling, 0.707) for _ in range(2)]
            if filtered
            else []
        )
        for start, stop in block_ranges(frames):
            block = np.zeros((2, stop - start))
            for phase in phases:
                low = max(start, phase.start)
                high = min(stop, phase.start + phase.length)
                if low >= high:
                    continue
                index = sample_indices(low, high)
                part = _phase_sound(phase, index, sample_rate, delivery)
                _style_layer(sound.style, phase, index / sample_rate, sample_rate, part)
                block[:, low - start : high - start] = part
            if filtered:
                block = np.stack(
                    [
                        lowpass.apply(channel)
                        for lowpass, channel in zip(lowpasses, block, strict=True)
                    ]
                )
            yield block * fade_gain(start, stop, frames, ramp)

    return _measure(blocks, frames=frames, channels=2, peak=0.30, sample_rate=sample_rate)


def render_psychedelic_integration(
    *, duration_minutes: float, delivery: str, sample_rate: int = SAMPLE_RATE
) -> PcmWavStream:
    """Render the Schumann rhythm on the integration binaural."""
    _check_rate(sample_rate)
    delivery_channels(
        carrier_hz=136.1, delivery=delivery, highest_rhythm_hz=SCHUMANN_HZ, sample_rate=sample_rate
    )
    frames = frames_for_minutes(duration_minutes, sample_rate)
    ramp = _ramp(sample_rate, min(3.0, duration_minutes * 60.0 / 8.0))

    def blocks() -> Iterator[Signal]:
        """Yield both ears of the integration render."""
        for start, stop in block_ranges(frames):
            index = sample_indices(start, stop)
            t = index / sample_rate
            level = _ramp_over(index, 0.3, 0.2, frames) * 0.4 * fade_gain(start, stop, frames, ramp)
            rhythm = _TAU * SCHUMANN_HZ * t
            if delivery == "binaural":
                left = _tone(136.1, t)
                right = np.sin(_TAU * 136.1 * t + rhythm)
            else:
                swell = 0.5 * (1.0 + np.sin(rhythm))
                left, right = _tone(136.1, t) * swell, _tone(146.1, t) * swell
            yield np.stack((left * level, right * level))

    return _measure(blocks, frames=frames, channels=2, peak=0.28, sample_rate=sample_rate)


def render_craving_reduction(
    *,
    duration_minutes: float,
    addiction_type: AddictionType,
    sample_rate: int = SAMPLE_RATE,
) -> PcmWavStream:
    """Render the craving-reduction binaural with its pink noise bed."""
    _check_rate(sample_rate)
    frames = frames_for_minutes(duration_minutes, sample_rate)
    ramp = _ramp(sample_rate, min(2.0, duration_minutes * 60.0 / 10.0))
    beat = CRAVING_FREQUENCIES_HZ[addiction_type]
    seed = expansion_seed("craving", addiction_type.value, duration_minutes)

    def blocks() -> Iterator[Signal]:
        """Yield both ears of the craving-reduction binaural."""
        noise = PinkNoiseStream(seed)
        for start, stop in block_ranges(frames):
            t = sample_indices(start, stop) / sample_rate
            movement = _tone(0.1, t)
            bed = noise.take(stop - start) * 0.1
            gain = fade_gain(start, stop, frames, ramp)
            yield np.stack(
                (
                    (_tone(200.0, t) * (0.5 + 0.2 * movement) * 0.3 + bed) * gain,
                    (_tone(200.0 + beat, t) * (0.5 - 0.2 * movement) * 0.3 + bed) * gain,
                )
            )

    return _measure(blocks, frames=frames, channels=2, peak=0.30, sample_rate=sample_rate)


def render_neuroplasticity(
    *, duration_minutes: float, sample_rate: int = SAMPLE_RATE
) -> PcmWavStream:
    """Render the 40 Hz binaural pulsing once a second."""
    _check_rate(sample_rate)
    frames = frames_for_minutes(duration_minutes, sample_rate)
    ramp = _ramp(sample_rate, min(2.0, duration_minutes * 60.0 / 10.0))

    def blocks() -> Iterator[Signal]:
        """Yield both ears of the neuroplasticity binaural."""
        for start, stop in block_ranges(frames):
            t = sample_indices(start, stop) / sample_rate
            level = 0.3 * (0.5 + 0.5 * (_tone(1.0, t) + 1.0) / 2.0)
            level = level * fade_gain(start, stop, frames, ramp)
            yield np.stack((_tone(300.0, t) * level, _tone(340.0, t) * level))

    return _measure(blocks, frames=frames, channels=2, peak=0.30, sample_rate=sample_rate)


def _sine_running_sum(index: SampleIndex, omega: float) -> Signal:
    """Return ``Σ sin(ω j)`` for ``j`` from 0 through each index."""
    counted = index.astype(np.float64)
    halves = np.sin(omega * counted / 2.0) * np.sin(omega * (counted + 1.0) / 2.0)
    return np.asarray(halves / np.sin(omega / 2.0), dtype=np.float64)


def render_vagal_toning(
    *, duration_minutes: float, intensity: str, sample_rate: int = SAMPLE_RATE
) -> PcmWavStream:
    """Render the prosodic vagal-toning tone panned between the ears."""
    _check_rate(sample_rate)
    if intensity not in {"gentle", "moderate"}:
        raise ValueError("intensity must be gentle or moderate")
    frames = frames_for_minutes(duration_minutes, sample_rate)
    ramp = _ramp(sample_rate, min(3.0, duration_minutes * 60.0 / 10.0))
    volume = 0.2 if intensity == "gentle" else 0.3
    omega = _TAU * 0.3 / sample_rate

    def blocks() -> Iterator[Signal]:
        """Yield both ears of the vagal-toning tone."""
        for start, stop in block_ranges(frames):
            index = sample_indices(start, stop)
            t = index / sample_rate
            glide = _TAU * (250.0 * (index + 1) + 50.0 * _sine_running_sum(index, omega))
            tone = np.sin(glide / sample_rate) * volume
            tone = tone + _tone(500.0, t) * 0.1 + _tone(900.0, t) * 0.05
            pan = (_tone(1.0, t) + 1.0) / 2.0
            gain = fade_gain(start, stop, frames, ramp)
            yield np.stack((tone * pan * gain, tone * (1.0 - pan) * gain))

    return _measure(blocks, frames=frames, channels=2, peak=0.28, sample_rate=sample_rate)


def render_grounding(
    *, duration_minutes: float, delivery: str, sample_rate: int = SAMPLE_RATE
) -> PcmWavStream:
    """Render the Schumann rhythm on 100 Hz under a heartbeat."""
    _check_rate(sample_rate)
    channels = delivery_channels(
        carrier_hz=100.0, delivery=delivery, highest_rhythm_hz=SCHUMANN_HZ, sample_rate=sample_rate
    )
    frames = frames_for_minutes(duration_minutes, sample_rate)
    ramp = _ramp(sample_rate, min(2.0, duration_minutes * 60.0 / 10.0))

    def blocks() -> Iterator[Signal]:
        """Yield the grounding tone with its rhythm and heartbeat."""
        for start, stop in block_ranges(frames):
            t = sample_indices(start, stop) / sample_rate
            tone = deliver(
                t, carrier_hz=100.0, rhythm_phase=_TAU * SCHUMANN_HZ * t, delivery=delivery
            )
            yield tone * (heartbeat(t, 4) * fade_gain(start, stop, frames, ramp))

    return _measure(blocks, frames=frames, channels=channels, peak=0.28, sample_rate=sample_rate)


def render_sensory_regulation(
    *, state: str, duration_minutes: float, sample_rate: int = SAMPLE_RATE
) -> PcmWavStream:
    """Render the calming, engaging or steady tone for a sensory ``state``."""
    _check_rate(sample_rate)
    frames = frames_for_minutes(duration_minutes, sample_rate)
    ramp = _ramp(sample_rate, min(2.0, duration_minutes * 60.0 / 10.0))

    def blocks() -> Iterator[Signal]:
        """Yield the sensory-regulation tone, the same in both ears."""
        for start, stop in block_ranges(frames):
            t = sample_indices(start, stop) / sample_rate
            if state == "overstimulated":
                tone = _tone(150.0, t) * 0.15 * ((_tone(0.05, t) + 1.0) / 2.0 * 0.5 + 0.5)
            elif state == "understimulated":
                tone = _tone(250.0, t) * (_tone(2.0, t) > 0) * 0.25
            else:
                tone = _tone(200.0, t) * 0.2
            yield (tone * fade_gain(start, stop, frames, ramp))[np.newaxis, :]

    return _measure(blocks, frames=frames, channels=1, peak=0.25, sample_rate=sample_rate)


def render_social_anxiety_support(
    *, duration_minutes: float, sample_rate: int = SAMPLE_RATE
) -> PcmWavStream:
    """Render the 10 Hz binaural on 200 Hz."""
    _check_rate(sample_rate)
    frames = frames_for_minutes(duration_minutes, sample_rate)
    ramp = _ramp(sample_rate, min(2.0, duration_minutes * 60.0 / 10.0))

    def blocks() -> Iterator[Signal]:
        """Yield both ears of the binaural."""
        for start, stop in block_ranges(frames):
            t = sample_indices(start, stop) / sample_rate
            gain = fade_gain(start, stop, frames, ramp) * 0.2
            yield np.stack((_tone(200.0, t) * gain, _tone(210.0, t) * gain))

    return _measure(blocks, frames=frames, channels=2, peak=0.25, sample_rate=sample_rate)


def gait_cue(cue_type: str, sample_rate: int) -> Signal:
    """Return the 50 ms cue waveform of ``cue_type``."""
    length = max(1, int(0.05 * sample_rate))
    t = np.arange(length, dtype=np.float64) / sample_rate
    if cue_type == "metronome":
        return _tone(600.0, t) * np.exp(-np.linspace(0.0, 5.0, length))
    if cue_type == "drum":
        return (_tone(90.0, t) + _tone(180.0, t) * 0.5) * np.exp(-np.linspace(0.0, 3.0, length))
    if cue_type == "tone":
        return _tone(440.0, t) * np.linspace(1.0, 0.0, length)
    raise ValueError("cue_type must be metronome, drum or tone")


def _cue_render(
    cues: ScheduledWaveforms, frames: int, duration_minutes: float, sample_rate: int
) -> PcmWavStream:
    """Measure a mono render made only of placed cues."""
    ramp = _ramp(sample_rate, min(1.0, duration_minutes * 60.0 / 20.0))

    def blocks() -> Iterator[Signal]:
        """Yield the cues, the same in both ears."""
        for start, stop in block_ranges(frames):
            block = np.zeros(stop - start)
            cues.add_to(block, start, stop)
            yield (block * fade_gain(start, stop, frames, ramp))[np.newaxis, :]

    return _measure(blocks, frames=frames, channels=1, peak=0.50, sample_rate=sample_rate)


def render_gait_entrainment(
    *,
    duration_minutes: float,
    cadence: int,
    cue_type: str,
    sample_rate: int = SAMPLE_RATE,
) -> PcmWavStream:
    """Render cues at a steady walking cadence in steps per minute."""
    _check_rate(sample_rate)
    frames = frames_for_minutes(duration_minutes, sample_rate)
    cue = gait_cue(cue_type, sample_rate)
    step = max(1, int(60.0 / max(cadence, 1) * sample_rate))
    starts = np.arange(0, max(1, frames - cue.size), step, dtype=np.int64)
    cues = ScheduledWaveforms(cue[np.newaxis, :], starts, np.zeros(starts.size, dtype=np.int64))
    return _cue_render(cues, frames, duration_minutes, sample_rate)


def adaptive_gait_starts(
    frames: int, starting_cadence: int, target_cadence: int, cue_length: int, sample_rate: int
) -> list[int]:
    """Return cue starts whose spacing follows a cadence moving linearly across the render."""
    starts: list[int] = []
    position = 0
    span = max(frames - 1, 1)
    while position < frames - cue_length:
        starts.append(position)
        cadence = starting_cadence + (target_cadence - starting_cadence) * position / span
        position += max(1, int(60.0 / max(cadence, 1.0) * sample_rate))
    return starts


def render_adaptive_gait(
    *,
    duration_minutes: float,
    starting_cadence: int,
    target_cadence: int,
    sample_rate: int = SAMPLE_RATE,
) -> PcmWavStream:
    """Render metronome cues whose cadence moves from the starting to the target cadence."""
    _check_rate(sample_rate)
    frames = frames_for_minutes(duration_minutes, sample_rate)
    length = max(1, int(0.05 * sample_rate))
    t = np.arange(length, dtype=np.float64) / sample_rate
    cue = _tone(500.0, t) * np.exp(-np.linspace(0.0, 5.0, length))
    starts = np.asarray(
        adaptive_gait_starts(frames, starting_cadence, target_cadence, length, sample_rate),
        dtype=np.int64,
    )
    cues = ScheduledWaveforms(cue[np.newaxis, :], starts, np.zeros(starts.size, dtype=np.int64))
    return _cue_render(cues, frames, duration_minutes, sample_rate)


__all__ = [
    "CRAVING_FREQUENCIES_HZ",
    "HEARTBEAT_DEPTH",
    "HIGHEST_PARTIAL_HZ",
    "MAX_PSYCHEDELIC_HOURS",
    "PAIN_PROTOCOLS",
    "SAMPLE_RATE",
    "SCHUMANN_HZ",
    "SESSION_PHASES",
    "SUBSTANCE_SOUNDS",
    "AddictionType",
    "PainProtocol",
    "PainType",
    "PsychedelicSubstance",
    "SessionPhase",
    "SubstanceSound",
    "adaptive_gait_starts",
    "expansion_seed",
    "frames_for_hours",
    "frames_for_minutes",
    "gait_cue",
    "heartbeat",
    "pain_beat_cycles",
    "render_adaptive_gait",
    "render_craving_reduction",
    "render_endorphin_release",
    "render_gait_entrainment",
    "render_grounding",
    "render_neuroplasticity",
    "render_pain_management",
    "render_psychedelic_integration",
    "render_psychedelic_session",
    "render_sensory_regulation",
    "render_social_anxiety_support",
    "render_vagal_toning",
    "session_phases",
    "wav_bytes",
]
