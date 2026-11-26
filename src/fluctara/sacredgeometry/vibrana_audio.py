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

Both follow one carrier rule, :func:`fluctara.sacredgeometry.visualizer.mode_signal`:

* A mode whose base frequency is below 20 Hz is a binaural beat at that frequency on a
  carrier that is the base raised by whole octaves into 100–1000 Hz (the cosmic-octave
  band), both ears at 0.8: theurgic 7.83 Hz on 125.28 Hz, meditation 4 Hz on 128 Hz,
  focus 14 Hz on 112 Hz and creativity 10 Hz on 160 Hz. Earlier versions put the carrier
  twenty times higher (80 Hz for meditation), and the visualizer played the focus mode's
  14 Hz and 18 Hz as inaudible tones.
* Other modes mix their base (0.5) and harmonic (0.3) tones, each in the same octave band
  (healing 528 and 432 Hz, cosmic 136.1 and 272.2 Hz keep their frequencies), in both ears
  with the compiled multi-carrier mixer (:mod:`fluctara.audio.lut_mixer`): field strength
  over √2, relative equal-loudness gains, golden-angle phases and a 2 s raised-cosine fade
  at each end.

Both signals are exact ports of the compiled engine's wavetable generators, so every
sample equals the visualizer's whole-buffer render. Samples keep their rendered level;
nothing is normalised.
"""

from __future__ import annotations

from collections.abc import Iterator

import numpy as np

from fluctara.audio.block_render import Signal, block_ranges, frame_count
from fluctara.audio.lut_mixer import MixerCarrier, mixer_stereo
from fluctara.audio.lut_oscillator import lut_binaural
from fluctara.audio.pcm_stream import BitDepth, BlockFactory, PcmWavStream
from fluctara.sacredgeometry.visualizer import BEAT_CEILING_HZ, SacredGeometryMode, mode_signal

#: Below this base frequency a mode is delivered as a binaural beat.
AUDIBLE_FLOOR_HZ = BEAT_CEILING_HZ
BINAURAL_AMPLITUDE = 0.8
MIX_RAMP_SECONDS = 2.0


def binaural_frequencies(mode: SacredGeometryMode) -> tuple[float, float] | None:
    """Return ``(carrier_hz, beat_hz)`` for a binaural mode, or ``None`` for a tone mix."""
    signal = mode_signal(mode)
    if signal.beat_hz is None:
        return None
    return signal.carriers_hz[0], signal.beat_hz


def _binaural_blocks(carrier: float, beat: float, frames: int, sample_rate: int) -> BlockFactory:
    """Build the block factory of a binaural beat at ``beat`` Hz on ``carrier`` Hz."""

    def blocks() -> Iterator[Signal]:
        """Yield both ears of the beat."""
        for start, stop in block_ranges(frames):
            left, right = lut_binaural(
                carrier_hz=carrier,
                beat_hz=beat,
                amplitude=BINAURAL_AMPLITUDE,
                phase_offset=0.0,
                sample_rate=sample_rate,
                start=start,
                stop=stop,
            )
            yield np.stack((left, right)).astype(np.float64)

    return blocks


def _mixed_blocks(
    base: float, harmonic: float, field_strength: float, frames: int, sample_rate: int
) -> BlockFactory:
    """Build the block factory of the faded base-and-harmonic mix in both ears."""
    carriers = (
        MixerCarrier("binaural", base, 0.0, np.float32(0.5)),
        MixerCarrier("binaural", harmonic, 0.0, np.float32(0.3)),
    )

    def blocks() -> Iterator[Signal]:
        """Yield the mix, identical in both ears."""
        for start, stop in block_ranges(frames):
            left, right = mixer_stereo(
                carriers,
                sample_rate=sample_rate,
                master_amplitude=field_strength,
                ramp_seconds=MIX_RAMP_SECONDS,
                frames=frames,
                start=start,
                stop=stop,
            )
            yield np.stack((left, right)).astype(np.float64)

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
    signal = mode_signal(mode)
    blocks = (
        _binaural_blocks(signal.carriers_hz[0], signal.beat_hz, frames, sample_rate)
        if signal.beat_hz is not None
        else _mixed_blocks(
            signal.carriers_hz[0], signal.carriers_hz[1], field_strength, frames, sample_rate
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
