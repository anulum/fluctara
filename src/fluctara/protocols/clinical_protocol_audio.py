# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Clinical protocol audio renderers
"""Block renderers for the compatibility clinical-protocol audio routes.

Each renderer returns a measured :class:`~fluctara.audio.pcm_stream.PcmWavStream`, so a
render of any admitted duration holds one block of samples at a time. Sample time is
computed in float64 from the integer sample index. A float32 time in seconds is coarser
than the 44.1 kHz sample period from 256 s on (its resolution is 61 µs at twelve
minutes), which jitters oscillator phase — by up to 0.6 rad for a 3 kHz tone at twelve
minutes — and smears every tone of a long render.

Every signal is shaped by a 0.5 s linear fade at both ends and then peak-normalised per
channel. Gamma renders peak at 0.85, tinnitus renders at 0.6, HRV renders at 0.85, and
vagus renders at the level their intensity names (gentle 0.35, moderate 0.55, strong 0.75).
"""

from __future__ import annotations

import hashlib
import math
from collections.abc import Iterator

import numpy as np
import numpy.typing as npt

from fluctara.audio.block_render import (
    block_ranges,
    fade_gain,
    faded,
    faded_closed_form,
    sample_times,
    shaped_noise,
    shaping_bins,
)
from fluctara.audio.block_render import frame_count as _frames_for_seconds
from fluctara.audio.pcm_stream import PcmWavStream

GAMMA_MODULATIONS = ("continuous", "pulsed", "alternating")
VAGUS_PROTOCOLS = ("anti_stress", "anti_inflammatory", "digestive", "sleep_prep")
VAGUS_INTENSITY_PEAKS = {"gentle": 0.35, "moderate": 0.55, "strong": 0.75}
TINNITUS_PROTOCOLS = ("notched", "masking", "residual_inhibition", "neuromodulation")

#: Half-width of the band removed around the tinnitus frequency in notched noise.
NOTCH_HALF_WIDTH_HZ = 250.0

_GAMMA_CARRIER_HZ = 250.0
_VAGAL_CARRIER_HZ = 500.0
_FADE_SECONDS = 0.5
_BURST_SECONDS = 10
_CYCLE_SECONDS = 30


def frame_count(duration_minutes: float, sample_rate: int) -> int:
    """Return the number of frames rendered for ``duration_minutes`` (at least one)."""
    if not (math.isfinite(duration_minutes) and duration_minutes > 0.0):
        raise ValueError("duration_minutes must be a positive finite number")
    return _frames_for_seconds(duration_minutes * 60.0, sample_rate)


def _seed(*parts: object) -> int:
    """Derive a stable 64-bit random seed from the render parameters."""
    digest = hashlib.sha256("::".join(str(part) for part in parts).encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big")


def _fade_samples(sample_rate: int) -> int:
    """Return the length in samples of the 0.5 s fade at each end of a render."""
    return int(sample_rate * _FADE_SECONDS)


def render_gamma(
    *, duration_minutes: float, frequency: float, modulation_type: str, sample_rate: int
) -> PcmWavStream:
    """Render a stereo 40 Hz-family gamma stimulus over a 250 Hz carrier."""
    if modulation_type not in GAMMA_MODULATIONS:
        raise ValueError(f"modulation_type must be one of {GAMMA_MODULATIONS}")
    if not (math.isfinite(frequency) and 0.0 < frequency < sample_rate / 2.0):
        raise ValueError("frequency must be positive and below the Nyquist frequency")
    frames = frame_count(duration_minutes, sample_rate)
    carrier_hz = _GAMMA_CARRIER_HZ

    def render(start: int, stop: int) -> npt.NDArray[np.float64]:
        """Return the left and right gamma channels for one sample range."""
        t = sample_times(start, stop, sample_rate)
        carrier = np.sin(2 * np.pi * carrier_hz * t)
        beat = np.sin(2 * np.pi * (carrier_hz + frequency) * t)
        gamma = np.sin(2 * np.pi * frequency * t)
        if modulation_type == "continuous":
            envelope = 0.5 * (1.0 + 0.8 * gamma)
            left = 0.55 * carrier * envelope + 0.25 * carrier
            right = 0.55 * carrier * envelope + 0.25 * beat
        elif modulation_type == "pulsed":
            gate = 0.15 + 0.85 * (gamma >= 0).astype(np.float64)
            left = gate * carrier
            right = gate * beat
        else:
            half_cycles = np.floor(t * frequency) % 2
            left = (0.2 + 0.8 * (1.0 - half_cycles)) * carrier
            right = (0.2 + 0.8 * half_cycles) * beat
        return np.stack((left, right))

    return PcmWavStream.measure(
        sample_rate=sample_rate,
        frame_count=frames,
        channels=2,
        peak=0.85,
        blocks=faded_closed_form(render, frames, _fade_samples(sample_rate)),
    )


def render_vagus(
    *, duration_minutes: float, protocol: str, intensity: str, sample_rate: int
) -> PcmWavStream:
    """Render a mono vagal stimulation pattern at the peak level its intensity names."""
    if protocol not in VAGUS_PROTOCOLS:
        raise ValueError(f"protocol must be one of {VAGUS_PROTOCOLS}")
    if intensity not in VAGUS_INTENSITY_PEAKS:
        raise ValueError(f"intensity must be one of {tuple(VAGUS_INTENSITY_PEAKS)}")
    frames = frame_count(duration_minutes, sample_rate)

    def render(start: int, stop: int) -> npt.NDArray[np.float64]:
        """Return the vagal pattern for one sample range."""
        t = sample_times(start, stop, sample_rate)
        if protocol == "anti_stress":
            signal = np.sin(2 * np.pi * 500.0 * t) * (0.5 + 0.5 * np.sin(2 * np.pi * 0.1 * t))
        elif protocol == "anti_inflammatory":
            # A 10 Hz rhythm is inaudible as a tone, so it modulates an audible carrier.
            pulse = np.sin(2 * np.pi * 0.5 * t) >= 0
            rhythm = 0.5 + 0.5 * np.sin(2 * np.pi * 10.0 * t)
            signal = np.sin(2 * np.pi * _VAGAL_CARRIER_HZ * t) * rhythm * pulse
        elif protocol == "digestive":
            tremor = np.sin(2 * np.pi * 30.0 * t)
            signal = np.sin(2 * np.pi * 240.0 * t) * (0.5 + 0.5 * tremor)
        else:
            breath = 0.5 + 0.5 * np.sin(2 * np.pi * 0.08 * t - np.pi / 2)
            signal = np.sin(2 * np.pi * 180.0 * t) * breath
        return signal[np.newaxis, :]

    return PcmWavStream.measure(
        sample_rate=sample_rate,
        frame_count=frames,
        channels=1,
        peak=VAGUS_INTENSITY_PEAKS[intensity],
        blocks=faded_closed_form(render, frames, _fade_samples(sample_rate)),
    )


def render_hrv(
    *,
    duration_minutes: float,
    breathing_rate: float,
    target_coherence: float,
    sample_rate: int,
) -> PcmWavStream:
    """Render a mono breathing-paced glide whose pitch rises and falls with each breath."""
    if not (math.isfinite(breathing_rate) and breathing_rate > 0.0):
        raise ValueError("breathing_rate must be a positive finite number of breaths per minute")
    if not math.isfinite(target_coherence):
        raise ValueError("target_coherence must be finite")
    frames = frame_count(duration_minutes, sample_rate)
    breath_hz = breathing_rate / 60.0
    base_freq = 280.0 + 160.0 * (min(max(target_coherence, 0.5), 1.0) - 0.5)

    def blocks() -> Iterator[npt.NDArray[np.float64]]:
        """Yield faded blocks, carrying the accumulated oscillator phase across blocks."""
        accumulated = 0.0
        for start, stop in block_ranges(frames):
            t = sample_times(start, stop, sample_rate)
            breath_wave = 0.5 * (1.0 + np.cos(2 * np.pi * breath_hz * t + np.pi))
            running = accumulated + np.cumsum(base_freq + 90.0 * breath_wave)
            accumulated = float(running[-1])
            tone = 0.32 * np.sin(2 * np.pi * running / sample_rate)
            drone = 0.08 * np.sin(2 * np.pi * (base_freq / 2.0) * t)
            fade = fade_gain(start, stop, frames, _fade_samples(sample_rate))
            yield ((tone + drone) * fade)[np.newaxis, :]

    return PcmWavStream.measure(
        sample_rate=sample_rate, frame_count=frames, channels=1, peak=0.85, blocks=blocks
    )


def render_tinnitus(
    *,
    duration_minutes: float,
    tinnitus_frequency: float,
    protocol_type: str,
    sample_rate: int,
) -> PcmWavStream:
    """Render a mono tinnitus sound: notched noise, masking, residual inhibition or tones."""
    if protocol_type not in TINNITUS_PROTOCOLS:
        raise ValueError(f"protocol_type must be one of {TINNITUS_PROTOCOLS}")
    nyquist = sample_rate / 2.0
    if not (math.isfinite(tinnitus_frequency) and 0.0 < tinnitus_frequency < nyquist):
        raise ValueError("tinnitus_frequency must be positive and below the Nyquist frequency")
    if protocol_type == "notched" and tinnitus_frequency + NOTCH_HALF_WIDTH_HZ >= nyquist:
        raise ValueError("the notch around tinnitus_frequency must lie below the Nyquist frequency")
    frames = frame_count(duration_minutes, sample_rate)
    seed = _seed(duration_minutes, tinnitus_frequency, protocol_type, sample_rate)

    def blocks() -> Iterator[npt.NDArray[np.float64]]:
        """Yield the faded blocks of the selected tinnitus sound from a fresh generator."""
        rng = np.random.default_rng(seed)
        raw: Iterator[npt.NDArray[np.float64]]
        if protocol_type == "masking":
            raw = (rng.normal(0.0, 1.0, stop - start) for start, stop in block_ranges(frames))
        elif protocol_type == "residual_inhibition":
            raw = _residual_inhibition(frames, sample_rate, rng)
        elif protocol_type == "neuromodulation":
            raw = (
                _neuromodulation(start, stop, sample_rate, tinnitus_frequency)
                for start, stop in block_ranges(frames)
            )
        else:
            bins = shaping_bins(sample_rate)
            outside = np.abs(bins - tinnitus_frequency) > NOTCH_HALF_WIDTH_HZ
            raw = shaped_noise(frames, rng, outside.astype(np.float64))
        yield from faded(raw, frames, _fade_samples(sample_rate))

    return PcmWavStream.measure(
        sample_rate=sample_rate, frame_count=frames, channels=1, peak=0.6, blocks=blocks
    )


def _neuromodulation(
    start: int, stop: int, sample_rate: int, frequency: float
) -> npt.NDArray[np.float64]:
    """Return the tone pair at and below the tinnitus frequency, modulated at 8 Hz."""
    t = sample_times(start, stop, sample_rate)
    tones = 0.45 * np.sin(2 * np.pi * frequency * t) + 0.2 * np.sin(np.pi * frequency * t)
    result: npt.NDArray[np.float64] = tones * (0.5 + 0.5 * np.sin(2 * np.pi * 8.0 * t))
    return result


def _residual_inhibition(
    frames: int, sample_rate: int, rng: np.random.Generator
) -> Iterator[npt.NDArray[np.float64]]:
    """Yield one fixed 10 s noise burst at the start of every 30 s cycle, silence between."""
    burst = rng.normal(0.0, 1.0, int(_BURST_SECONDS * sample_rate))
    cycle = int(_CYCLE_SECONDS * sample_rate)
    for start, stop in block_ranges(frames):
        position = np.arange(start, stop) % cycle
        block = np.zeros(stop - start, dtype=np.float64)
        sounding = position < burst.size
        block[sounding] = burst[position[sounding]]
        yield block


__all__ = [
    "GAMMA_MODULATIONS",
    "NOTCH_HALF_WIDTH_HZ",
    "TINNITUS_PROTOCOLS",
    "VAGUS_INTENSITY_PEAKS",
    "VAGUS_PROTOCOLS",
    "frame_count",
    "render_gamma",
    "render_hrv",
    "render_tinnitus",
    "render_vagus",
]
