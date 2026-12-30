# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Immersive audio renderers
"""Block renderers for the ``/api/v3/immersive`` audio routes.

The sounds follow the CCW Standalone immersive engine (``phase38_immersive.py``):
spatial journeys, coloured noise, ASMR triggers and themed 3D journeys. Every render is a
16-bit stereo WAV (44.1 kHz by default) computed block by block, so memory does not grow
with duration, and every random choice comes from a seed derived from the request, so a
request always renders the same file. Where the original could not stream or misbehaved
over long renders, the rendering differs as stated below.

Shared rules
    ``t`` is the time of a sample. Gaussian noise is drawn from NumPy generators seeded by
    the request. Butterworth filters run forward twice (:class:`ButterworthFilter`), the
    squared magnitude response of the original zero-phase ``filtfilt``. A layer the
    original normalised by its own maximum over the whole render is instead scaled by
    five times its standard deviation, the maximum a Gaussian reaches over millions of
    samples, so layer balance no longer depends on duration. Random event positions are
    uniform over the render, drawn once and sorted.

Coloured noise (mono, peak ``volume``)
    White is Gaussian noise. Pink is the original's octave sum: 16 Gaussian sequences,
    octave ``i`` holding each value for ``2^i`` samples, weighted ``1/(i + 1)``. Brown is
    the compiled engine's 16 Hz leaky-HPF brown noise (the original's unbounded walk, normalised
    by its maximum over an hour, left only a sub-audio drift). Blue is the first difference
    and violet the second difference of Gaussian noise. Grey is Gaussian noise weighted by
    the inverse of the A-weighting curve through a short-time spectral filter, held at its
    20 kHz value above 20 kHz and silent below 20 Hz (the original's unbounded inverse
    turned the lowest bins into a sub-bass surge).

Spatial audio (stereo, as rendered)
    A tone at the base frequency moves left to right as the source's ``x`` position:
    left ``0.3 (1 − p)``, right ``0.3 p`` with ``p = clip((x + 2) / 4, 0, 1)``. Orbit
    circles at radius 2 once every 10 s; spiral turns twice while its radius shrinks from
    3 to 0.5; figure eight follows ``2 sin a``; vertical follows ``cos a``, with ``a``
    sweeping one turn over the render. Random walk glides linearly between positions drawn
    uniformly from −2 to 2 once a second. The pan moves every sample (the original stepped
    it every 1 000 samples and could invert a channel's polarity beyond ±2).

ASMR triggers (mono, peak ``0.8 × intensity``)
    Tapping: 20 ms Gaussian taps decaying ``exp(−10x)``, resampled by 0.8–1.2, every
    0.3 s × 0.7–1.3. Scratching: Gaussian noise band-passed 1–8 kHz, at 1.0 for half of
    each 0.5 s cycle and 0.3 for the other half. Water: noise low-passed at 2 kHz with five
    drops a second, 50 ms tones of 500–800 Hz decaying ``exp(−50t)`` at 0.3. Nature: noise
    low-passed at 800 Hz with a bird chirp every 5 s (0.15 s, 2–3 kHz rising, ``sin²``
    envelope, 0.1), swelling at 0.1 Hz. New designs for triggers the original named but
    never rendered: rain is noise low-passed at 6 kHz at 0.25 with twenty 15 ms drops a
    second (1.2–4 kHz, ``exp(−300t)``, 0.3–1.0); whisper is noise band-passed 1.2–6 kHz
    under syllables of 0.15–0.35 s (``sin²`` envelopes, 0.6–1.0) with 0.05–0.2 s gaps, in
    phrases of 4–10 syllables separated by 0.8–2 s; fire is the engine's brown noise
    low-passed at 400 Hz at 0.5 with eight crackles a second (2–8 ms differenced noise
    decaying ``exp(−6x)``, 0.2–1.0) and a pop every two seconds (15 ms noise decaying
    ``exp(−4x)``, 1.0–1.5).

Journeys (stereo, peak ``intensity / 1.2``)
    ASMR layers inside journeys use intensity 0.5. Forest: pink noise at 0.15, five nature
    layers at 0.3 placed around the listener by interaural delays of up to 13 samples
    (delayed, where the original rotated the whole signal), scratching leaves at 0.5 and a
    water stream at 0.3 left and 0.24 right. Ocean: brown noise at 0.5 under a 6 s wave
    swell ``0.3 + 0.7 sin²(2πt/6)`` and a seagull every 15 s (0.3 s, 1.5–2 kHz warbling,
    ``exp(−5t)``, 0.2, random pan). Space: a 50 Hz drone at 0.3 pulsing at 0.02 Hz, five
    shimmers at 500–2 500 Hz (``0.1/n``) spreading between the ears, and a twinkle every
    3 s (0.4 s, 800–1 200 Hz, ``sin²``, 0.15, random pan). Temple: a 432 Hz singing bowl
    with harmonics at 864 Hz (0.5) and 1 296 Hz (0.25) breathing ``0.3 + 0.7 sin²(2πt/10)``
    at 0.3, pink noise at 0.05 and a 528 Hz bell every 30 s decaying ``exp(−0.5t)`` over 5 s
    at 0.4. New designs for the themes the original played as forest: cave is a 55 Hz
    drone (0.25) with its fifth at 82.5 Hz (0.12) breathing over 12 s, brown rumble
    low-passed at 150 Hz at 0.3 and 0.7 drips a second (60 ms, 600–1 500 Hz, ``exp(−60t)``,
    0.35) echoing at 0.18, 0.37 and 0.61 s (0.5, 0.3, 0.18) at a random pan; mountain is
    pink wind low-passed at 1.2 kHz at 0.5 under gusts at 0.05 Hz and 0.013 Hz, a distant
    bird every 20 s (0.12, random pan) and a 65 Hz tone at 0.1 swelling at 0.01 Hz.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable, Iterator
from enum import StrEnum
from typing import Literal

import numpy as np
import numpy.typing as npt

from fluctara.audio.block_render import (
    EventTrain,
    Signal,
    block_ranges,
    frame_count,
    sample_indices,
    shaped_noise,
    shaping_bins,
)
from fluctara.audio.pcm_stream import PcmWavStream
from fluctara.audio.stateful_dsp import BrownNoiseStream, ButterworthFilter

SAMPLE_RATE = 44_100
#: The scratching band reaches 8 kHz, so a render needs a sample rate above 16 kHz.
MIN_SAMPLE_RATE = 16_001
LAYER_PEAK_SIGMAS = 5.0
_TAU = 2.0 * np.pi
_WAV_HEADER_BYTES = 44
_BYTES_PER_FRAME = 4
_VOSS_OCTAVES = 16
_JOURNEY_ASMR_INTENSITY = 0.5


class JourneyType(StrEnum):
    """Path a spatial audio source travels."""

    ORBIT = "orbit"
    SPIRAL = "spiral"
    RANDOM_WALK = "random_walk"
    FIGURE_EIGHT = "figure_eight"
    VERTICAL = "vertical"


class NoiseColour(StrEnum):
    """Spectrum of a coloured noise render."""

    WHITE = "white"
    PINK = "pink"
    BROWN = "brown"
    BLUE = "blue"
    VIOLET = "violet"
    GREY = "grey"


class ASMRTrigger(StrEnum):
    """Sound an ASMR render is made of."""

    TAPPING = "tapping"
    SCRATCHING = "scratching"
    WATER = "water"
    RAIN = "rain"
    WHISPER = "whisper"
    NATURE = "nature"
    FIRE = "fire"


class JourneyTheme(StrEnum):
    """Scene of a themed 3D journey."""

    FOREST = "forest"
    OCEAN = "ocean"
    SPACE = "space"
    TEMPLE = "temple"
    CAVE = "cave"
    MOUNTAIN = "mountain"


Layer = Callable[[int, int], Signal]
"""Consecutive-range renderer of one sound layer: samples ``start`` to ``stop``."""


def immersive_seed(*parts: object) -> np.random.SeedSequence:
    """Return the seed sequence of a render named by ``parts``."""
    text = "::".join(str(part) for part in parts)
    return np.random.SeedSequence(int.from_bytes(hashlib.sha256(text.encode()).digest()[:8], "big"))


def wav_bytes(frames: int) -> int:
    """Return the size in bytes of a 16-bit stereo WAV of ``frames`` frames."""
    return _WAV_HEADER_BYTES + frames * _BYTES_PER_FRAME


def frames_for_minutes(duration_minutes: float, sample_rate: int = SAMPLE_RATE) -> int:
    """Return the frames of a render lasting ``duration_minutes``."""
    return frame_count(duration_minutes * 60.0, sample_rate)


def check_sample_rate(sample_rate: int) -> None:
    """Refuse a sample rate that cannot carry the 8 kHz scratching band."""
    if sample_rate < MIN_SAMPLE_RATE:
        raise ValueError(f"sample_rate must be at least {MIN_SAMPLE_RATE} Hz")


def child_seed(seed: np.random.SeedSequence, index: int) -> np.random.SeedSequence:
    """Return child ``index`` of ``seed`` without the counter ``SeedSequence.spawn`` advances.

    ``spawn`` hands out new children on every call, so a render that reads its signal twice
    (once to measure, once to encode) would draw different noise the second time.
    """
    return np.random.SeedSequence(seed.entropy, spawn_key=(*seed.spawn_key, index))


def _child(seed: np.random.SeedSequence, index: int) -> np.random.Generator:
    """Return the generator of child ``index`` of ``seed``."""
    return np.random.default_rng(child_seed(seed, index))


def _uniform_positions(
    seed: np.random.SeedSequence, count: int, frames: int, margin: int
) -> tuple[npt.NDArray[np.int64], npt.NDArray[np.float64]]:
    """Draw ``count`` sorted event starts in ``[0, frames − margin)`` and two uniforms each."""
    if count <= 0 or frames <= margin:
        return np.zeros(0, dtype=np.int64), np.zeros((0, 2))
    rng = _child(seed, 0)
    starts = rng.integers(0, frames - margin, size=count, dtype=np.int64)
    values = rng.random((count, 2))
    order = np.argsort(starts, kind="stable")
    return starts[order], values[order]


class GaussianNoise:
    """Standard Gaussian noise drawn in consecutive blocks."""

    def __init__(self, seed: np.random.SeedSequence) -> None:
        """Start the noise of ``seed``."""
        self._rng = np.random.default_rng(seed)

    def __call__(self, start: int, stop: int) -> Signal:
        """Return the next ``stop − start`` samples."""
        return self._rng.standard_normal(stop - start)


class OctavePink:
    """The original's pink noise: held Gaussian octaves weighted ``1/(i + 1)``."""

    #: Standard deviation of the octave sum, used to scale it like a normalised layer.
    SIGMA = float(np.sqrt(np.sum(1.0 / np.arange(1, _VOSS_OCTAVES + 1) ** 2)))

    def __init__(self, seed: np.random.SeedSequence) -> None:
        """Start one Gaussian sequence per octave."""
        self._octaves = [_child(seed, octave) for octave in range(_VOSS_OCTAVES)]
        self._drawn = [0] * _VOSS_OCTAVES
        self._last = [0.0] * _VOSS_OCTAVES

    def __call__(self, start: int, stop: int) -> Signal:
        """Return samples ``start`` to ``stop``; calls must cover consecutive ranges."""
        index = sample_indices(start, stop)
        out = np.zeros(stop - start)
        for octave, rng in enumerate(self._octaves):
            drawn = self._drawn[octave]
            last = (stop - 1) >> octave
            fresh = rng.standard_normal(last + 1 - drawn)
            if (start >> octave) < drawn:
                # The block begins inside the value the previous block already drew.
                values = np.concatenate(([self._last[octave]], fresh))
                origin = drawn - 1
            else:
                values, origin = fresh, drawn
            out += values[(index >> octave) - origin] / (octave + 1)
            self._drawn[octave] = last + 1
            self._last[octave] = float(values[-1])
        return out


class DifferencedNoise:
    """Gaussian noise differenced once (blue) or twice (violet), as the original did."""

    def __init__(self, seed: np.random.SeedSequence, order: int) -> None:
        """Start the noise; ``order`` is 1 for blue and 2 for violet."""
        self._noise = GaussianNoise(seed)
        self._order = order
        self._first: float | None = None
        self._previous_white = 0.0
        self._previous_blue = 0.0

    def __call__(self, start: int, stop: int) -> Signal:
        """Return the next differenced samples."""
        white = self._noise(start, stop)
        if self._first is None:
            self._first = float(white[0])
            self._previous_white = self._first
            self._previous_blue = self._first
        blue = np.diff(white, prepend=self._previous_white)
        self._previous_white = float(white[-1])
        if self._order == 1:
            return blue
        violet = np.diff(blue, prepend=self._previous_blue)
        self._previous_blue = float(blue[-1])
        return violet


def inverse_a_weighting(frequencies: Signal) -> Signal:
    """Return grey-noise gains: 1 / A-weighting, held above 20 kHz and zero below 20 Hz."""
    f = np.clip(frequencies, 20.0, 20_000.0)
    ra = (12194.0**2 * f**4) / (
        (f**2 + 20.6**2) * np.sqrt((f**2 + 107.7**2) * (f**2 + 737.9**2)) * (f**2 + 12194.0**2)
    )
    gains: Signal = np.where(frequencies < 20.0, 0.0, ra.max() / ra)
    return gains


class GreyNoise:
    """Gaussian noise weighted by inverse A-weighting in short-time spectral frames."""

    def __init__(self, seed: np.random.SeedSequence, frames: int, sample_rate: int) -> None:
        """Start the shaped stream of a render of ``frames`` samples."""
        gains = inverse_a_weighting(shaping_bins(sample_rate))
        self._chunks = shaped_noise(frames, np.random.default_rng(seed), gains)
        self._buffer = np.zeros(0)

    def __call__(self, start: int, stop: int) -> Signal:
        """Return the next ``stop − start`` samples."""
        needed = stop - start
        parts = [self._buffer]
        available = self._buffer.size
        while available < needed:
            chunk = next(self._chunks)
            parts.append(chunk)
            available += chunk.size
        joined = np.concatenate(parts)
        self._buffer = joined[needed:]
        return joined[:needed]


class DelayLine:
    """A delay of whole samples applied to consecutive blocks, silent at first."""

    def __init__(self, samples: int) -> None:
        """Delay by ``samples`` (zero passes the signal through)."""
        self._held = np.zeros(samples)

    def __call__(self, block: Signal) -> Signal:
        """Return ``block`` delayed."""
        joined = np.concatenate((self._held, block))
        self._held = joined[block.size :]
        return joined[: block.size]


def _scaled(layer: Layer, scale: float) -> Layer:
    """Return ``layer`` multiplied by ``scale``."""
    return lambda start, stop: layer(start, stop) * scale


def _measure(
    blocks: Callable[[], Iterator[Signal]],
    frames: int,
    channels: int,
    peak: float | None,
    sample_rate: int,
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


# --- coloured noise -------------------------------------------------------------------


def noise_layer(
    colour: NoiseColour, seed: np.random.SeedSequence, frames: int, sample_rate: int
) -> Layer:
    """Return the unnormalised layer of one noise colour."""
    if colour is NoiseColour.WHITE:
        return GaussianNoise(seed)
    if colour is NoiseColour.PINK:
        return OctavePink(seed)
    if colour is NoiseColour.BROWN:
        brown = BrownNoiseStream(int(seed.generate_state(1, np.uint64)[0]))
        return lambda start, stop: brown.take(stop - start).astype(np.float64)
    if colour is NoiseColour.BLUE:
        return DifferencedNoise(seed, 1)
    if colour is NoiseColour.VIOLET:
        return DifferencedNoise(seed, 2)
    return GreyNoise(seed, frames, sample_rate)


def render_colored_noise(
    *, duration_minutes: float, colour: NoiseColour, volume: float, sample_rate: int = SAMPLE_RATE
) -> PcmWavStream:
    """Render mono coloured noise peaking at ``volume``."""
    check_sample_rate(sample_rate)
    frames = frames_for_minutes(duration_minutes, sample_rate)
    seed = immersive_seed("colored_noise", colour.value, duration_minutes)

    def blocks() -> Iterator[Signal]:
        """Yield the noise, the same in both ears."""
        layer = noise_layer(colour, seed, frames, sample_rate)
        for start, stop in block_ranges(frames):
            yield layer(start, stop)[np.newaxis, :]

    return _measure(blocks, frames, 1, volume, sample_rate)


# --- spatial audio --------------------------------------------------------------------


def source_x(
    journey: JourneyType, index: Signal, frames: int, sample_rate: int, seed: np.random.SeedSequence
) -> Signal:
    """Return the source's ``x`` position at each sample index."""
    progress = index / max(frames - 1, 1)
    seconds = frames / sample_rate
    if journey is JourneyType.ORBIT:
        return 2.0 * np.cos(_TAU * (seconds / 10.0) * progress)
    if journey is JourneyType.SPIRAL:
        radius = 3.0 - 2.5 * progress
        return radius * np.cos(2.0 * _TAU * progress)
    if journey is JourneyType.FIGURE_EIGHT:
        return 2.0 * np.sin(_TAU * progress)
    if journey is JourneyType.VERTICAL:
        return np.cos(_TAU * progress)
    knots = _child(seed, 0).uniform(-2.0, 2.0, int(seconds) + 2)
    return np.interp(index / sample_rate, np.arange(knots.size, dtype=np.float64), knots)


def render_spatial_audio(
    *,
    duration_minutes: float,
    journey: JourneyType,
    base_frequency: float,
    sample_rate: int = SAMPLE_RATE,
) -> PcmWavStream:
    """Render a tone travelling between the ears along ``journey``."""
    check_sample_rate(sample_rate)
    frames = frames_for_minutes(duration_minutes, sample_rate)
    seed = immersive_seed("spatial", journey.value, base_frequency, duration_minutes)

    def blocks() -> Iterator[Signal]:
        """Yield both ears of the moving tone."""
        for start, stop in block_ranges(frames):
            index = sample_indices(start, stop).astype(np.float64)
            tone = np.sin(_TAU * base_frequency * index / sample_rate) * 0.3
            pan = np.clip(
                (source_x(journey, index, frames, sample_rate, seed) + 2.0) / 4.0, 0.0, 1.0
            )
            yield np.stack((tone * (1.0 - pan), tone * pan))

    return _measure(blocks, frames, 2, None, sample_rate)


# --- ASMR layers ----------------------------------------------------------------------

FilterKind = Literal["lowpass", "highpass", "bandpass"]


def _filtered_noise(
    seed: np.random.SeedSequence,
    order: int,
    cutoff: float | tuple[float, float],
    kind: FilterKind,
    sample_rate: int,
) -> Layer:
    """Return Gaussian noise through a two-pass Butterworth filter."""
    noise = GaussianNoise(seed)
    butterworth = ButterworthFilter(order, cutoff, kind, sample_rate)
    return lambda start, stop: butterworth.apply(noise(start, stop))


def _with_events(base: Layer, events: EventTrain) -> Layer:
    """Return ``base`` with ``events`` added."""

    def layer(start: int, stop: int) -> Signal:
        """Render the base and add the events that reach this block."""
        block = base(start, stop)
        events.add_to(block, start, stop)
        return block

    return layer


def _event_seed(seed: np.random.SeedSequence, index: int) -> np.random.Generator:
    """Return the generator of event ``index``, independent of the schedule's own draws."""
    return _child(seed, 1_000_000 + index)


def tapping_layer(
    seed: np.random.SeedSequence, frames: int, sample_rate: int, intensity: float
) -> Layer:
    """Return the tapping trigger: resampled decaying noise taps at a varying interval."""
    length = int(0.02 * sample_rate)
    schedule = _child(seed, 0)
    starts: list[int] = []
    pitches: list[float] = []
    position = 0
    interval = int(0.3 * sample_rate)
    while position < frames - length:
        starts.append(position)
        pitches.append(0.8 + 0.4 * float(schedule.random()))
        position += int(interval * (0.7 + 0.6 * float(schedule.random())))
    decay = np.exp(-np.linspace(0.0, 10.0, length))

    def tap(index: int) -> Signal:
        """Render tap ``index``."""
        raw = _event_seed(seed, index).standard_normal(length) * decay
        stretched = np.interp(
            np.linspace(0.0, length, int(length * pitches[index])),
            np.arange(length, dtype=np.float64),
            raw,
        )
        return stretched[:length] * intensity * 0.5

    lengths = np.array([min(length, int(length * pitch)) for pitch in pitches], dtype=np.int64)
    events = EventTrain(np.asarray(starts, dtype=np.int64), lengths, tap)
    return _with_events(lambda start, stop: np.zeros(stop - start), events)


def scratching_layer(seed: np.random.SeedSequence, sample_rate: int, intensity: float) -> Layer:
    """Return the scratching trigger: 1–8 kHz noise at full level half of each 0.5 s cycle."""
    noise = _filtered_noise(seed, 2, (1000.0, 8000.0), "bandpass", sample_rate)

    def layer(start: int, stop: int) -> Signal:
        """Render the scratching block."""
        t = sample_indices(start, stop) / sample_rate
        movement = 0.3 + 0.7 * (np.sin(_TAU * 2.0 * t) > 0)
        block: Signal = noise(start, stop) * movement * intensity * 0.3
        return block

    return layer


def _tone_events(
    seed: np.random.SeedSequence,
    frames: int,
    sample_rate: int,
    count: int,
    margin_seconds: float,
    seconds: float,
    shape: Callable[[Signal, float, float], Signal],
) -> EventTrain:
    """Place ``count`` synthesised events; ``shape(t, u, v)`` renders one from two uniforms."""
    length = int(seconds * sample_rate)
    starts, values = _uniform_positions(seed, count, frames, int(margin_seconds * sample_rate))
    t = np.linspace(0.0, seconds, length)

    def event(index: int) -> Signal:
        """Render event ``index`` from its two uniforms."""
        return shape(t, float(values[index, 0]), float(values[index, 1]))

    return EventTrain(starts, np.full(starts.size, length, dtype=np.int64), event)


def water_layer(
    seed: np.random.SeedSequence, frames: int, sample_rate: int, intensity: float
) -> Layer:
    """Return the water trigger: noise low-passed at 2 kHz with five drops a second."""
    base = _filtered_noise(child_seed(seed, 7), 3, 2000.0, "lowpass", sample_rate)
    drops = _tone_events(
        seed,
        frames,
        sample_rate,
        int(frames / sample_rate * 5),
        0.1,
        0.05,
        lambda t, u, _v: np.sin(_TAU * (500.0 + 300.0 * u) * t) * np.exp(-t * 50.0) * 0.3,
    )
    return _scaled(_with_events(base, drops), intensity * 0.5)


def _chirp(t: Signal, frequency: float) -> Signal:
    """Return the original's 0.15 s rising bird chirp under a ``sin²`` envelope."""
    rising = np.sin(_TAU * frequency * t * (1.0 + 0.5 * t))
    return np.asarray(rising * np.sin(np.pi * t / 0.15) ** 2, dtype=np.float64)


def nature_layer(
    seed: np.random.SeedSequence, frames: int, sample_rate: int, intensity: float
) -> Layer:
    """Return the nature trigger: wind low-passed at 800 Hz with a chirp every 5 s."""
    wind = _filtered_noise(child_seed(seed, 7), 2, 800.0, "lowpass", sample_rate)
    chirps = _tone_events(
        seed,
        frames,
        sample_rate,
        int(frames / sample_rate / 5),
        0.2,
        0.15,
        lambda t, u, _v: _chirp(t, 2000.0 + 1000.0 * u) * 0.1,
    )
    with_chirps = _with_events(wind, chirps)

    def layer(start: int, stop: int) -> Signal:
        """Render the nature block swelling at 0.1 Hz."""
        t = sample_indices(start, stop) / sample_rate
        return with_chirps(start, stop) * (0.5 + 0.5 * np.sin(_TAU * 0.1 * t)) * intensity * 0.5

    return layer


def rain_layer(
    seed: np.random.SeedSequence, frames: int, sample_rate: int, intensity: float
) -> Layer:
    """Return the rain trigger: noise low-passed at 6 kHz with twenty drops a second."""
    base = _scaled(_filtered_noise(child_seed(seed, 7), 2, 6000.0, "lowpass", sample_rate), 0.25)
    drops = _tone_events(
        seed,
        frames,
        sample_rate,
        int(frames / sample_rate * 20),
        0.02,
        0.015,
        lambda t, u, v: (
            np.sin(_TAU * (1200.0 + 2800.0 * u) * t) * np.exp(-t * 300.0) * (0.3 + 0.7 * v)
        ),
    )
    return _scaled(_with_events(base, drops), intensity * 0.5)


def whisper_layer(
    seed: np.random.SeedSequence, frames: int, sample_rate: int, intensity: float
) -> Layer:
    """Return the whisper trigger: band-passed breath noise shaped into syllables and phrases."""
    breath = _filtered_noise(child_seed(seed, 7), 2, (1200.0, 6000.0), "bandpass", sample_rate)
    schedule = _child(seed, 0)
    starts: list[int] = []
    lengths: list[int] = []
    levels: list[float] = []
    position = 0
    while position < frames:
        for _ in range(int(schedule.integers(4, 11))):
            length = int((0.15 + 0.2 * schedule.random()) * sample_rate)
            starts.append(position)
            lengths.append(length)
            levels.append(0.6 + 0.4 * float(schedule.random()))
            position += length + int((0.05 + 0.15 * schedule.random()) * sample_rate)
        position += int((0.8 + 1.2 * schedule.random()) * sample_rate)

    def syllable(index: int) -> Signal:
        """Render syllable ``index``'s envelope."""
        envelope: Signal = np.sin(np.pi * np.arange(lengths[index]) / lengths[index]) ** 2
        return envelope * levels[index]

    envelope = EventTrain(
        np.asarray(starts, dtype=np.int64), np.asarray(lengths, dtype=np.int64), syllable
    )

    def layer(start: int, stop: int) -> Signal:
        """Render the whisper block."""
        shape = np.zeros(stop - start)
        envelope.add_to(shape, start, stop)
        return breath(start, stop) * shape * intensity * 0.6

    return layer


def fire_layer(
    seed: np.random.SeedSequence, frames: int, sample_rate: int, intensity: float
) -> Layer:
    """Return the fire trigger: low brown rumble with crackles and pops."""
    brown = BrownNoiseStream(int(seed.generate_state(1, np.uint64)[0]))
    rumble = ButterworthFilter(2, 400.0, "lowpass", sample_rate)
    seconds = frames / sample_rate
    crackle_seed, pop_seed = child_seed(seed, 7), child_seed(seed, 8)
    crackle_starts, crackle_values = _uniform_positions(
        crackle_seed, int(seconds * 8), frames, int(0.01 * sample_rate)
    )
    pop_starts, pop_values = _uniform_positions(
        pop_seed, int(seconds * 0.5), frames, int(0.02 * sample_rate)
    )
    crackle_lengths = (sample_rate * (0.002 + 0.006 * crackle_values[:, 0])).astype(np.int64)
    pop_length = int(0.015 * sample_rate)

    def crackle(index: int) -> Signal:
        """Render crackle ``index``: differenced noise with a fast decay."""
        length = int(crackle_lengths[index])
        burst = np.diff(_event_seed(crackle_seed, index).standard_normal(length + 1))
        level = 0.2 + 0.8 * float(crackle_values[index, 1])
        return np.asarray(burst * np.exp(-np.linspace(0.0, 6.0, length)) * level, dtype=np.float64)

    def pop(index: int) -> Signal:
        """Render pop ``index``: a louder noise burst."""
        burst = _event_seed(pop_seed, index).standard_normal(pop_length)
        level = 1.0 + 0.5 * float(pop_values[index, 1])
        return np.asarray(
            burst * np.exp(-np.linspace(0.0, 4.0, pop_length)) * level, dtype=np.float64
        )

    crackles = EventTrain(crackle_starts, crackle_lengths, crackle)
    pops = EventTrain(pop_starts, np.full(pop_starts.size, pop_length, dtype=np.int64), pop)

    def layer(start: int, stop: int) -> Signal:
        """Render the fire block."""
        block = rumble.apply(brown.take(stop - start)) * 0.5
        crackles.add_to(block, start, stop)
        pops.add_to(block, start, stop)
        return block * intensity * 0.5

    return layer


def asmr_layer(
    trigger: ASMRTrigger,
    seed: np.random.SeedSequence,
    frames: int,
    sample_rate: int,
    intensity: float,
) -> Layer:
    """Return the layer of one ASMR trigger at ``intensity``."""
    if trigger is ASMRTrigger.TAPPING:
        return tapping_layer(seed, frames, sample_rate, intensity)
    if trigger is ASMRTrigger.SCRATCHING:
        return scratching_layer(seed, sample_rate, intensity)
    if trigger is ASMRTrigger.WATER:
        return water_layer(seed, frames, sample_rate, intensity)
    if trigger is ASMRTrigger.RAIN:
        return rain_layer(seed, frames, sample_rate, intensity)
    if trigger is ASMRTrigger.WHISPER:
        return whisper_layer(seed, frames, sample_rate, intensity)
    if trigger is ASMRTrigger.NATURE:
        return nature_layer(seed, frames, sample_rate, intensity)
    return fire_layer(seed, frames, sample_rate, intensity)


def render_asmr(
    *,
    duration_minutes: float,
    trigger: ASMRTrigger,
    intensity: float,
    sample_rate: int = SAMPLE_RATE,
) -> PcmWavStream:
    """Render a mono ASMR trigger peaking at ``0.8 × intensity``."""
    check_sample_rate(sample_rate)
    frames = frames_for_minutes(duration_minutes, sample_rate)
    seed = immersive_seed("asmr", trigger.value, duration_minutes, intensity)

    def blocks() -> Iterator[Signal]:
        """Yield the trigger, the same in both ears."""
        layer = asmr_layer(trigger, seed, frames, sample_rate, intensity)
        for start, stop in block_ranges(frames):
            yield layer(start, stop)[np.newaxis, :]

    return _measure(blocks, frames, 1, 0.8 * intensity, sample_rate)


# --- journeys -------------------------------------------------------------------------

StereoLayer = Callable[[int, int], Signal]


def _panned_events(
    seed: np.random.SeedSequence,
    frames: int,
    sample_rate: int,
    count: int,
    margin_seconds: float,
    seconds: float,
    tone: Callable[[Signal, float], Signal],
    level: float,
) -> EventTrain:
    """Place stereo events whose second uniform is the pan (0 left, 1 right)."""
    return _tone_events(
        seed,
        frames,
        sample_rate,
        count,
        margin_seconds,
        seconds,
        lambda t, u, v: np.stack((tone(t, u) * (1.0 - v), tone(t, u) * v)) * level,
    )


def _octave_pink_scaled(seed: np.random.SeedSequence, level: float) -> Layer:
    """Return the octave pink noise scaled like the original's normalised layer."""
    return _scaled(OctavePink(seed), level / (LAYER_PEAK_SIGMAS * OctavePink.SIGMA))


def forest_journey(seed: np.random.SeedSequence, frames: int, sample_rate: int) -> StereoLayer:
    """Return the forest scene."""
    seeds = [child_seed(seed, 10 + layer) for layer in range(8)]
    wind = _octave_pink_scaled(seeds[0], 0.15)
    birds = []
    for bird in range(5):
        x = 3.0 * np.cos(bird / 5 * _TAU)
        delay = int(x * 0.0001 * sample_rate)
        layer = nature_layer(seeds[1 + bird], frames, sample_rate, _JOURNEY_ASMR_INTENSITY)
        birds.append((layer, DelayLine(abs(delay)), delay > 0))
    leaves = scratching_layer(seeds[6], sample_rate, _JOURNEY_ASMR_INTENSITY)
    stream = water_layer(seeds[7], frames, sample_rate, _JOURNEY_ASMR_INTENSITY)

    def scene(start: int, stop: int) -> Signal:
        """Render the forest block."""
        common = wind(start, stop) + leaves(start, stop) * 0.5
        left, right = common.copy(), common.copy()
        for layer, delay, left_delayed in birds:
            sound = layer(start, stop) * 0.3
            late = delay(sound)
            left += late if left_delayed else sound
            right += sound if left_delayed else late
        water = stream(start, stop) * 0.3
        return np.stack((left + water, right + water * 0.8))

    return scene


def ocean_journey(seed: np.random.SeedSequence, frames: int, sample_rate: int) -> StereoLayer:
    """Return the ocean scene."""
    brown_seed, gull_seed = child_seed(seed, 10), child_seed(seed, 11)
    brown = BrownNoiseStream(int(brown_seed.generate_state(1, np.uint64)[0]))
    gulls = _panned_events(
        gull_seed,
        frames,
        sample_rate,
        int(frames / sample_rate / 15),
        0.5,
        0.3,
        lambda t, u: (
            np.sin(_TAU * (1500.0 + 500.0 * u) * t * (1.0 + 0.3 * np.sin(20.0 * t)))
            * np.exp(-t * 5.0)
        ),
        0.2,
    )

    def scene(start: int, stop: int) -> Signal:
        """Render the ocean block."""
        t = sample_indices(start, stop) / sample_rate
        waves = brown.take(stop - start) * 0.5 * (0.3 + 0.7 * np.sin(_TAU * t / 6.0) ** 2)
        block = np.stack((waves, waves))
        gulls.add_to(block, start, stop)
        return block

    return scene


def space_journey(seed: np.random.SeedSequence, frames: int, sample_rate: int) -> StereoLayer:
    """Return the space scene."""
    twinkles = _panned_events(
        seed,
        frames,
        sample_rate,
        int(frames / sample_rate / 3),
        0.5,
        0.4,
        lambda t, u: np.sin(_TAU * (800.0 + 400.0 * u) * t) * np.sin(np.pi * t / 0.4) ** 2,
        0.15,
    )

    def scene(start: int, stop: int) -> Signal:
        """Render the space block."""
        t = sample_indices(start, stop) / sample_rate
        drone = np.sin(_TAU * 50.0 * t) * (0.5 + 0.5 * np.sin(_TAU * 0.02 * t)) * 0.3
        left, right = drone.copy(), drone.copy()
        for order in range(5):
            shimmer = np.sin(_TAU * 500.0 * (order + 1) * t) * (0.1 / (order + 1))
            shimmer = shimmer * (0.5 + 0.5 * np.sin(_TAU * (0.05 + 0.02 * order) * t))
            spread = np.sin(0.03 * order * t)
            left += shimmer * (0.5 + 0.5 * spread)
            right += shimmer * (0.5 - 0.5 * spread)
        block = np.stack((left, right))
        twinkles.add_to(block, start, stop)
        return block

    return scene


def temple_journey(seed: np.random.SeedSequence, frames: int, sample_rate: int) -> StereoLayer:
    """Return the temple scene."""
    ambience = _octave_pink_scaled(seed, 0.05)
    bell_length = int(5 * sample_rate)
    bell_count = int(frames / sample_rate / 30)
    bell_starts = np.array(
        [int((index + 0.5) * 30 * sample_rate) for index in range(bell_count)], dtype=np.int64
    )
    bell_starts = bell_starts[bell_starts < frames]
    bell_t = np.linspace(0.0, 5.0, bell_length)
    bell_wave = np.sin(_TAU * 528.0 * bell_t) * np.exp(-bell_t * 0.5) * 0.4
    bells = EventTrain(
        bell_starts,
        np.full(bell_starts.size, bell_length, dtype=np.int64),
        lambda _index: bell_wave,
    )

    def scene(start: int, stop: int) -> Signal:
        """Render the temple block."""
        t = sample_indices(start, stop) / sample_rate
        bowl = (
            np.sin(_TAU * 432.0 * t)
            + 0.5 * np.sin(_TAU * 864.0 * t)
            + 0.25 * np.sin(_TAU * 1296.0 * t)
        )
        mono = bowl * (0.3 + 0.7 * np.sin(_TAU * t / 10.0) ** 2) * 0.3 + ambience(start, stop)
        bells.add_to(mono, start, stop)
        return np.stack((mono, mono))

    return scene


_ECHOES = ((0.0, 1.0), (0.18, 0.5), (0.37, 0.3), (0.61, 0.18))


def cave_journey(seed: np.random.SeedSequence, frames: int, sample_rate: int) -> StereoLayer:
    """Return the cave scene."""
    rumble_seed, drip_seed = child_seed(seed, 10), child_seed(seed, 11)
    brown = BrownNoiseStream(int(rumble_seed.generate_state(1, np.uint64)[0]))
    rumble = ButterworthFilter(2, 150.0, "lowpass", sample_rate)
    drip_length = int(0.06 * sample_rate)
    total = int((_ECHOES[-1][0] + 0.06) * sample_rate) + 1

    def drip(t: Signal, u: float) -> Signal:
        """Render one drip and its echoes over the event window."""
        tone = np.zeros(t.size)
        local = np.arange(drip_length) / sample_rate
        wave = np.sin(_TAU * (600.0 + 900.0 * u) * local) * np.exp(-local * 60.0)
        for delay, gain in _ECHOES:
            offset = int(delay * sample_rate)
            tone[offset : offset + drip_length] += wave * gain
        return tone

    drips = _panned_events(
        drip_seed,
        frames,
        sample_rate,
        int(frames / sample_rate * 0.7),
        total / sample_rate,
        total / sample_rate,
        drip,
        0.35,
    )

    def scene(start: int, stop: int) -> Signal:
        """Render the cave block."""
        t = sample_indices(start, stop) / sample_rate
        breath = 0.6 + 0.4 * np.sin(_TAU * t / 12.0) ** 2
        drone = (np.sin(_TAU * 55.0 * t) * 0.25 + np.sin(_TAU * 82.5 * t) * 0.12) * breath
        mono = drone + rumble.apply(brown.take(stop - start)) * 0.3
        block = np.stack((mono, mono))
        drips.add_to(block, start, stop)
        return block

    return scene


def mountain_journey(seed: np.random.SeedSequence, frames: int, sample_rate: int) -> StereoLayer:
    """Return the mountain scene."""
    wind_seed, bird_seed = child_seed(seed, 10), child_seed(seed, 11)
    pink = _octave_pink_scaled(wind_seed, 1.0)
    wind_filter = ButterworthFilter(2, 1200.0, "lowpass", sample_rate)
    birds = _panned_events(
        bird_seed,
        frames,
        sample_rate,
        int(frames / sample_rate / 20),
        0.2,
        0.15,
        lambda t, u: _chirp(t, 2000.0 + 1000.0 * u),
        0.12,
    )

    def scene(start: int, stop: int) -> Signal:
        """Render the mountain block."""
        t = sample_indices(start, stop) / sample_rate
        gust = 0.4 + 0.6 * (0.5 + 0.5 * np.sin(_TAU * 0.05 * t)) * (
            0.5 + 0.5 * np.sin(_TAU * 0.013 * t)
        )
        wind = wind_filter.apply(pink(start, stop)) * gust * 0.5
        tone = np.sin(_TAU * 65.0 * t) * (0.5 + 0.5 * np.sin(_TAU * 0.01 * t)) * 0.1
        mono = wind + tone
        block = np.stack((mono, mono))
        birds.add_to(block, start, stop)
        return block

    return scene


_JOURNEYS: dict[JourneyTheme, Callable[[np.random.SeedSequence, int, int], StereoLayer]] = {
    JourneyTheme.FOREST: forest_journey,
    JourneyTheme.OCEAN: ocean_journey,
    JourneyTheme.SPACE: space_journey,
    JourneyTheme.TEMPLE: temple_journey,
    JourneyTheme.CAVE: cave_journey,
    JourneyTheme.MOUNTAIN: mountain_journey,
}


def render_journey(
    *,
    duration_minutes: float,
    theme: JourneyTheme,
    intensity: float,
    sample_rate: int = SAMPLE_RATE,
) -> PcmWavStream:
    """Render a themed stereo journey peaking at ``intensity / 1.2``."""
    check_sample_rate(sample_rate)
    frames = frames_for_minutes(duration_minutes, sample_rate)
    seed = immersive_seed("journey", theme.value, duration_minutes)

    def blocks() -> Iterator[Signal]:
        """Yield both ears of the scene."""
        scene = _JOURNEYS[theme](seed, frames, sample_rate)
        for start, stop in block_ranges(frames):
            yield scene(start, stop)

    return _measure(blocks, frames, 2, intensity / 1.2, sample_rate)


__all__ = [
    "LAYER_PEAK_SIGMAS",
    "MIN_SAMPLE_RATE",
    "SAMPLE_RATE",
    "ASMRTrigger",
    "DelayLine",
    "DifferencedNoise",
    "GaussianNoise",
    "GreyNoise",
    "JourneyTheme",
    "JourneyType",
    "NoiseColour",
    "OctavePink",
    "asmr_layer",
    "check_sample_rate",
    "child_seed",
    "frames_for_minutes",
    "immersive_seed",
    "inverse_a_weighting",
    "noise_layer",
    "render_asmr",
    "render_colored_noise",
    "render_journey",
    "render_spatial_audio",
    "source_x",
    "wav_bytes",
]
