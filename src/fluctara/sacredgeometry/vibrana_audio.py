# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — VIBRANA audio renderer
"""Block renderer for ``POST /api/v1/vibrana/audio``.

The render depends only on its request: the mode and field strength are parameters, not
the shared engine state that ``/configure`` changes for every caller. Signals follow
:meth:`fluctara.sacredgeometry.visualizer.SacredGeometryVisualizer.generate_audio`:

* A mode whose base frequency is below 20 Hz is a binaural beat at that frequency on a
  carrier twenty times higher, both ears at 0.8. The visualizer applied this only to the
  theurgic, meditation and creativity modes and played the focus mode's 14 Hz and
  18 Hz as inaudible tones; the focus mode now follows the same rule.
* Other modes mix their base (0.5) and harmonic (0.3) tones in both ears with the rules
  of the compiled multi-carrier mixer the visualizer used (:mod:`fluctara.audio.carrier_mix`):
  field strength over √2, relative equal-loudness gains, golden-angle phases and a 2 s
  raised-cosine fade at each end.

Samples keep their rendered level; nothing is normalised.
"""

from __future__ import annotations

from collections.abc import Iterator

import numpy as np

from fluctara.audio.block_render import Signal, block_ranges, frame_count, sample_times
from fluctara.audio.carrier_mix import golden_phase, mixer_ramp_gain, relative_loudness_gains
from fluctara.audio.pcm_stream import BitDepth, BlockFactory, PcmWavStream
from fluctara.sacredgeometry.visualizer import MODE_FREQUENCIES, SacredGeometryMode

#: Below this base frequency a mode is delivered as a binaural beat.
AUDIBLE_FLOOR_HZ = 20.0
BINAURAL_AMPLITUDE = 0.8
MIX_RAMP_SECONDS = 2.0


def binaural_frequencies(mode: SacredGeometryMode) -> tuple[float, float] | None:
    """Return ``(carrier_hz, beat_hz)`` for a binaural mode, or ``None`` for a tone mix."""
    base = MODE_FREQUENCIES[mode]["base"]
    if base >= AUDIBLE_FLOOR_HZ:
        return None
    return base * AUDIBLE_FLOOR_HZ, base


def _binaural_blocks(carrier: float, beat: float, frames: int, sample_rate: int) -> BlockFactory:
    """Build the block factory of a binaural beat at ``beat`` Hz on ``carrier`` Hz."""

    def blocks() -> Iterator[Signal]:
        """Yield both ears of the beat."""
        for start, stop in block_ranges(frames):
            t = sample_times(start, stop, sample_rate)
            yield BINAURAL_AMPLITUDE * np.stack(
                (np.sin(2 * np.pi * carrier * t), np.sin(2 * np.pi * (carrier + beat) * t))
            )

    return blocks


def _mixed_blocks(
    base: float, harmonic: float, field_strength: float, frames: int, sample_rate: int
) -> BlockFactory:
    """Build the block factory of the faded base-and-harmonic mix in both ears."""
    ramp = int(MIX_RAMP_SECONDS * sample_rate)
    weight = field_strength / np.sqrt(2.0)
    base_gain, harmonic_gain = relative_loudness_gains((base, harmonic))
    carriers = [
        (0.5 * weight * base_gain, base, golden_phase(0)),
        (0.3 * weight * harmonic_gain, harmonic, golden_phase(1)),
    ]

    def blocks() -> Iterator[Signal]:
        """Yield the mix, identical in both ears."""
        for start, stop in block_ranges(frames):
            t = sample_times(start, stop, sample_rate)
            tones = sum(
                amplitude * np.sin(2 * np.pi * frequency * t + phase)
                for amplitude, frequency, phase in carriers
            )
            mono = tones * mixer_ramp_gain(start, stop, frames, ramp)
            yield np.stack((mono, mono))

    return blocks


def render_vibrana(
    *,
    mode: SacredGeometryMode,
    field_strength: float,
    duration_seconds: float,
    sample_rate: int,
    bit_depth: BitDepth,
) -> PcmWavStream:
    """Render the stereo VIBRANA sound of ``mode``."""
    if not 0.0 <= field_strength <= 1.0:
        raise ValueError("field_strength must be between 0 and 1")
    frames = frame_count(duration_seconds, sample_rate)
    beat = binaural_frequencies(mode)
    frequencies = MODE_FREQUENCIES[mode]
    blocks = (
        _binaural_blocks(beat[0], beat[1], frames, sample_rate)
        if beat is not None
        else _mixed_blocks(
            frequencies["base"], frequencies["harmonic"], field_strength, frames, sample_rate
        )
    )
    return PcmWavStream.measure(
        sample_rate=sample_rate,
        frame_count=frames,
        channels=2,
        peak=None,
        blocks=blocks,
        bit_depth=bit_depth,
    )


__all__ = [
    "AUDIBLE_FLOOR_HZ",
    "BINAURAL_AMPLITUDE",
    "MIX_RAMP_SECONDS",
    "binaural_frequencies",
    "render_vibrana",
]
