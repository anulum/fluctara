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

* Vagal rhythms below the audible band (1 Hz, 10 Hz and 25 Hz) are delivered as
  amplitude modulation of an audible 500 Hz carrier. The original pure sine tones at
  those frequencies are inaudible and not reproduced by ordinary headphones.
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

GAMMA_HZ = 40.0
VAGUS_MODES = ("ssp_inspired", "low_frequency", "anti_stress", "anti_inflammatory")
TINNITUS_PROTOCOLS = ("notched_music", "residual_inhibition", "masking", "neuromodulation")

#: Carrier that makes sub-audio vagal rhythms audible (centre of the voice-prosody band).
VAGAL_CARRIER_HZ = 500.0
#: Masking level of the original engine, used as the output peak of masking sounds.
MASKING_LEVEL = 0.3

_RAMP_SECONDS = 30.0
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


def render_vagus(
    *, duration_seconds: float, mode: str, intensity: float, sample_rate: int = 44_100
) -> PcmWavStream:
    """Render a vagal stimulation pattern whose output peak is ``intensity``.

    ``ssp_inspired``: 500 Hz swelling at 0.1 Hz. ``low_frequency``: 500 Hz modulated at 1 Hz.
    ``anti_stress``: 500 Hz modulated by a rhythm gliding 25 ± 1.5 Hz every 10 s.
    ``anti_inflammatory``: 500 Hz modulated at 10 Hz, sounding one second in two.
    """
    if mode not in VAGUS_MODES:
        raise ValueError(f"mode must be one of {VAGUS_MODES}")
    if not (math.isfinite(intensity) and 0.0 < intensity <= 1.0):
        raise ValueError("intensity must be greater than 0 and at most 1")
    frames = frame_count(duration_seconds, sample_rate)

    def render(start: int, stop: int) -> Signal:
        """Return the vagal pattern for one sample range."""
        t = sample_times(start, stop, sample_rate)
        carrier = np.sin(2 * np.pi * VAGAL_CARRIER_HZ * t)
        if mode == "ssp_inspired":
            envelope = 0.5 * (1.0 + np.sin(2 * np.pi * 0.1 * t))
        elif mode == "low_frequency":
            envelope = 0.5 * (1.0 + np.sin(2 * np.pi * 1.0 * t))
        elif mode == "anti_stress":
            # Instantaneous rhythm 25 + 1.5·sin(2π·0.1t) Hz, integrated in closed form.
            phase = 2 * np.pi * 25.0 * t + (1.5 / 0.1) * (1.0 - np.cos(2 * np.pi * 0.1 * t))
            envelope = 0.5 * (1.0 + np.sin(phase))
        else:
            gate = (np.sin(2 * np.pi * 0.5 * t) > 0).astype(np.float64)
            envelope = 0.5 * (1.0 + np.sin(2 * np.pi * 10.0 * t)) * gate
        result: Signal = (carrier * envelope)[np.newaxis, :]
        return result

    return PcmWavStream.measure(
        sample_rate=sample_rate,
        frame_count=frames,
        channels=1,
        peak=intensity,
        blocks=faded_closed_form(render, frames, _ramp(sample_rate)),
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
    """Silence ``noise`` outside the first 10 s of every 30 s cycle."""
    burst = int(_BURST_SECONDS * sample_rate)
    cycle = int(_CYCLE_SECONDS * sample_rate)
    start = 0
    for block in noise:
        position = np.arange(start, start + block.size) % cycle
        start += block.size
        yield np.where(position < burst, block, 0.0)


__all__ = [
    "GAMMA_HZ",
    "MASKING_LEVEL",
    "TINNITUS_PROTOCOLS",
    "VAGAL_CARRIER_HZ",
    "VAGUS_MODES",
    "render_gamma",
    "render_hrv_guide",
    "render_tinnitus",
    "render_vagus",
]
