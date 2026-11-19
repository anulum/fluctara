# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Protocol generator audio
"""Audio renderers for ``/api/v1/protocols/{gamma,vagus,hrv,tinnitus}/generate``.

The signals follow the CCW Phase 36 clinical protocol engine these routes were migrated
from (``CCW_STANDALONE/ccw_application/phase36_clinical_protocols.py``); the migration
kept only peak statistics and never produced audio. Two deliberate departures, both
recorded with the owner on 2026-09-13:

* Vagal rhythms below the audible band (0.1 Hz, 1 Hz, 10 Hz and 25 Hz) are carried by
  an audible tone. The original pure sine tones at those frequencies are inaudible and
  not reproduced by ordinary headphones. The carrier is adjustable from 100 Hz to
  600 Hz (432 Hz by default) and the rhythm is delivered either as amplitude modulation
  of that carrier or binaurally, as the frequency difference between the ears
  (:mod:`fluctara.audio.rhythm_delivery`).
* Coloured noise is shaped spectrally one short frame at a time instead of filtering
  the whole signal, so memory does not grow with duration. Brown noise follows a 1/f
  amplitude slope down to 20 Hz and is flat below, where the original random walk put
  most of its energy into inaudible drift.

Every render is 44.1 kHz by default, faded linearly over up to 30 s at each end as in
the original engine, and peak-normalised; stereo gamma channels share one scale so both
ears keep the original engine's balance.
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterator

import numpy as np

from fluctara.audio.block_render import (
    Signal,
    block_ranges,
    faded,
    faded_closed_form,
    frame_count,
    sample_times,
    shaped_noise,
    shaping_bins,
)
from fluctara.audio.pcm_stream import PcmWavStream
from fluctara.audio.rhythm_delivery import DEFAULT_CARRIER_HZ, deliver, delivery_channels

GAMMA_HZ = 40.0
VAGUS_MODES = ("ssp_inspired", "low_frequency", "anti_stress", "anti_inflammatory")
TINNITUS_PROTOCOLS = ("notched_music", "residual_inhibition", "masking", "neuromodulation")

#: Fastest instantaneous vagal rhythm: the anti-stress glide reaches 25 + 1.5 Hz.
HIGHEST_VAGAL_RHYTHM_HZ = 26.5
#: Masking level of the original engine, used as the output peak of masking sounds.
MASKING_LEVEL = 0.3

_RAMP_SECONDS = 30.0
_DECLICK_EDGE_SECONDS = 0.012
_BURST_SECONDS = 10
_CYCLE_SECONDS = 30
_BROWN_FLOOR_HZ = 20.0


def _ramp(sample_rate: int) -> int:
    """Return the 30 s fade length in samples; it is clamped to half of short renders."""
    return int(_RAMP_SECONDS * sample_rate)


def _seed(*parts: object) -> int:
    """Derive a stable 64-bit random seed from the render parameters."""
    digest = hashlib.sha256("::".join(str(part) for part in parts).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


def _check_audible_below_nyquist(name: str, frequency: float, sample_rate: int) -> None:
    """Refuse a tone frequency that is not positive or cannot be carried by the sample rate."""
    if not (math.isfinite(frequency) and 0.0 < frequency < sample_rate / 2.0):
        raise ValueError(f"{name} must be positive and below the Nyquist frequency")


def render_gamma(
    *,
    duration_seconds: float,
    carrier_frequency: float,
    modulation_depth: float,
    include_binaural: bool,
    sample_rate: int = 44_100,
) -> PcmWavStream:
    """Render a carrier amplitude-modulated at 40 Hz, stereo with a 40 Hz binaural beat.

    Mono: ``carrier · ½(1 + depth · sin 2π·40t)``. Binaural: left adds the carrier and right
    adds a tone 40 Hz above it, each at 0.3 against half the modulated signal.
    """
    _check_audible_below_nyquist("carrier_frequency", carrier_frequency + GAMMA_HZ, sample_rate)
    if not (math.isfinite(modulation_depth) and 0.0 <= modulation_depth <= 1.0):
        raise ValueError("modulation_depth must be between 0 and 1")
    frames = frame_count(duration_seconds, sample_rate)

    def render(start: int, stop: int) -> Signal:
        """Return the gamma channels for one sample range."""
        t = sample_times(start, stop, sample_rate)
        carrier = np.sin(2 * np.pi * carrier_frequency * t)
        modulated = carrier * 0.5 * (1.0 + modulation_depth * np.sin(2 * np.pi * GAMMA_HZ * t))
        if not include_binaural:
            return modulated[np.newaxis, :]
        right_tone = np.sin(2 * np.pi * (carrier_frequency + GAMMA_HZ) * t)
        return np.stack((0.5 * modulated + 0.3 * carrier, 0.5 * modulated + 0.3 * right_tone))

    return PcmWavStream.measure(
        sample_rate=sample_rate,
        frame_count=frames,
        channels=2 if include_binaural else 1,
        peak=0.8,
        blocks=faded_closed_form(render, frames, _ramp(sample_rate)),
        linked=True,
    )


def vagal_rhythm(mode: str, t: Signal) -> tuple[Signal, Signal | None]:
    """Return the rhythm phase of ``mode`` at times ``t`` and its on/off gate, if any.

    ``ssp_inspired``: 0.1 Hz. ``low_frequency``: 1 Hz. ``anti_stress``: a rhythm gliding
    25 ± 1.5 Hz once every 10 s, phase ``2π·25t + 15(1 − cos 2π·0.1t)``.
    ``anti_inflammatory``: 10 Hz, gated on for 1 s in every 2 s with 12 ms raised-cosine edges.
    """
    if mode == "ssp_inspired":
        return 2 * np.pi * 0.1 * t, None
    if mode == "low_frequency":
        return 2 * np.pi * 1.0 * t, None
    if mode == "anti_stress":
        # Instantaneous rhythm 25 + 1.5·sin(2π·0.1t) Hz, integrated in closed form.
        return 2 * np.pi * 25.0 * t + (1.5 / 0.1) * (1.0 - np.cos(2 * np.pi * 0.1 * t)), None
    cycle = np.mod(t * 0.5, 1.0)
    edge = 0.5 * _DECLICK_EDGE_SECONDS
    gate = np.zeros_like(cycle)
    rise = cycle < edge
    plateau = (cycle >= edge) & (cycle <= 0.5 - edge)
    fall = (cycle > 0.5 - edge) & (cycle < 0.5)
    gate[rise] = 0.5 * (1.0 - np.cos(np.pi * cycle[rise] / edge))
    gate[plateau] = 1.0
    gate[fall] = 0.5 * (1.0 - np.cos(np.pi * (0.5 - cycle[fall]) / edge))
    return 2 * np.pi * 10.0 * t, gate


def render_vagus(
    *,
    duration_seconds: float,
    mode: str,
    intensity: float,
    carrier_hz: float = DEFAULT_CARRIER_HZ,
    delivery: str = "amplitude_modulation",
    sample_rate: int = 44_100,
) -> PcmWavStream:
    """Render a vagal stimulation pattern whose output peak is ``intensity``.

    The rhythm of ``mode`` (:func:`vagal_rhythm`) rides on a ``carrier_hz`` tone, as
    amplitude modulation (mono) or binaurally (stereo, right ear ``carrier_hz`` plus the
    rhythm). Stereo channels share one level scale, so the ears stay balanced.
    """
    if mode not in VAGUS_MODES:
        raise ValueError(f"mode must be one of {VAGUS_MODES}")
    if not (math.isfinite(intensity) and 0.0 < intensity <= 1.0):
        raise ValueError("intensity must be greater than 0 and at most 1")
    channels = delivery_channels(
        carrier_hz=carrier_hz,
        delivery=delivery,
        highest_rhythm_hz=HIGHEST_VAGAL_RHYTHM_HZ,
        sample_rate=sample_rate,
    )
    frames = frame_count(duration_seconds, sample_rate)

    def render(start: int, stop: int) -> Signal:
        """Return the vagal pattern for one sample range."""
        t = sample_times(start, stop, sample_rate)
        phase, gate = vagal_rhythm(mode, t)
        signal = deliver(t, carrier_hz=carrier_hz, rhythm_phase=phase, delivery=delivery)
        return signal if gate is None else signal * gate

    return PcmWavStream.measure(
        sample_rate=sample_rate,
        frame_count=frames,
        channels=channels,
        peak=intensity,
        blocks=faded_closed_form(render, frames, _ramp(sample_rate)),
        linked=True,
    )


def render_hrv_guide(
    *, duration_seconds: float, breathing_rate: float, sample_rate: int = 44_100
) -> PcmWavStream:
    """Render a breathing pacer: a tone gliding 300–400 Hz up on each inhale and back down.

    The pitch follows ``300 + 100 · ½(1 − cos 2π·f·t)`` with ``f = breathing_rate / 60`` Hz,
    and the output peaks at 0.3 like the original pacer.
    """
    if not (math.isfinite(breathing_rate) and breathing_rate > 0.0):
        raise ValueError("breathing_rate must be a positive finite number of breaths per minute")
    frames = frame_count(duration_seconds, sample_rate)
    breath_hz = breathing_rate / 60.0

    def phase_blocks() -> Iterator[Signal]:
        """Yield the raw pacer tone one block at a time."""
        accumulated = 0.0
        for start, stop in block_ranges(frames):
            t = sample_times(start, stop, sample_rate)
            breath_wave = 0.5 * (1.0 + np.cos(2 * np.pi * breath_hz * t + np.pi))
            running = accumulated + np.cumsum(300.0 + 100.0 * breath_wave)
            accumulated = float(running[-1])
            yield np.sin(2 * np.pi * running / sample_rate)

    def blocks() -> Iterator[Signal]:
        """Yield the faded pacer blocks."""
        return faded(phase_blocks(), frames, _ramp(sample_rate))

    return PcmWavStream.measure(
        sample_rate=sample_rate, frame_count=frames, channels=1, peak=MASKING_LEVEL, blocks=blocks
    )


def render_tinnitus(
    *,
    duration_seconds: float,
    protocol: str,
    tinnitus_frequency: float,
    notch_width: float,
    sample_rate: int = 44_100,
) -> PcmWavStream:
    """Render a tinnitus sound from coloured noise.

    ``notched_music``: pink noise with the band ``tinnitus_frequency ± notch_width / 2``
    removed, peaking at 0.6. ``masking``: pink noise. ``residual_inhibition``: 10 s of pink
    noise at the start of every 30 s cycle. ``neuromodulation``: brown noise. The last three
    peak at the original masking level, 0.3.
    """
    if protocol not in TINNITUS_PROTOCOLS:
        raise ValueError(f"protocol must be one of {TINNITUS_PROTOCOLS}")
    _check_audible_below_nyquist("tinnitus_frequency", tinnitus_frequency, sample_rate)
    if not (math.isfinite(notch_width) and notch_width > 0.0):
        raise ValueError("notch_width must be positive")
    half = notch_width / 2.0
    if protocol == "notched_music" and not (
        tinnitus_frequency - half > 0.0 and tinnitus_frequency + half < sample_rate / 2.0
    ):
        raise ValueError("the notch must lie between 0 Hz and the Nyquist frequency")
    frames = frame_count(duration_seconds, sample_rate)
    seed = _seed(duration_seconds, protocol, tinnitus_frequency, notch_width, sample_rate)
    bins = shaping_bins(sample_rate)
    positive = np.maximum(bins, bins[1])
    pink = 1.0 / np.sqrt(positive)
    pink[0] = 0.0
    if protocol == "notched_music":
        gains = pink * (np.abs(bins - tinnitus_frequency) > half)
    elif protocol == "neuromodulation":
        gains = 1.0 / np.maximum(bins, _BROWN_FLOOR_HZ)
        gains[0] = 0.0
    else:
        gains = pink

    def blocks() -> Iterator[Signal]:
        """Yield the faded blocks of the selected sound from a freshly seeded generator."""
        rng = np.random.default_rng(seed)
        noise = shaped_noise(frames, rng, gains)
        if protocol == "residual_inhibition":
            noise = _bursts(noise, frames, sample_rate)
        yield from faded(noise, frames, _ramp(sample_rate))

    return PcmWavStream.measure(
        sample_rate=sample_rate,
        frame_count=frames,
        channels=1,
        peak=0.6 if protocol == "notched_music" else MASKING_LEVEL,
        blocks=blocks,
    )


def _bursts(noise: Iterator[Signal], frames: int, sample_rate: int) -> Iterator[Signal]:
    """Shape ``noise`` into 10 s bursts with 12 ms raised-cosine edges every 30 s."""
    burst = int(_BURST_SECONDS * sample_rate)
    cycle = int(_CYCLE_SECONDS * sample_rate)
    edge = min(max(1, round(_DECLICK_EDGE_SECONDS * sample_rate)), max(1, burst // 2))
    start = 0
    for block in noise:
        position = np.arange(start, start + block.size) % cycle
        start += block.size
        envelope = np.zeros(block.size, dtype=np.float64)
        rise = position < edge
        plateau = (position >= edge) & (position <= burst - edge)
        fall = (position > burst - edge) & (position < burst)
        envelope[rise] = 0.5 * (1.0 - np.cos(np.pi * position[rise] / edge))
        envelope[plateau] = 1.0
        envelope[fall] = 0.5 * (1.0 - np.cos(np.pi * (burst - position[fall]) / edge))
        yield block * envelope


__all__ = [
    "GAMMA_HZ",
    "HIGHEST_VAGAL_RHYTHM_HZ",
    "MASKING_LEVEL",
    "TINNITUS_PROTOCOLS",
    "VAGUS_MODES",
    "render_gamma",
    "render_hrv_guide",
    "render_tinnitus",
    "render_vagus",
    "vagal_rhythm",
]
