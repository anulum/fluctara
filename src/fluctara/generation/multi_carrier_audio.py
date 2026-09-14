# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multi-carrier session renderer
"""Block renderer for the legacy ``POST /generate-multicarrier`` route.

The sound follows the CCW Standalone multi-carrier engine (``multi_carrier_engine.py``):
up to eight carriers, each with its own beat, summed into a stereo session. It is
computed block by block, so memory does not grow with duration. Where the original was
unfinished or misbehaved, the rendering differs as stated below.

Carriers
    A binaural carrier plays ``sin(2π f t + φ)`` in the left ear and
    ``sin(2π (f + beat) t + φ)`` in the right. An isochronic carrier plays
    ``sin(2π f t + φ)`` in both ears, gated by a pulse that is on for ``duty_cycle`` of
    each beat period. A hybrid carrier is 0.6 of the binaural and 0.4 of the isochronic
    carrier. A carrier's level is ``amplitude × weight × master_amplitude``.

Mixing strategies (weights are normalised so they sum to the number of carriers)
    ``golden``: weight ``1 / (1 + 0.1 log2(f / f_min))``, phases at multiples of the golden
    angle ``2π (1 − 1/φ)`` with φ = 1.61803398875. ``harmonic``: weight
    ``1 / max(1, round(f / f_min))``, all phases zero. ``fibonacci``: the first Fibonacci
    numbers in reverse carrier order, golden-angle phases. ``adaptive``: equal weights,
    golden-angle phases. A single carrier has weight one and phase zero.

Session
    With ``use_session_phases`` the mix fades in over ``ramp_in_seconds`` as
    ``½ (1 − cos(π k / (n − 1)))`` and out over ``ramp_out_seconds`` as its mirror.
    Finally both channels share one scale so the loudest sample equals
    ``master_amplitude``.

Deviations from the original
    * Time is ``k / sample_rate``. The original spread the samples over the duration with
      ``linspace``, which stretched every frequency by ``N / (N − 1)``.
    * Disabled carriers take no part in weights and phases; the original counted them.
    * Pulse edges are raised-cosine ramps 5 ms wide centred on each pulse boundary, and a
      pulse shorter than its ramps is attenuated rather than cut. The original overwrote
      the samples around each edge with a full ramp, which left steps where edges were
      closer than 5 ms and did not smooth the first pulse.
    * A fade longer than the render is shortened to the render, and overlapping fades
      multiply; the original skipped any fade not shorter than the render.
    * Habituation drift, which the original declared but never applied, is a FLUCTARA
      design: after 20 minutes each beat varies as ``beat × (1 + d sin(2π (t − 20 min) / 300 s))``
      with ``d = drift_percent / 100``, integrated so its phase stays continuous.
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from enum import StrEnum

import numpy as np

from fluctara.audio.block_render import Signal, block_ranges, frame_count, sample_times
from fluctara.audio.pcm_stream import BitDepth, PcmWavStream

#: The original's golden ratio constant.
PHI = 1.61803398875
GOLDEN_ANGLE = 2.0 * math.pi * (1.0 - 1.0 / PHI)
HYBRID_BINAURAL_SHARE = 0.6
HYBRID_ISOCHRONIC_SHARE = 0.4
#: Width of a pulse edge ramp, centred on the pulse boundary.
EDGE_SECONDS = 0.005
DRIFT_ONSET_SECONDS = 20 * 60.0
DRIFT_PERIOD_SECONDS = 300.0


class CarrierKind(StrEnum):
    """How one carrier is delivered."""

    BINAURAL = "binaural"
    ISOCHRONIC = "isochronic"
    HYBRID = "hybrid"


class MixingStrategy(StrEnum):
    """How carrier weights and starting phases are chosen."""

    GOLDEN = "golden"
    HARMONIC = "harmonic"
    FIBONACCI = "fibonacci"
    ADAPTIVE = "adaptive"


@dataclass(frozen=True)
class SessionCarrier:
    """One enabled carrier of a session."""

    carrier_hz: float
    beat_hz: float
    kind: CarrierKind
    amplitude: float
    duty_cycle: float


@dataclass(frozen=True)
class SessionSettings:
    """Everything a multi-carrier session render depends on."""

    carriers: tuple[SessionCarrier, ...]
    duration_minutes: float
    sample_rate: int
    bit_depth: BitDepth
    strategy: MixingStrategy
    master_amplitude: float
    #: Beat drift depth in percent after 20 minutes; 0 when habituation prevention is off.
    drift_percent: float
    use_session_phases: bool
    ramp_in_seconds: float
    ramp_out_seconds: float


def _golden_phases(count: int) -> list[float]:
    """Return the original's golden-angle starting phases."""
    return [(GOLDEN_ANGLE * index) % (2.0 * math.pi) for index in range(count)]


def _normalised(weights: Sequence[float]) -> list[float]:
    """Scale ``weights`` so they sum to their count."""
    total = sum(weights)
    return [weight / total * len(weights) for weight in weights]


def mixing_weights(
    frequencies: Sequence[float], strategy: MixingStrategy
) -> tuple[list[float], list[float]]:
    """Return each carrier's amplitude weight and starting phase for ``strategy``."""
    count = len(frequencies)
    if count == 0:
        raise ValueError("a session needs at least one enabled carrier")
    lowest = min(frequencies)
    if strategy is MixingStrategy.HARMONIC:
        weights = [1.0 / max(1.0, round(frequency / lowest)) for frequency in frequencies]
        return _normalised(weights), [0.0] * count
    if count == 1:
        return [1.0], [0.0]
    if strategy is MixingStrategy.FIBONACCI:
        sequence = [1, 1]
        while len(sequence) < count:
            sequence.append(sequence[-1] + sequence[-2])
        weights = [float(value) for value in reversed(sequence[:count])]
        return _normalised(weights), _golden_phases(count)
    if strategy is MixingStrategy.ADAPTIVE:
        return [1.0] * count, _golden_phases(count)
    weights = [1.0 / (1.0 + 0.1 * math.log2(frequency / lowest)) for frequency in frequencies]
    return _normalised(weights), _golden_phases(count)


def drift_cycles(t: Signal, beat_hz: float, drift_percent: float) -> Signal:
    """Return the extra beat cycles the habituation drift adds by time ``t``."""
    depth = drift_percent / 100.0
    elapsed = np.maximum(t - DRIFT_ONSET_SECONDS, 0.0)
    angle = 2.0 * np.pi * elapsed / DRIFT_PERIOD_SECONDS
    return beat_hz * depth * DRIFT_PERIOD_SECONDS / (2.0 * np.pi) * (1.0 - np.cos(angle))


def drift_rate(t: Signal, beat_hz: float, drift_percent: float) -> Signal:
    """Return the drifting beat frequency at time ``t``."""
    depth = drift_percent / 100.0
    elapsed = np.maximum(t - DRIFT_ONSET_SECONDS, 0.0)
    return beat_hz * (1.0 + depth * np.sin(2.0 * np.pi * elapsed / DRIFT_PERIOD_SECONDS))


def _ramp(progress: Signal) -> Signal:
    """Return ``½ (1 − cos(π p))`` for ``p`` clipped to ``[0, 1]``."""
    return 0.5 * (1.0 - np.cos(np.pi * np.clip(progress, 0.0, 1.0)))


def pulse_gate(cycles: Signal, rate_hz: Signal, duty_cycle: float) -> Signal:
    """Return the smoothed on/off gate of a pulse train.

    ``cycles`` counts beat periods since the start and ``rate_hz`` is the beat frequency at
    each sample. Pulse ``j`` is on from cycle ``j`` to ``j + duty_cycle``; each boundary is
    a raised-cosine ramp ``EDGE_SECONDS`` wide centred on it. The gate is the largest of the
    previous, current and next pulse, so it is continuous across period boundaries.
    """
    half = 0.5 * EDGE_SECONDS * rate_hz
    within = cycles - np.floor(cycles)
    gate = np.zeros_like(within)
    for offset in (-1.0, 0.0, 1.0):
        position = within - offset
        rise = _ramp((position + half) / (2.0 * half))
        fall = _ramp((duty_cycle + half - position) / (2.0 * half))
        np.maximum(gate, np.minimum(rise, fall), out=gate)
    return gate


def session_fade(start: int, stop: int, frames: int, ramp_in: int, ramp_out: int) -> Signal:
    """Return the session fade of samples ``start`` to ``stop``; fades shorten to the render."""
    index = np.arange(start, stop, dtype=np.float64)
    gain = np.ones(stop - start, dtype=np.float64)
    ramp_in = min(ramp_in, frames)
    ramp_out = min(ramp_out, frames)
    if ramp_in > 0:
        head = index < ramp_in
        span = max(ramp_in - 1, 1)
        gain[head] *= 0.5 * (1.0 - np.cos(np.pi * index[head] / span))
    if ramp_out > 0:
        tail = index >= frames - ramp_out
        span = max(ramp_out - 1, 1)
        position = index[tail] - (frames - ramp_out)
        gain[tail] *= 0.5 * (1.0 + np.cos(np.pi * position / span))
    return gain


def _carrier_block(
    carrier: SessionCarrier,
    level: float,
    phase: float,
    t: Signal,
    settings: SessionSettings,
) -> tuple[Signal, Signal]:
    """Return one carrier's left and right samples at times ``t``."""
    drift = settings.drift_percent
    base = np.sin(2.0 * np.pi * carrier.carrier_hz * t + phase)
    left = np.zeros_like(t)
    right = np.zeros_like(t)
    if carrier.kind is not CarrierKind.ISOCHRONIC:
        share = HYBRID_BINAURAL_SHARE if carrier.kind is CarrierKind.HYBRID else 1.0
        beat_phase = (
            2.0
            * np.pi
            * ((carrier.carrier_hz + carrier.beat_hz) * t + drift_cycles(t, carrier.beat_hz, drift))
        )
        left += level * share * base
        right += level * share * np.sin(beat_phase + phase)
    if carrier.kind is not CarrierKind.BINAURAL:
        share = HYBRID_ISOCHRONIC_SHARE if carrier.kind is CarrierKind.HYBRID else 1.0
        cycles = carrier.beat_hz * t + drift_cycles(t, carrier.beat_hz, drift)
        gate = pulse_gate(cycles, drift_rate(t, carrier.beat_hz, drift), carrier.duty_cycle)
        pulsed = level * share * base * gate
        left += pulsed
        right += pulsed
    return left, right


def render_multi_carrier(settings: SessionSettings) -> PcmWavStream:
    """Render the stereo multi-carrier session described by ``settings``."""
    if not settings.carriers:
        raise ValueError("a session needs at least one enabled carrier")
    frames = frame_count(settings.duration_minutes * 60.0, settings.sample_rate)
    weights, phases = mixing_weights(
        [carrier.carrier_hz for carrier in settings.carriers], settings.strategy
    )
    ramp_in = int(settings.ramp_in_seconds * settings.sample_rate)
    ramp_out = int(settings.ramp_out_seconds * settings.sample_rate)

    def blocks() -> Iterator[Signal]:
        """Yield both ears of the session, faded."""
        for start, stop in block_ranges(frames):
            t = sample_times(start, stop, settings.sample_rate)
            left = np.zeros(stop - start, dtype=np.float64)
            right = np.zeros(stop - start, dtype=np.float64)
            for carrier, weight, phase in zip(settings.carriers, weights, phases, strict=True):
                level = carrier.amplitude * weight * settings.master_amplitude
                carrier_left, carrier_right = _carrier_block(carrier, level, phase, t, settings)
                left += carrier_left
                right += carrier_right
            if settings.use_session_phases:
                fade = session_fade(start, stop, frames, ramp_in, ramp_out)
                left *= fade
                right *= fade
            yield np.stack((left, right))

    return PcmWavStream.measure(
        sample_rate=settings.sample_rate,
        frame_count=frames,
        channels=2,
        peak=settings.master_amplitude,
        linked=True,
        blocks=blocks,
        bit_depth=settings.bit_depth,
    )


__all__ = [
    "DRIFT_ONSET_SECONDS",
    "DRIFT_PERIOD_SECONDS",
    "EDGE_SECONDS",
    "GOLDEN_ANGLE",
    "PHI",
    "CarrierKind",
    "MixingStrategy",
    "SessionCarrier",
    "SessionSettings",
    "drift_cycles",
    "drift_rate",
    "mixing_weights",
    "pulse_gate",
    "render_multi_carrier",
    "session_fade",
]
