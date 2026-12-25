# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Advanced sleep audio renderers
"""Block renderers for the ``/api/v3/advanced-sleep`` audio routes.

Every render is a 16-bit stereo WAV (44.1 kHz by default) whose memory does not grow
with its duration: each block is computed from its sample indices, with phases in
closed form, and noise continues from block to block. Both channels share one scale,
so the loudest sample of either equals the render's peak. Linear fades use
:func:`fluctara.audio.block_render.fade_gain`. ``t`` is the time of a sample in
seconds and ``Σ`` a running sum over samples up to and including the current one,
divided by the sample rate.

* **Sleep induction** glides from the start stage's sound to the end stage's across the
  render: carrier, binaural beat and volume move linearly sample by sample; left is
  ``sin 2πΣcarrier``, right ``sin 2πΣ(carrier + beat)``, both at the volume. The end
  stage's noise (pink for N1, wake and REM, brown for N2 and N3) rises from 0.05 to
  0.15 in both ears. Fade ``min(5 s, max(0.25 s, duration / 6))``, peak 0.32.
* **REM enhancement** is a 6 Hz binaural beat (200 Hz left, 206 Hz right) with 40 Hz
  bursts at 0.3 whose loudness follows a 6 Hz cycle in both ears. Fade
  ``min(3 s, duration / 8)``, peak 0.30.
* **Wake back to bed** is a 200 Hz carrier carrying a 10 Hz rhythm while awake and a
  6 Hz rhythm on return; across 30 s the rhythm glides linearly from 10 Hz to 6 Hz, a
  40 Hz loudness ripple of depth 0.2 fades in and the level rises from 0.2 to 0.25.
  Amplitude modulation (mono, the default) makes the rhythm the carrier's loudness;
  binaural delivery (stereo, headphones) makes it the frequency difference between the
  ears (:mod:`fluctara.audio.rhythm_delivery`). Fade 2 s, peak 0.30.
* **Power nap** is a 200 Hz binaural whose beat glides from 10 Hz to 4 Hz over the first
  quarter, holds 4 Hz over the middle half and rises to 12 Hz over the last quarter;
  volume rises from 0.1 to 0.3 during the descent and from 0.3 to 0.5 during arousal.
  Fade ``min(2 s, duration / 10)``, peak 0.30.
* **Core sleep** is a 150 Hz binaural whose beat follows 90-minute cycles of 5 min at
  6 Hz, 20 min at 4 Hz, 30 min at 2 Hz, 15 min at 4 Hz and 20 min at 8 Hz, both ears at
  0.25. Fade ``min(5 s, duration / 20)``, peak 0.28.
* **Reality check** is pink noise at 0.02 in both ears with a 3 s cue every interval:
  a sweep rising linearly from 200 Hz to 400 Hz on the left and 10 Hz higher on the
  right, at 0.1 under a ``sin²`` envelope. Fade ``min(5 s, duration / 30)``, peak 0.25.

Every partial lies at or below 410 Hz, so a render needs a sample rate above 820 Hz.
Noise seeds are digests of the request, so a request always renders the same file.
"""

from __future__ import annotations

import hashlib
import math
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
    sample_times,
)
from fluctara.audio.pcm_stream import PcmWavStream
from fluctara.audio.rhythm_delivery import deliver, delivery_channels
from fluctara.audio.stateful_dsp import BrownNoiseStream, PinkNoiseStream
from fluctara.sleep.tmr import (
    MAX_SLEEP_SESSION_SECONDS,
    MAX_SLEEP_SLICE_SECONDS,
    TMR_CUE_CATALOGUE,
    TmrCueId,
    TmrSafetyBounds,
)

SAMPLE_RATE = 44_100
#: Longest session: a longer 44.1 kHz stereo 16-bit render exceeds the 4 GiB RIFF limit.
MAX_SESSION_MINUTES = 405
HIGHEST_PARTIAL_HZ = 410.0
WAKE_BACK_TO_BED_CARRIER_HZ = 200.0
CUE_SECONDS = 3
MIN_REALITY_INTERVAL_MINUTES = 0.5
_TAU = 2.0 * np.pi
_WAV_HEADER_BYTES = 44
_BYTES_PER_FRAME = 4
_CORE_SLEEP_CYCLE = ((300, 6.0), (1200, 4.0), (1800, 2.0), (900, 4.0), (1200, 8.0))


class SleepStage(StrEnum):
    """Sleep stage whose sound an induction starts or ends with."""

    WAKE = "wake"
    N1 = "n1"
    N2 = "n2"
    N3 = "n3"
    REM = "rem"


@dataclass(frozen=True)
class StageSound:
    """Carrier and binaural beat in hertz, volume and noise colour of a sleep stage."""

    carrier: float
    beat: float
    volume: float
    noise: type[PinkNoiseStream] | type[BrownNoiseStream]


STAGE_SOUNDS: dict[SleepStage, StageSound] = {
    SleepStage.WAKE: StageSound(carrier=200.0, beat=10.0, volume=0.40, noise=PinkNoiseStream),
    SleepStage.N1: StageSound(carrier=180.0, beat=6.0, volume=0.30, noise=PinkNoiseStream),
    SleepStage.N2: StageSound(carrier=150.0, beat=4.0, volume=0.25, noise=BrownNoiseStream),
    SleepStage.N3: StageSound(carrier=100.0, beat=2.0, volume=0.20, noise=BrownNoiseStream),
    SleepStage.REM: StageSound(carrier=160.0, beat=8.0, volume=0.15, noise=PinkNoiseStream),
}


def sleep_seed(*parts: object) -> int:
    """Return the noise seed of a render named by ``parts``."""
    text = "::".join(str(part) for part in parts)
    return int.from_bytes(hashlib.sha256(text.encode("utf-8")).digest()[:8], "big")


def wav_bytes(frames: int) -> int:
    """Return the size in bytes of a 16-bit stereo WAV of ``frames`` frames."""
    return _WAV_HEADER_BYTES + frames * _BYTES_PER_FRAME


def _check_rate(sample_rate: int) -> None:
    """Refuse a sample rate whose Nyquist frequency does not exceed every partial."""
    if sample_rate <= 2.0 * HIGHEST_PARTIAL_HZ:
        raise ValueError(f"sample_rate must exceed {2.0 * HIGHEST_PARTIAL_HZ:g} Hz")


def _ramp(sample_rate: int, seconds: float) -> int:
    """Return a fade length in samples, at least one."""
    return max(1, int(sample_rate * seconds))


def _stereo(
    blocks: Callable[[], Iterator[Signal]],
    *,
    frames: int,
    channels: int,
    peak: float,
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


def frames_for_minutes(duration_minutes: float, sample_rate: int = SAMPLE_RATE) -> int:
    """Return the frames of a render lasting ``duration_minutes``."""
    return frame_count(duration_minutes * 60.0, sample_rate)


def frames_for_hours(duration_hours: float, sample_rate: int = SAMPLE_RATE) -> int:
    """Return the frames of a render lasting ``duration_hours``."""
    return frame_count(duration_hours * 3600.0, sample_rate)


def render_sleep_induction(
    *,
    duration_minutes: float,
    start_stage: SleepStage,
    end_stage: SleepStage,
    sample_rate: int = SAMPLE_RATE,
) -> PcmWavStream:
    """Render the glide from ``start_stage``'s sound to ``end_stage``'s."""
    _check_rate(sample_rate)
    duration_seconds = duration_minutes * 60.0
    frames = frames_for_minutes(duration_minutes, sample_rate)
    ramp = _ramp(sample_rate, min(5.0, max(0.25, duration_seconds / 6.0)))
    first, last = STAGE_SOUNDS[start_stage], STAGE_SOUNDS[end_stage]
    seed = sleep_seed("sleep_induction", duration_minutes, start_stage.value, end_stage.value)
    span = max(frames - 1, 1)

    def blocks() -> Iterator[Signal]:
        """Yield both ears of the induction."""
        noise = last.noise(seed)
        for start, stop in block_ranges(frames):
            index = sample_indices(start, stop)
            left_phase = _TAU * linear_running_sum(index, first.carrier, last.carrier, frames)
            beat_phase = _TAU * linear_running_sum(index, first.beat, last.beat, frames)
            left_phase /= sample_rate
            right_phase = left_phase + beat_phase / sample_rate
            progress = index / span
            volume = first.volume + (last.volume - first.volume) * progress
            bed = noise.take(stop - start) * (0.05 + 0.10 * progress)
            gain = fade_gain(start, stop, frames, ramp)
            yield np.stack(
                (
                    (np.sin(left_phase) * volume + bed) * gain,
                    (np.sin(right_phase) * volume + bed) * gain,
                )
            )

    return _stereo(blocks, frames=frames, channels=2, peak=0.32, sample_rate=sample_rate)


def render_rem_enhancement(
    *, duration_minutes: float, sample_rate: int = SAMPLE_RATE
) -> PcmWavStream:
    """Render the 6 Hz binaural beat with theta-coupled 40 Hz bursts."""
    _check_rate(sample_rate)
    duration_seconds = duration_minutes * 60.0
    frames = frames_for_minutes(duration_minutes, sample_rate)
    ramp = _ramp(sample_rate, min(3.0, duration_seconds / 8.0))

    def blocks() -> Iterator[Signal]:
        """Yield both ears of the REM enhancement."""
        for start, stop in block_ranges(frames):
            t = sample_times(start, stop, sample_rate)
            bursts = np.sin(_TAU * 40.0 * t) * ((np.sin(_TAU * 6.0 * t) + 1.0) / 2.0) * 0.3
            gain = fade_gain(start, stop, frames, ramp)
            yield np.stack(
                (
                    (np.sin(_TAU * 200.0 * t) + bursts) * gain,
                    (np.sin(_TAU * 206.0 * t) + bursts) * gain,
                )
            )

    return _stereo(blocks, frames=frames, channels=2, peak=0.30, sample_rate=sample_rate)


@dataclass(frozen=True)
class WakeBackToBedTimeline:
    """Sample counts of the wake phase, the return phase and the transition between them."""

    wake: int
    back: int
    transition: int

    @classmethod
    def of(
        cls, wake_minutes: int, return_minutes: int, sample_rate: int = SAMPLE_RATE
    ) -> WakeBackToBedTimeline:
        """Return the timeline of a wake phase and a return phase in whole minutes."""
        wake = max(1, int(wake_minutes * 60 * sample_rate))
        back = max(1, int(return_minutes * 60 * sample_rate))
        return cls(wake, back, min(wake, back, int(30 * sample_rate)))

    @property
    def frames(self) -> int:
        """Return the frames of the render: both phases overlapping by the transition."""
        return self.wake + self.back - self.transition


def _gliding_phase(t: Signal, begin: float, span: float, first: float, last: float) -> Signal:
    """Return ``2π∫f`` for a rhythm at ``first`` Hz gliding linearly to ``last`` Hz.

    The glide starts at ``begin`` seconds and lasts ``span`` seconds.
    """
    before = np.minimum(t, begin)
    during = np.clip(t - begin, 0.0, span)
    after = np.maximum(t - begin - span, 0.0)
    cycles = first * (before + during) + (last - first) * during**2 / (2.0 * span) + last * after
    return _TAU * cycles


def render_wake_back_to_bed(
    *,
    wake_minutes: int,
    return_minutes: int,
    delivery: str,
    sample_rate: int = SAMPLE_RATE,
) -> PcmWavStream:
    """Render the wake-back-to-bed rhythm on its carrier with ``delivery``."""
    _check_rate(sample_rate)
    timeline = WakeBackToBedTimeline.of(wake_minutes, return_minutes, sample_rate)
    channels = delivery_channels(
        carrier_hz=WAKE_BACK_TO_BED_CARRIER_HZ,
        delivery=delivery,
        highest_rhythm_hz=10.0,
        sample_rate=sample_rate,
    )
    frames = timeline.frames
    ramp = _ramp(sample_rate, 2.0)
    first_overlap = timeline.wake - timeline.transition
    steps = max(timeline.transition - 1, 1)

    def blocks() -> Iterator[Signal]:
        """Yield the carrier, its rhythm and its ripple."""
        for start, stop in block_ranges(frames):
            index = sample_indices(start, stop)
            t = index / sample_rate
            progress = np.clip((index - first_overlap) / steps, 0.0, 1.0)
            rhythm = _gliding_phase(t, first_overlap / sample_rate, steps / sample_rate, 10.0, 6.0)
            ripple = 1.0 - 0.1 * progress * (1.0 - np.sin(_TAU * 40.0 * t))
            level = (0.2 + 0.05 * progress) * ripple
            tone = deliver(
                t,
                carrier_hz=WAKE_BACK_TO_BED_CARRIER_HZ,
                rhythm_phase=rhythm,
                delivery=delivery,
            )
            yield tone * (level * fade_gain(start, stop, frames, ramp))

    return _stereo(blocks, frames=frames, channels=channels, peak=0.30, sample_rate=sample_rate)


@dataclass(frozen=True)
class PowerNapTimeline:
    """Sample counts of a power nap's descent, plateau and arousal."""

    descent: int
    plateau: int
    arousal: int

    @classmethod
    def of(cls, duration_minutes: int, sample_rate: int = SAMPLE_RATE) -> PowerNapTimeline:
        """Split a nap of whole minutes into a quarter, a half and the rest."""
        frames = max(1, int(duration_minutes * 60 * sample_rate))
        descent = max(1, int(frames * 0.25))
        plateau = max(1, int(frames * 0.50))
        arousal = max(1, frames - descent - plateau)
        return cls(descent, frames - descent - arousal, arousal)

    @property
    def frames(self) -> int:
        """Return the frames of the nap."""
        return self.descent + self.plateau + self.arousal

    def beat_sum(self, index: SampleIndex) -> Signal:
        """Return the running sum of the beat in hertz through each sample index."""
        descent = linear_running_sum(np.minimum(index, self.descent - 1), 10.0, 4.0, self.descent)
        plateau = 4.0 * np.clip(index - self.descent + 1, 0, self.plateau)
        into_arousal = index - self.descent - self.plateau
        arousal = linear_running_sum(np.maximum(into_arousal, 0), 4.0, 12.0, self.arousal)
        return descent + plateau + np.where(into_arousal >= 0, arousal, 0.0)

    def volume(self, index: SampleIndex) -> Signal:
        """Return the volume of each sample index."""
        descent = 0.1 + 0.2 * index / max(self.descent - 1, 1)
        arousal = 0.3 + 0.2 * (index - self.descent - self.plateau) / max(self.arousal - 1, 1)
        plateau = np.full(index.size, 0.3)
        return np.where(
            index < self.descent,
            descent,
            np.where(index < self.descent + self.plateau, plateau, arousal),
        )


def render_power_nap(*, duration_minutes: int, sample_rate: int = SAMPLE_RATE) -> PcmWavStream:
    """Render the power nap's descending, holding and rising binaural beat."""
    _check_rate(sample_rate)
    timeline = PowerNapTimeline.of(duration_minutes, sample_rate)
    frames = timeline.frames
    ramp = _ramp(sample_rate, min(2.0, duration_minutes * 60 / 10.0))

    def blocks() -> Iterator[Signal]:
        """Yield both ears of the nap."""
        for start, stop in block_ranges(frames):
            index = sample_indices(start, stop)
            carrier = _TAU * 200.0 * index / sample_rate
            beat = _TAU * timeline.beat_sum(index) / sample_rate
            volume = timeline.volume(index) * fade_gain(start, stop, frames, ramp)
            yield np.stack((np.sin(carrier) * volume, np.sin(carrier + beat) * volume))

    return _stereo(blocks, frames=frames, channels=2, peak=0.30, sample_rate=sample_rate)


def _core_sleep_beat_sum(index: SampleIndex, sample_rate: int) -> Signal:
    """Return the running sum of the core sleep beat in hertz through each sample index."""
    lengths = [int(seconds * sample_rate) for seconds, _ in _CORE_SLEEP_CYCLE]
    beats = [beat for _, beat in _CORE_SLEEP_CYCLE]
    cycle = sum(lengths)
    counted = index + 1
    whole, within = np.divmod(counted, cycle)
    total = whole.astype(np.float64) * sum(n * b for n, b in zip(lengths, beats, strict=True))
    offset = 0
    for length, beat in zip(lengths, beats, strict=True):
        total += beat * np.clip(within - offset, 0, length)
        offset += length
    return total


def render_core_sleep(*, duration_hours: float, sample_rate: int = SAMPLE_RATE) -> PcmWavStream:
    """Render the 150 Hz binaural that follows compressed 90-minute sleep cycles."""
    _check_rate(sample_rate)
    duration_seconds = duration_hours * 3600.0
    frames = frames_for_hours(duration_hours, sample_rate)
    ramp = _ramp(sample_rate, min(5.0, duration_seconds / 20.0))

    def blocks() -> Iterator[Signal]:
        """Yield both ears of the cycles."""
        for start, stop in block_ranges(frames):
            index = sample_indices(start, stop)
            carrier = _TAU * 150.0 * index / sample_rate
            beat = _TAU * _core_sleep_beat_sum(index, sample_rate) / sample_rate
            level = 0.25 * fade_gain(start, stop, frames, ramp)
            yield np.stack((np.sin(carrier) * level, np.sin(carrier + beat) * level))

    return _stereo(blocks, frames=frames, channels=2, peak=0.28, sample_rate=sample_rate)


def _reality_cue_waveform(sample_rate: int) -> Signal:
    """Build the single 3-second stereo reality-check sweep waveform."""
    length = max(1, int(CUE_SECONDS * sample_rate))
    t = np.arange(length, dtype=np.float64) / sample_rate
    top = max(float(t[-1]), 1e-6)
    sweep = _TAU * (200.0 * t + 100.0 * t**2 / top)
    envelope: Signal = np.sin(np.pi * t / top) ** 2 * 0.1
    tones: Signal = np.stack((np.sin(sweep), np.sin(sweep + _TAU * 10.0 * t)))
    return tones * envelope


def _reality_cues(frames: int, interval_minutes: float, sample_rate: int) -> ScheduledWaveforms:
    """Place the stereo sweep cue at every interval."""
    cue = _reality_cue_waveform(sample_rate)
    length = int(cue.shape[1])
    interval = max(1, int(interval_minutes * 60 * sample_rate))
    starts = np.arange(0, max(1, frames - length), interval, dtype=np.int64)
    return ScheduledWaveforms(cue[np.newaxis, :, :], starts, np.zeros(starts.size, dtype=np.int64))


def _reality_cues_for_slice(
    total_frames: int,
    start_frame: int,
    slice_frames: int,
    interval_minutes: float,
    sample_rate: int,
) -> tuple[ScheduledWaveforms, Signal, int, int]:
    """Schedule reality-check cues overlapping ``[start_frame, start_frame + slice_frames)``."""
    cue = _reality_cue_waveform(sample_rate)
    length = int(cue.shape[1])
    interval = max(1, int(interval_minutes * 60 * sample_rate))
    last_k = (max(1, total_frames - length) - 1) // interval
    first_k = max(0, (start_frame - length + interval) // interval)
    stop_k = min(last_k, (start_frame + slice_frames - 1) // interval)
    if first_k <= stop_k:
        starts = np.arange(first_k, stop_k + 1, dtype=np.int64) * interval
    else:
        starts = np.empty(0, dtype=np.int64)
    scheduled = ScheduledWaveforms(
        cue[np.newaxis, :, :], starts, np.zeros(starts.size, dtype=np.int64)
    )
    return scheduled, cue, interval, last_k


def _reality_cue_peak(
    cue: Signal,
    *,
    total_frames: int,
    interval: int,
    last_k: int,
    session_ramp: int,
) -> float:
    """Compute the full-session maximum faded reality-check cue amplitude in O(1) work."""
    cue_len = int(cue.shape[1])
    k_plateau = (session_ramp + interval - 1) // interval
    if k_plateau <= last_k and k_plateau * interval + cue_len <= total_frames - session_ramp:
        return 0.10
    candidates = {0, last_k, min(last_k, k_plateau), max(0, min(last_k, k_plateau - 1))}
    peak = 0.0
    for k in candidates:
        c_start = k * interval
        c_stop = min(total_frames, c_start + cue_len)
        faded = cue[:, : c_stop - c_start] * fade_gain(c_start, c_stop, total_frames, session_ramp)
        peak = max(peak, float(np.max(np.abs(faded))))
    return peak


def render_reality_check(
    *,
    interval_minutes: float,
    duration_hours: float,
    sample_rate: int = SAMPLE_RATE,
) -> PcmWavStream:
    """Render quiet pink noise with a sweep cue every ``interval_minutes``."""
    _check_rate(sample_rate)
    if not interval_minutes > 0.0:
        raise ValueError("interval_minutes must be positive")
    duration_seconds = duration_hours * 3600.0
    frames = frames_for_hours(duration_hours, sample_rate)
    ramp = _ramp(sample_rate, min(5.0, duration_seconds / 30.0))
    cues = _reality_cues(frames, interval_minutes, sample_rate)
    seed = sleep_seed("reality_check", interval_minutes, duration_hours)

    def blocks() -> Iterator[Signal]:
        """Yield the noise bed with its cues."""
        noise = PinkNoiseStream(seed)
        for start, stop in block_ranges(frames):
            bed = noise.take(stop - start) * 0.02
            block = np.stack((bed, bed)).astype(np.float64)
            cues.add_to(block, start, stop)
            yield block * fade_gain(start, stop, frames, ramp)

    return _stereo(blocks, frames=frames, channels=2, peak=0.25, sample_rate=sample_rate)


def _cosine_cue_envelope(index: SampleIndex, frames: int, ramp: int) -> Signal:
    """Return a symmetric half-cosine onset/offset envelope for sample indices ``index``."""
    rem = (frames - 1) - index
    onset = np.where(index < ramp, 0.5 * (1.0 - np.cos(np.pi * index / ramp)), 1.0)
    offset = np.where(rem < ramp, 0.5 * (1.0 - np.cos(np.pi * rem / ramp)), 1.0)
    return np.minimum(onset, offset)


def render_tmr_cue(
    *,
    cue_id: TmrCueId,
    bounds: TmrSafetyBounds,
    sample_rate: int = SAMPLE_RATE,
) -> PcmWavStream:
    """Render one bounded TMR acoustic cue with gentle cosine onset and offset ramps.

    Parameters
    ----------
    cue_id : TmrCueId
        Deterministic acoustic cue preset from :data:`TMR_CUE_CATALOGUE`.
    bounds : TmrSafetyBounds
        Fail-closed relative (``<= -12 dB``), absolute (``<= -24 dBFS``), and
        cosine ramp (``>= 500 ms``) safety bounds.
    sample_rate : int
        Output sample rate in hertz.
        Defaults to ``44100``.

    Returns
    -------
    PcmWavStream
        Stereo 16-bit WAV stream whose peak equals ``bounds.effective_peak_linear``.

    Raises
    ------
    ValueError
        The sampling rate is insufficient for the cue overtone.
    """
    _check_rate(sample_rate)
    checked = bounds.validate()
    spec = TMR_CUE_CATALOGUE[cue_id]
    if sample_rate <= 2.0 * spec.overtone_hz:
        raise ValueError(f"sample_rate must exceed {2.0 * spec.overtone_hz:g} Hz")
    frames = max(1, int(round((checked.duration_ms / 1000.0) * sample_rate)))
    ramp = max(1, int(round((checked.ramp_ms / 1000.0) * sample_rate)))

    def blocks() -> Iterator[Signal]:
        """Yield both stereo channels of the cosine-ramped TMR cue."""
        for start, stop in block_ranges(frames):
            index = sample_indices(start, stop)
            t = index / sample_rate
            env = _cosine_cue_envelope(index, frames, ramp)
            tone = (
                np.sin(_TAU * spec.fundamental_hz * t) + 0.35 * np.sin(_TAU * spec.overtone_hz * t)
            ) * env
            yield np.stack((tone, tone))

    return _stereo(
        blocks,
        frames=frames,
        channels=2,
        peak=checked.effective_peak_linear,
        sample_rate=sample_rate,
    )


_NOISE_TILE_SECONDS = 10


class _TiledNoiseCursor:
    """Deterministic fixed-epoch noise cursor that yields identical samples for any slice.

    Each 10-second absolute timeline tile is seeded solely from the session parameters
    and tile index, so overlapping or arbitrarily offset slices share the exact same
    noise waveform in O(slice) work without depending on slice ``start_frame``.
    """

    def __init__(
        self,
        noise_cls: type[PinkNoiseStream] | type[BrownNoiseStream],
        session_seed: int,
        sample_rate: int,
    ) -> None:
        self._noise_cls = noise_cls
        self._session_seed = session_seed
        self._tile_frames = max(1, _NOISE_TILE_SECONDS * sample_rate)
        self._tile_idx = -1
        self._stream: PinkNoiseStream | BrownNoiseStream | None = None
        self._pos = 0

    def take_range(self, abs_start: int, abs_stop: int) -> Signal:
        """Return float64 noise samples for absolute frame range ``[abs_start, abs_stop)``."""
        parts: list[Signal] = []
        cursor = abs_start
        while cursor < abs_stop:
            tile_idx, offset = divmod(cursor, self._tile_frames)
            tile_end = min(abs_stop, (tile_idx + 1) * self._tile_frames)
            if self._stream is None or tile_idx != self._tile_idx:
                self._stream = self._noise_cls(sleep_seed(self._session_seed, tile_idx))
                self._tile_idx = tile_idx
                self._pos = 0
            if offset > self._pos:
                self._stream.take(offset - self._pos)
                self._pos = offset
            count = tile_end - cursor
            parts.append(self._stream.take(count).astype(np.float64))
            self._pos += count
            cursor = tile_end
        merged = parts[0] if len(parts) == 1 else np.concatenate(parts)
        return np.clip(merged, -1.0, 1.0)


def _session_scaled_stereo(
    blocks: Callable[[], Iterator[Signal]],
    *,
    frames: int,
    channels: int,
    session_scale: float,
    target_peak: float,
    sample_rate: int,
) -> PcmWavStream:
    """Measure a slice using one fixed session-wide scale, hard-capped at ``target_peak``.

    Preserves the full session's designed level envelope across every slice instead of
    normalising quiet slices to full peak, applies the exact ``session_scale`` multiplier
    to every unclamped slice so overlapping slices remain sample-identical, and records
    the slice's true rendered peak on :attr:`PcmWavStream.peak` for response headers.
    """
    raw_max = 0.0

    def measuring() -> Iterator[Signal]:
        """Pass blocks through ``PcmWavStream.measure`` while tracking the slice peak."""
        nonlocal raw_max
        for block in blocks():
            raw_max = max(raw_max, float(np.max(np.abs(block))))
            yield block

    stream = PcmWavStream.measure(
        sample_rate=sample_rate,
        frame_count=frames,
        channels=channels,
        peak=None,
        blocks=measuring,
        linked=True,
    )
    scale = min(session_scale, target_peak / max(raw_max, 1e-12))
    actual_peak = min(target_peak, max(raw_max * scale, 1e-6))
    return PcmWavStream(
        sample_rate=stream.sample_rate,
        frame_count=stream.frame_count,
        channels=stream.channels,
        peak=actual_peak,
        scales=(scale,) * channels,
        blocks=blocks,
        bit_depth=stream.bit_depth,
        info_chunk=stream.info_chunk,
        output_channels=stream.output_channels,
    )


def render_sleep_audio_slice(
    *,
    session_type: str,
    duration_seconds: float,
    offset_seconds: float = 0.0,
    chunk_seconds: float | None = None,
    start_stage: SleepStage = SleepStage.WAKE,
    end_stage: SleepStage = SleepStage.N3,
    delivery: str = "binaural",
    interval_minutes: float = 15.0,
    sample_rate: int = SAMPLE_RATE,
) -> PcmWavStream:
    """Render a bounded phase-continuous stereo WAV slice from an up-to-8-hour sleep session.

    Every slice uses one session-wide gain scale derived from the mode's full-session
    envelope and applies only the full-session onset/offset fade so interior slice
    boundaries remain both phase-continuous and amplitude-continuous without per-slice
    fade dips or quiet-bed gain blow-up.

    Parameters
    ----------
    session_type : str
        One of ``sleep_induction``, ``rem_enhancement``, ``wbtb``, ``power_nap``,
        ``core_sleep``, or ``reality_check``.
    duration_seconds : float
        Total logical session length in seconds (``1..28800`` for 8-hour leases).
    offset_seconds : float
        Starting offset inside the logical session in seconds.
        Defaults to ``0.0``.
    chunk_seconds : float | None
        Duration of the rendered slice in seconds (``<= 60 s``). Defaults to
        ``min(duration_seconds - offset_seconds, 60.0)``.
        Optional.
    start_stage : SleepStage
        Initial stage for ``sleep_induction``.
        Defaults to ``SleepStage.WAKE``.
    end_stage : SleepStage
        Target stage for ``sleep_induction``.
        Defaults to ``SleepStage.N3``.
    delivery : str
        Carrier rhythm delivery mode for ``wbtb``.
        Defaults to ``"binaural"``.
    interval_minutes : float
        Cue repeat interval for ``reality_check``.
        Defaults to ``15.0``.
    sample_rate : int
        Output sample rate in hertz.
        Defaults to ``44100``.

    Returns
    -------
    PcmWavStream
        Measured stereo WAV stream for the requested slice whose ``peak`` attribute
        holds the slice's actual rendered linear peak amplitude.

    Raises
    ------
    ValueError
        The requested sleep audio type or slice is invalid.
    """
    _check_rate(sample_rate)
    if not (
        math.isfinite(duration_seconds) and 1.0 <= duration_seconds <= MAX_SLEEP_SESSION_SECONDS
    ):
        raise ValueError(f"duration_seconds must be within [1, {int(MAX_SLEEP_SESSION_SECONDS)}]")
    if not (math.isfinite(offset_seconds) and 0.0 <= offset_seconds < duration_seconds):
        raise ValueError("offset_seconds must lie within [0, duration_seconds)")
    remaining = duration_seconds - offset_seconds
    slice_s = remaining if chunk_seconds is None else float(chunk_seconds)
    if not (math.isfinite(slice_s) and 0.25 <= slice_s <= MAX_SLEEP_SLICE_SECONDS):
        raise ValueError(f"chunk_seconds must lie within [0.25, {MAX_SLEEP_SLICE_SECONDS:g}]")
    slice_s = min(slice_s, remaining)

    total_frames = frame_count(duration_seconds, sample_rate)
    start_frame = min(int(round(offset_seconds * sample_rate)), total_frames - 1)
    slice_frames = max(1, min(frame_count(slice_s, sample_rate), total_frames - start_frame))

    if session_type == "sleep_induction":
        first, last = STAGE_SOUNDS[start_stage], STAGE_SOUNDS[end_stage]
        span = max(total_frames - 1, 1)
        session_ramp = _ramp(sample_rate, min(5.0, max(0.25, duration_seconds / 6.0)))
        session_scale = 0.32 / max(first.volume + 0.05, last.volume + 0.15)
        seed = sleep_seed("sleep_induction_slice", total_frames, start_stage.value, end_stage.value)

        def ind_blocks() -> Iterator[Signal]:
            """Yield phase-continuous induction audio across the requested slice."""
            noise = _TiledNoiseCursor(last.noise, seed, sample_rate)
            for rel_start, rel_stop in block_ranges(slice_frames):
                abs_start = start_frame + rel_start
                abs_stop = start_frame + rel_stop
                index = sample_indices(abs_start, abs_stop)
                left_phase = _TAU * linear_running_sum(
                    index, first.carrier, last.carrier, total_frames
                )
                beat_phase = _TAU * linear_running_sum(index, first.beat, last.beat, total_frames)
                left_phase /= sample_rate
                right_phase = left_phase + beat_phase / sample_rate
                progress = index / span
                volume = first.volume + (last.volume - first.volume) * progress
                bed = noise.take_range(abs_start, abs_stop) * (0.05 + 0.10 * progress)
                gain = fade_gain(abs_start, abs_stop, total_frames, session_ramp)
                yield np.stack(
                    (
                        (np.sin(left_phase) * volume + bed) * gain,
                        (np.sin(right_phase) * volume + bed) * gain,
                    )
                )

        return _session_scaled_stereo(
            ind_blocks,
            frames=slice_frames,
            channels=2,
            session_scale=session_scale,
            target_peak=0.32,
            sample_rate=sample_rate,
        )

    if session_type == "rem_enhancement":
        session_ramp = _ramp(sample_rate, min(3.0, duration_seconds / 8.0))
        session_scale = 0.30 / 1.30

        def rem_blocks() -> Iterator[Signal]:
            """Yield phase-continuous REM enhancement audio across the requested slice."""
            for rel_start, rel_stop in block_ranges(slice_frames):
                abs_start = start_frame + rel_start
                abs_stop = start_frame + rel_stop
                t = sample_times(abs_start, abs_stop, sample_rate)
                bursts = np.sin(_TAU * 40.0 * t) * ((np.sin(_TAU * 6.0 * t) + 1.0) / 2.0) * 0.3
                gain = fade_gain(abs_start, abs_stop, total_frames, session_ramp)
                yield np.stack(
                    (
                        (np.sin(_TAU * 200.0 * t) + bursts) * gain,
                        (np.sin(_TAU * 206.0 * t) + bursts) * gain,
                    )
                )

        return _session_scaled_stereo(
            rem_blocks,
            frames=slice_frames,
            channels=2,
            session_scale=session_scale,
            target_peak=0.30,
            sample_rate=sample_rate,
        )

    if session_type == "wbtb":
        channels = delivery_channels(
            carrier_hz=WAKE_BACK_TO_BED_CARRIER_HZ,
            delivery=delivery,
            highest_rhythm_hz=10.0,
            sample_rate=sample_rate,
        )
        session_ramp = _ramp(sample_rate, 2.0)
        trans = min(max(1, total_frames // 2), int(30 * sample_rate))
        first_overlap = max(0, (total_frames - trans) // 2)
        steps = max(trans - 1, 1)
        session_scale = 0.30 / 0.25

        def wbtb_blocks() -> Iterator[Signal]:
            """Yield phase-continuous wake-back-to-bed audio across the requested slice."""
            for rel_start, rel_stop in block_ranges(slice_frames):
                abs_start = start_frame + rel_start
                abs_stop = start_frame + rel_stop
                index = sample_indices(abs_start, abs_stop)
                t = index / sample_rate
                progress = np.clip((index - first_overlap) / steps, 0.0, 1.0)
                rhythm = _gliding_phase(
                    t, first_overlap / sample_rate, steps / sample_rate, 10.0, 6.0
                )
                ripple = 1.0 - 0.1 * progress * (1.0 - np.sin(_TAU * 40.0 * t))
                level = (0.2 + 0.05 * progress) * ripple
                tone = deliver(
                    t,
                    carrier_hz=WAKE_BACK_TO_BED_CARRIER_HZ,
                    rhythm_phase=rhythm,
                    delivery=delivery,
                )
                yield tone * (level * fade_gain(abs_start, abs_stop, total_frames, session_ramp))

        return _session_scaled_stereo(
            wbtb_blocks,
            frames=slice_frames,
            channels=channels,
            session_scale=session_scale,
            target_peak=0.30,
            sample_rate=sample_rate,
        )

    if session_type == "power_nap":
        descent = max(1, int(total_frames * 0.25))
        plateau = max(1, int(total_frames * 0.50))
        arousal = max(1, total_frames - descent - plateau)
        timeline = PowerNapTimeline(descent, total_frames - descent - arousal, arousal)
        session_ramp = _ramp(sample_rate, min(2.0, duration_seconds / 10.0))
        arousal_peak = 0.3 + 0.2 * max(0.0, (arousal - session_ramp) / max(arousal - 1, 1))
        session_scale = 0.30 / arousal_peak

        def nap_blocks() -> Iterator[Signal]:
            """Yield phase-continuous power-nap audio across the requested slice."""
            for rel_start, rel_stop in block_ranges(slice_frames):
                abs_start = start_frame + rel_start
                abs_stop = start_frame + rel_stop
                index = sample_indices(abs_start, abs_stop)
                carrier = _TAU * 200.0 * index / sample_rate
                beat = _TAU * timeline.beat_sum(index) / sample_rate
                volume = timeline.volume(index) * fade_gain(
                    abs_start, abs_stop, total_frames, session_ramp
                )
                yield np.stack((np.sin(carrier) * volume, np.sin(carrier + beat) * volume))

        return _session_scaled_stereo(
            nap_blocks,
            frames=slice_frames,
            channels=2,
            session_scale=session_scale,
            target_peak=0.30,
            sample_rate=sample_rate,
        )

    if session_type == "core_sleep":
        session_ramp = _ramp(sample_rate, min(5.0, duration_seconds / 20.0))
        session_scale = 0.28 / 0.25

        def core_blocks() -> Iterator[Signal]:
            """Yield phase-continuous 90-minute core-sleep audio across the requested slice."""
            for rel_start, rel_stop in block_ranges(slice_frames):
                abs_start = start_frame + rel_start
                abs_stop = start_frame + rel_stop
                index = sample_indices(abs_start, abs_stop)
                carrier = _TAU * 150.0 * index / sample_rate
                beat = _TAU * _core_sleep_beat_sum(index, sample_rate) / sample_rate
                level = 0.25 * fade_gain(abs_start, abs_stop, total_frames, session_ramp)
                yield np.stack((np.sin(carrier) * level, np.sin(carrier + beat) * level))

        return _session_scaled_stereo(
            core_blocks,
            frames=slice_frames,
            channels=2,
            session_scale=session_scale,
            target_peak=0.28,
            sample_rate=sample_rate,
        )

    if session_type == "reality_check":
        if not (
            math.isfinite(interval_minutes) and interval_minutes >= MIN_REALITY_INTERVAL_MINUTES
        ):
            raise ValueError(f"interval_minutes must be at least {MIN_REALITY_INTERVAL_MINUTES:g}")
        cues, cue_wave, interval, last_k = _reality_cues_for_slice(
            total_frames, start_frame, slice_frames, interval_minutes, sample_rate
        )
        session_ramp = _ramp(sample_rate, min(5.0, duration_seconds / 30.0))
        cue_peak = _reality_cue_peak(
            cue_wave,
            total_frames=total_frames,
            interval=interval,
            last_k=last_k,
            session_ramp=session_ramp,
        )
        session_scale = 0.25 / (cue_peak + 0.02)
        seed = sleep_seed("reality_check_slice", total_frames, interval_minutes)

        def reality_blocks() -> Iterator[Signal]:
            """Yield pink noise and scheduled reality-check cues across the requested slice."""
            noise = _TiledNoiseCursor(PinkNoiseStream, seed, sample_rate)
            for rel_start, rel_stop in block_ranges(slice_frames):
                abs_start = start_frame + rel_start
                abs_stop = start_frame + rel_stop
                bed = noise.take_range(abs_start, abs_stop) * 0.02
                block = np.stack((bed, bed)).astype(np.float64)
                cues.add_to(block, abs_start, abs_stop)
                yield block * fade_gain(abs_start, abs_stop, total_frames, session_ramp)

        return _session_scaled_stereo(
            reality_blocks,
            frames=slice_frames,
            channels=2,
            session_scale=session_scale,
            target_peak=0.25,
            sample_rate=sample_rate,
        )

    raise ValueError(f"Unsupported sleep audio session_type: {session_type}")


__all__ = [
    "CUE_SECONDS",
    "HIGHEST_PARTIAL_HZ",
    "MAX_SESSION_MINUTES",
    "MIN_REALITY_INTERVAL_MINUTES",
    "SAMPLE_RATE",
    "STAGE_SOUNDS",
    "WAKE_BACK_TO_BED_CARRIER_HZ",
    "PowerNapTimeline",
    "SleepStage",
    "StageSound",
    "WakeBackToBedTimeline",
    "frames_for_hours",
    "frames_for_minutes",
    "render_core_sleep",
    "render_power_nap",
    "render_reality_check",
    "render_rem_enhancement",
    "render_sleep_audio_slice",
    "render_sleep_induction",
    "render_tmr_cue",
    "render_wake_back_to_bed",
    "sleep_seed",
    "wav_bytes",
]
