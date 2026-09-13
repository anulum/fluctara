# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Generative soundscape renderer
"""Block renderer for ``POST /api/v3/ai-voice/generative-soundscape``.

A soundscape is mono, sampled at 2 kHz and written as a 16-bit stereo WAV with both
channels equal. Every partial lies below 450 Hz (the nature chirp ends at 449 Hz, the
energize carrier's second harmonic is 440 Hz), under the 1 kHz Nyquist frequency. For
a mood's carrier ``c``, beat ``b`` and tempo, a style's texture cutoff and harmonic mix
``h``, and the evolution rate ``e``, the signal is the sum of:

* a harmonic bed ``0.20 sin 2πct + 0.22h sin 2π1.5ct + 0.12h sin 2π2ct``, scaled by
  ``0.75 + 0.08(1 + sin 2πbt)``;
* a texture: the compiled engine's pink noise, modulated by
  ``0.65 + 0.35 sin 2π(0.01 + 0.05e)t``, lowpassed at the cutoff and scaled by 0.12,
  then shaped by style (drone: half the texture plus 64 Hz at 0.18 and 96 Hz at 0.10;
  minimal: 0.35 of it; cosmic: 0.7 of it plus a 240 Hz tone at 0.08 swelling at
  0.03 Hz; nature: 0.9 of it);
* a slow motion tone ``0.08 sin 2π·tempo·(0.8 + 1.2e)t``;
* for minimal and generative, 0.3 s bells at 0.10 every ``max(2.5, 9 − 5e)`` s, each
  at 0.75, 1, 1.25 or 1.5 × ``c`` with an ``exp(−4x)`` decay;
* for cosmic and generative, ``0.04 sin 2π(c/2)t`` plus
  ``0.04(1 + sin 2π0.02t) sin 2π(1.8 + 0.1e)ct``;
* for nature, a Hann-windowed 0.18 s chirp ``sin 2π(420 + 80x)x`` at 0.05, at each
  11 s mark with probability one half.

The sum is lowpassed again at the cutoff (both lowpasses are Q 0.707 biquads), faded
linearly over ``min(4 s, duration / 10)`` at each end and normalised to a peak of 0.72.
Random choices come from a generator seeded by the style, mood, duration and evolution
rate, so a request always renders the same file. Time is float64, so phase stays exact
for the whole hour.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum

import numpy as np
import numpy.typing as npt

from fluctara.audio.block_render import (
    Signal,
    block_ranges,
    fade_gain,
    frame_count,
    sample_times,
)
from fluctara.audio.pcm_stream import PcmWavStream
from fluctara.audio.stateful_dsp import BiquadLowpass, PinkNoiseStream

SAMPLE_RATE = 2_000
PEAK = 0.72
FADE_SECONDS = 4.0
FILTER_Q = 0.707
BELL_SECONDS = 0.3
BELL_MULTIPLIERS = (0.75, 1.0, 1.25, 1.5)
CHIRP_SECONDS = 0.18
CHIRP_INTERVAL_SECONDS = 11
_TAU = 2.0 * np.pi


class SoundscapeStyle(StrEnum):
    """Texture and ornament family of a soundscape."""

    AMBIENT = "ambient"
    NATURE = "nature"
    COSMIC = "cosmic"
    MINIMAL = "minimal"
    DRONE = "drone"
    GENERATIVE = "generative"


class SoundscapeMood(StrEnum):
    """Carrier, beat and tempo family of a soundscape."""

    CALM = "calm"
    FOCUS = "focus"
    ENERGIZE = "energize"
    MEDITATIVE = "meditative"
    DREAMY = "dreamy"


@dataclass(frozen=True)
class MoodTemplate:
    """Carrier and beat in hertz and the motion tempo of a mood."""

    carrier: float
    beat: float
    tempo: float


@dataclass(frozen=True)
class StyleProtocol:
    """Lowpass cutoff in hertz and harmonic mix of a style."""

    texture_cutoff: float
    harmonic_mix: float


MOOD_TEMPLATES: dict[SoundscapeMood, MoodTemplate] = {
    SoundscapeMood.CALM: MoodTemplate(carrier=136.1, beat=6.0, tempo=0.04),
    SoundscapeMood.FOCUS: MoodTemplate(carrier=180.0, beat=14.0, tempo=0.07),
    SoundscapeMood.ENERGIZE: MoodTemplate(carrier=220.0, beat=18.0, tempo=0.09),
    SoundscapeMood.MEDITATIVE: MoodTemplate(carrier=110.0, beat=7.5, tempo=0.03),
    SoundscapeMood.DREAMY: MoodTemplate(carrier=96.0, beat=4.5, tempo=0.02),
}

STYLE_PROTOCOLS: dict[SoundscapeStyle, StyleProtocol] = {
    SoundscapeStyle.AMBIENT: StyleProtocol(texture_cutoff=280.0, harmonic_mix=0.28),
    SoundscapeStyle.NATURE: StyleProtocol(texture_cutoff=220.0, harmonic_mix=0.20),
    SoundscapeStyle.COSMIC: StyleProtocol(texture_cutoff=420.0, harmonic_mix=0.36),
    SoundscapeStyle.MINIMAL: StyleProtocol(texture_cutoff=180.0, harmonic_mix=0.14),
    SoundscapeStyle.DRONE: StyleProtocol(texture_cutoff=260.0, harmonic_mix=0.32),
    SoundscapeStyle.GENERATIVE: StyleProtocol(texture_cutoff=340.0, harmonic_mix=0.30),
}


@dataclass(frozen=True)
class Ornaments:
    """Short waveforms and the sample positions at which each one is added."""

    waveforms: npt.NDArray[np.float64]
    starts: npt.NDArray[np.int64]
    kinds: npt.NDArray[np.int64]

    def add_to(self, out: Signal, start: int, stop: int) -> None:
        """Add every ornament that overlaps samples ``start`` to ``stop`` into ``out``."""
        length = self.waveforms.shape[1]
        first = int(np.searchsorted(self.starts, start - length, side="right"))
        last = int(np.searchsorted(self.starts, stop, side="left"))
        for index in range(first, last):
            origin = int(self.starts[index])
            low, high = max(origin, start), min(origin + length, stop)
            out[low - start : high - start] += self.waveforms[
                self.kinds[index], low - origin : high - origin
            ]


def soundscape_seed(
    style: SoundscapeStyle, mood: SoundscapeMood, duration_minutes: float, evolution_rate: float
) -> int:
    """Return the seed of a request's random choices."""
    text = "::".join(
        str(part) for part in (style.value, mood.value, duration_minutes, evolution_rate)
    )
    return int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:8], "big")


def _ornament_starts(frames: int, length: int, step: int) -> range:
    """Return the candidate start samples of ornaments ``length`` long every ``step``."""
    return range(0, max(1, frames - length), step)


def _bells(
    frames: int, rng: np.random.Generator, carrier: float, evolution_rate: float
) -> Ornaments:
    """Draw the bell ornaments of minimal and generative soundscapes."""
    length = max(1, int(BELL_SECONDS * SAMPLE_RATE))
    step = max(1, int(max(2.5, 9.0 - evolution_rate * 5.0) * SAMPLE_RATE))
    t = np.arange(length, dtype=np.float64) / SAMPLE_RATE
    decay = np.exp(-np.linspace(0.0, 4.0, length))
    waveforms = np.stack(
        [np.sin(_TAU * carrier * multiplier * t) * decay * 0.10 for multiplier in BELL_MULTIPLIERS]
    )
    starts = _ornament_starts(frames, length, step)
    kinds = [BELL_MULTIPLIERS.index(float(rng.choice(BELL_MULTIPLIERS))) for _ in starts]
    return Ornaments(
        waveforms, np.asarray(starts, dtype=np.int64), np.asarray(kinds, dtype=np.int64)
    )


def _chirps(frames: int, rng: np.random.Generator) -> Ornaments:
    """Draw the chirp ornaments of nature soundscapes."""
    length = max(1, int(CHIRP_SECONDS * SAMPLE_RATE))
    t = np.arange(length, dtype=np.float64) / SAMPLE_RATE
    waveform = np.sin(_TAU * (420.0 + 80.0 * t) * t) * np.hanning(length) * 0.05
    starts = [
        start
        for start in _ornament_starts(frames, length, CHIRP_INTERVAL_SECONDS * SAMPLE_RATE)
        if rng.random() >= 0.5
    ]
    return Ornaments(
        waveform[np.newaxis, :],
        np.asarray(starts, dtype=np.int64),
        np.zeros(len(starts), dtype=np.int64),
    )


def _style_texture(style: SoundscapeStyle, texture: Signal, t: Signal) -> Signal:
    """Shape the filtered texture of a block for ``style``."""
    if style is SoundscapeStyle.DRONE:
        return texture * 0.5 + np.sin(_TAU * 64.0 * t) * 0.18 + np.sin(_TAU * 96.0 * t) * 0.10
    if style is SoundscapeStyle.MINIMAL:
        return texture * 0.35
    if style is SoundscapeStyle.COSMIC:
        return texture * 0.7 + np.sin(_TAU * 0.03 * t) * np.sin(_TAU * 240.0 * t) * 0.08
    if style is SoundscapeStyle.NATURE:
        return texture * 0.9
    return texture


def render_soundscape(
    *,
    duration_minutes: float,
    style: SoundscapeStyle,
    mood: SoundscapeMood,
    evolution_rate: float,
) -> PcmWavStream:
    """Measure the soundscape of a request and return it ready to encode."""
    if not 0.0 <= evolution_rate <= 1.0:
        raise ValueError("evolution_rate must be between 0 and 1")
    duration_seconds = duration_minutes * 60.0
    frames = frame_count(duration_seconds, SAMPLE_RATE)
    ramp = max(1, int(SAMPLE_RATE * min(FADE_SECONDS, duration_seconds / 10.0)))
    template = MOOD_TEMPLATES[mood]
    protocol = STYLE_PROTOCOLS[style]
    carrier = template.carrier
    mix = protocol.harmonic_mix
    tempo = template.tempo * (0.8 + evolution_rate * 1.2)
    texture_rate = 0.01 + evolution_rate * 0.05
    sweep_multiplier = 1.8 + 0.1 * evolution_rate
    seed = soundscape_seed(style, mood, duration_minutes, evolution_rate)

    def blocks() -> Iterator[Signal]:
        """Yield the soundscape as ``(1, frames)`` blocks, replaying every random choice."""
        rng = np.random.default_rng(seed)
        noise = PinkNoiseStream(int(rng.integers(0, 2**32 - 1)))
        ornaments: Ornaments | None = None
        if style in {SoundscapeStyle.MINIMAL, SoundscapeStyle.GENERATIVE}:
            ornaments = _bells(frames, rng, carrier, evolution_rate)
        elif style is SoundscapeStyle.NATURE:
            ornaments = _chirps(frames, rng)
        texture_filter = BiquadLowpass(SAMPLE_RATE, protocol.texture_cutoff, FILTER_Q)
        output_filter = BiquadLowpass(SAMPLE_RATE, protocol.texture_cutoff, FILTER_Q)
        for start, stop in block_ranges(frames):
            t = sample_times(start, stop, SAMPLE_RATE)
            bed = (
                np.sin(_TAU * carrier * t) * 0.20
                + np.sin(_TAU * carrier * 1.5 * t) * mix * 0.22
                + np.sin(_TAU * carrier * 2.0 * t) * mix * 0.12
            )
            bed *= 0.75 + ((np.sin(_TAU * template.beat * t) + 1.0) / 2.0) * 0.16
            modulation = 0.65 + 0.35 * np.sin(_TAU * texture_rate * t)
            texture = texture_filter.apply(noise.take(stop - start) * modulation) * 0.12
            audio = bed + _style_texture(style, texture, t) + np.sin(_TAU * tempo * t) * 0.08
            if ornaments is not None:
                ornaments.add_to(audio, start, stop)
            if style in {SoundscapeStyle.COSMIC, SoundscapeStyle.GENERATIVE}:
                audio += np.sin(_TAU * carrier * 0.5 * t) * 0.04
                audio += np.sin(_TAU * carrier * sweep_multiplier * t) * (
                    0.04 * (1.0 + np.sin(_TAU * 0.02 * t))
                )
            faded = output_filter.apply(audio) * fade_gain(start, stop, frames, ramp)
            yield faded[np.newaxis, :]

    return PcmWavStream.measure(
        sample_rate=SAMPLE_RATE,
        frame_count=frames,
        channels=1,
        peak=PEAK,
        blocks=blocks,
    )


def soundscape_wav_bytes(duration_minutes: float) -> int:
    """Return the exact size in bytes of a soundscape WAV of ``duration_minutes``."""
    return 44 + frame_count(duration_minutes * 60.0, SAMPLE_RATE) * 4


__all__ = [
    "BELL_MULTIPLIERS",
    "MOOD_TEMPLATES",
    "PEAK",
    "SAMPLE_RATE",
    "STYLE_PROTOCOLS",
    "MoodTemplate",
    "Ornaments",
    "SoundscapeMood",
    "SoundscapeStyle",
    "StyleProtocol",
    "render_soundscape",
    "soundscape_seed",
    "soundscape_wav_bytes",
]
