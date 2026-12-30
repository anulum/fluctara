# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Multichannel transducer renderer
"""Block renderer for the legacy ``POST /generate-multichannel`` routes.

The channels follow the CCW Standalone multi-channel engine (``multi_channel_engine.py``):
a binaural pair for the ears, one mono channel per body-region transducer and one mono
channel per ultrasonic array element. Every channel is its own WAV in a stored ZIP archive
with a ``manifest.json``, and every WAV is computed block by block, so memory does not grow
with duration. These are signals for transducers; nothing here establishes an effect of
body-region, element or layer targeting.

Ears (``ears_stereo.wav``, request sample rate)
    Left ``master sin(2π f t)``, right ``master sin(2π (f + beat) t)``.

Body channels (``bc_<node>_<i>.wav``, request sample rate)
    The modulation frequency is the channel's ``modulation_hz``, replaced by the target
    SCPN layer's frequency when a layer is set (the channel's own layer, else the
    request's), then multiplied by the element's harmonic ratio when ``element_harmonics``
    is on and the channel names an element. Waveforms of the carrier ``f``: ``sine``;
    ``triangle`` ``2 |2 frac(f t) − 1| − 1``; ``square`` ``sign(sin 2π f t)``; ``sawtooth``
    ``2 frac(f t) − 1``; ``isochronic`` a sine gated on for the first half of each
    modulation period; ``am`` a sine; ``fm`` a sine whose frequency swings
    ``± 5 %`` of the carrier at the modulation frequency. Every waveform except
    ``isochronic`` and ``fm`` is multiplied by ``½ (1 + sin 2π m t)``. The level is
    ``amplitude × master_amplitude``. Triangle, square and sawtooth are computed directly,
    as in the original, not band-limited, so their upper harmonics fold back below the
    Nyquist frequency.

Ultrasonic channels (``us_<node>_<i>.wav``, 192 kHz)
    ``sin(2π u t) × ½ (1 + sin 2π m t)`` at ``amplitude × master_amplitude``.

Every channel fades in over ``ramp_in_seconds`` and out over ``ramp_out_seconds`` at its
own sample rate (:func:`fluctara.generation.multi_carrier_audio.session_fade`). WAVs use
the request's bit depth.

Deviations from the original
    * Time is ``k / sample_rate``; the original's ``linspace`` stretched every frequency.
    * WAV files are valid at the requested bit depth; the original wrote 32-bit float
      samples under a PCM header, which players decode as noise.
    * ``fm`` is frequency modulation; the original played a plain amplitude-modulated sine.
    * Isochronic body pulses have 5 ms raised-cosine edges
      (:func:`fluctara.generation.multi_carrier_audio.pulse_gate`); the original switched
      them on and off between two samples.
    * A fade longer than a channel is shortened to it, and overlapping fades multiply.
    * The original's acupuncture database was never loaded, so ``acupuncture_modulation``
      changed nothing; it still changes nothing.
    * The manifest lists files and signal parameters only; the original's timings and
      per-channel peak and RMS values are not repeated, since the WAVs carry them.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from enum import StrEnum

import numpy as np

from fluctara.audio.block_render import Signal, block_ranges, frame_count, sample_times
from fluctara.audio.pcm_stream import BitDepth, PcmWavStream, fits_wav, wav_content_length
from fluctara.audio.zip_stream import ArchiveEntry, StoredZipStream
from fluctara.generation.multi_carrier_audio import pulse_gate, session_fade

ULTRASONIC_SAMPLE_RATE = 192_000
#: Frequency swing of the ``fm`` waveform as a fraction of the carrier.
FM_DEVIATION = 0.05
PHI = 1.61803398875

#: Body-region nodes with the original's default carrier and TCM element.
METATRON_NODES: dict[str, tuple[float, str]] = {
    "core_torso": (256.0, "Earth"),
    "head_crown": (936.0, "Fire"),
    "upper_limb_proximal": (528.0, "Metal"),
    "upper_limb_distal": (639.0, "Metal"),
    "pelvis_root": (396.0, "Water"),
    "lower_limb_proximal": (417.0, "Water"),
    "lower_limb_distal": (741.0, "Wood"),
}
#: Harmonic ratio each TCM element applies to a channel's modulation frequency.
ELEMENT_HARMONIC_RATIOS: dict[str, float] = {
    "Wood": PHI,
    "Fire": 2.0,
    "Earth": 1.5,
    "Metal": PHI**2,
    "Water": 3.0,
}
#: Modulation frequency of each SCPN target layer.
SCPN_LAYER_FREQUENCIES: dict[str, float] = {
    "L1": 40.0,
    "L2": 10.0,
    "L3": 7.83,
    "L4": 4.0,
    "L5": 2.0,
    "L6": 1.0,
    "L7": 0.5,
    "L8": 0.25,
    "L9": 0.125,
    "L10": 0.0625,
    "L11": 0.03125,
    "L12": 0.01,
    "L13": 136.1,
    "L14": 432.0,
    "L15": 528.0,
    "L16": PHI,
}
#: The original full-body ultrasonic array.
FULL_BODY_ULTRASONIC_HZ = (20_000.0, 25_000.0, 30_000.0, 35_000.0, 40_000.0, 45_000.0, 50_000.0)


class Waveform(StrEnum):
    """Waveform of a body-region transducer channel."""

    SINE = "sine"
    TRIANGLE = "triangle"
    SQUARE = "square"
    SAWTOOTH = "sawtooth"
    ISOCHRONIC = "isochronic"
    AM = "am"
    FM = "fm"


@dataclass(frozen=True)
class BodyChannel:
    """One enabled body-region channel with its resolved modulation frequency."""

    name: str
    carrier_hz: float
    modulation_hz: float
    amplitude: float
    waveform: Waveform


@dataclass(frozen=True)
class UltrasonicChannel:
    """One enabled ultrasonic array channel."""

    name: str
    ultrasonic_hz: float
    modulation_hz: float
    amplitude: float


@dataclass(frozen=True)
class MultichannelSettings:
    """Everything a multichannel render depends on."""

    ear_enabled: bool
    ear_carrier_hz: float
    ear_beat_hz: float
    body: tuple[BodyChannel, ...]
    ultrasonic: tuple[UltrasonicChannel, ...]
    duration_minutes: float
    sample_rate: int
    bit_depth: BitDepth
    master_amplitude: float
    ramp_in_seconds: float
    ramp_out_seconds: float


def body_modulation_hz(
    modulation_hz: float, layer: str | None, element: str | None, element_harmonics: bool
) -> float:
    """Return a body channel's modulation frequency after layer and element targeting."""
    resolved = SCPN_LAYER_FREQUENCIES[layer] if layer is not None else modulation_hz
    if element_harmonics and element is not None:
        resolved *= ELEMENT_HARMONIC_RATIOS[element]
    return resolved


def body_waveform(waveform: Waveform, carrier_hz: float, modulation_hz: float, t: Signal) -> Signal:
    """Return a body channel's unit-level waveform at times ``t``."""
    cycles = carrier_hz * t
    if waveform is Waveform.TRIANGLE:
        shape = 2.0 * np.abs(2.0 * (cycles - np.floor(cycles)) - 1.0) - 1.0
    elif waveform is Waveform.SQUARE:
        shape = np.sign(np.sin(2.0 * np.pi * cycles))
    elif waveform is Waveform.SAWTOOTH:
        shape = 2.0 * (cycles - np.floor(cycles)) - 1.0
    elif waveform is Waveform.ISOCHRONIC:
        rate = np.full_like(t, modulation_hz)
        return np.sin(2.0 * np.pi * cycles) * pulse_gate(modulation_hz * t, rate, 0.5)
    elif waveform is Waveform.FM:
        swing = FM_DEVIATION * carrier_hz / modulation_hz
        return np.sin(
            2.0 * np.pi * cycles + swing * (1.0 - np.cos(2.0 * np.pi * modulation_hz * t))
        )
    else:
        shape = np.sin(2.0 * np.pi * cycles)
    body: Signal = shape * 0.5 * (1.0 + np.sin(2.0 * np.pi * modulation_hz * t))
    return body


def ultrasonic_waveform(ultrasonic_hz: float, modulation_hz: float, t: Signal) -> Signal:
    """Return an ultrasonic channel's unit-level waveform at times ``t``."""
    return (
        np.sin(2.0 * np.pi * ultrasonic_hz * t)
        * 0.5
        * (1.0 + np.sin(2.0 * np.pi * modulation_hz * t))
    )


@dataclass(frozen=True)
class Stem:
    """One WAV of the archive: its file name, length, rate, width and unit renderer."""

    name: str
    frames: int
    sample_rate: int
    output_channels: int
    render: Callable[[Signal], Signal]


def _body_render(body: BodyChannel, master: float) -> Callable[[Signal], Signal]:
    """Return the renderer of one body channel at its level."""

    def render(t: Signal) -> Signal:
        """Return the channel's samples at times ``t``."""
        waveform = body_waveform(body.waveform, body.carrier_hz, body.modulation_hz, t)
        return body.amplitude * master * waveform

    return render


def _ultrasonic_render(element: UltrasonicChannel, master: float) -> Callable[[Signal], Signal]:
    """Return the renderer of one ultrasonic channel at its level."""

    def render(t: Signal) -> Signal:
        """Return the channel's samples at times ``t``."""
        waveform = ultrasonic_waveform(element.ultrasonic_hz, element.modulation_hz, t)
        return element.amplitude * master * waveform

    return render


def _ear_render(settings: MultichannelSettings) -> Callable[[Signal], Signal]:
    """Return the renderer of the binaural ear pair."""
    master = settings.master_amplitude
    left_hz = settings.ear_carrier_hz
    right_hz = settings.ear_carrier_hz + settings.ear_beat_hz

    def render(t: Signal) -> Signal:
        """Return both ears at times ``t``."""
        return np.stack(
            (
                master * np.sin(2.0 * np.pi * left_hz * t),
                master * np.sin(2.0 * np.pi * right_hz * t),
            )
        )

    return render


def stems(settings: MultichannelSettings) -> list[Stem]:
    """Return every WAV of a multichannel render in archive order, ears first."""
    seconds = settings.duration_minutes * 60.0
    frames = frame_count(seconds, settings.sample_rate)
    planned: list[Stem] = []
    if settings.ear_enabled:
        planned.append(
            Stem("ears_stereo.wav", frames, settings.sample_rate, 2, _ear_render(settings))
        )
    for body in settings.body:
        planned.append(
            Stem(
                f"{body.name}.wav",
                frames,
                settings.sample_rate,
                1,
                _body_render(body, settings.master_amplitude),
            )
        )
    ultrasonic_frames = frame_count(seconds, ULTRASONIC_SAMPLE_RATE)
    for element in settings.ultrasonic:
        planned.append(
            Stem(
                f"{element.name}.wav",
                ultrasonic_frames,
                ULTRASONIC_SAMPLE_RATE,
                1,
                _ultrasonic_render(element, settings.master_amplitude),
            )
        )
    return planned


def oversized_stems(settings: MultichannelSettings) -> list[str]:
    """Return the names of WAVs that would exceed the 4 GiB RIFF size limit."""
    return [
        stem.name
        for stem in stems(settings)
        if not fits_wav(stem.frames, stem.output_channels, settings.bit_depth)
    ]


def _measured(stem: Stem, settings: MultichannelSettings) -> PcmWavStream:
    """Return the measured WAV of ``stem`` with the session fades."""
    ramp_in = int(settings.ramp_in_seconds * stem.sample_rate)
    ramp_out = int(settings.ramp_out_seconds * stem.sample_rate)

    def blocks() -> Iterator[Signal]:
        """Yield the faded channel block by block."""
        for start, stop in block_ranges(stem.frames):
            t = sample_times(start, stop, stem.sample_rate)
            fade = session_fade(start, stop, stem.frames, ramp_in, ramp_out)
            yield np.atleast_2d(stem.render(t) * fade)

    return PcmWavStream.measure(
        sample_rate=stem.sample_rate,
        frame_count=stem.frames,
        channels=stem.output_channels,
        output_channels=1 if stem.output_channels == 1 else 2,
        peak=None,
        blocks=blocks,
        bit_depth=settings.bit_depth,
    )


def manifest(settings: MultichannelSettings) -> bytes:
    """Return the archive's ``manifest.json``: every file with its signal parameters."""
    document = {
        "version": "1.0",
        "duration_seconds": settings.duration_minutes * 60.0,
        "bit_depth": settings.bit_depth,
        "master_amplitude": settings.master_amplitude,
        "ramp_in_seconds": settings.ramp_in_seconds,
        "ramp_out_seconds": settings.ramp_out_seconds,
        "ear_channels": {
            "enabled": settings.ear_enabled,
            "carrier_hz": settings.ear_carrier_hz,
            "beat_hz": settings.ear_beat_hz,
            "sample_rate": settings.sample_rate,
        },
        "body_channels": [
            {
                "file": f"{body.name}.wav",
                "carrier_hz": body.carrier_hz,
                "modulation_hz": body.modulation_hz,
                "amplitude": body.amplitude,
                "waveform": body.waveform.value,
                "sample_rate": settings.sample_rate,
            }
            for body in settings.body
        ],
        "ultrasonic_channels": [
            {
                "file": f"{element.name}.wav",
                "ultrasonic_hz": element.ultrasonic_hz,
                "modulation_hz": element.modulation_hz,
                "amplitude": element.amplitude,
                "sample_rate": ULTRASONIC_SAMPLE_RATE,
            }
            for element in settings.ultrasonic
        ],
        "files": [stem.name for stem in stems(settings)],
    }
    return json.dumps(document, indent=2, sort_keys=True).encode()


def archive_length(settings: MultichannelSettings) -> int:
    """Return the exact size of the render's ZIP archive without rendering it."""
    entries = [
        ArchiveEntry(
            stem.name,
            wav_content_length(stem.frames, stem.output_channels, settings.bit_depth),
            tuple,
        )
        for stem in stems(settings)
    ]
    entries.append(ArchiveEntry("manifest.json", len(manifest(settings)), tuple))
    return StoredZipStream(entries).content_length


def render_multichannel(settings: MultichannelSettings) -> StoredZipStream:
    """Render every channel of ``settings`` as a stored ZIP of WAVs and a manifest.

    Parameters
    ----------
    settings : MultichannelSettings
        Studio configuration for the render.

    Returns
    -------
    StoredZipStream
        Streamed archive of the rendered channels.

    Raises
    ------
    ValueError
        No channel is enabled, or a WAV would exceed the 4 GiB RIFF size limit.
    """
    planned = stems(settings)
    if not planned:
        raise ValueError("a multichannel render needs at least one enabled channel")
    entries: list[ArchiveEntry] = []
    for stem in planned:
        stream = _measured(stem, settings)
        entries.append(ArchiveEntry(stem.name, stream.content_length, stream.iter_bytes))
    document = manifest(settings)
    entries.append(ArchiveEntry("manifest.json", len(document), lambda: (document,)))
    return StoredZipStream(entries)


__all__ = [
    "ELEMENT_HARMONIC_RATIOS",
    "FM_DEVIATION",
    "FULL_BODY_ULTRASONIC_HZ",
    "METATRON_NODES",
    "SCPN_LAYER_FREQUENCIES",
    "ULTRASONIC_SAMPLE_RATE",
    "BodyChannel",
    "MultichannelSettings",
    "Stem",
    "UltrasonicChannel",
    "Waveform",
    "body_modulation_hz",
    "archive_length",
    "body_waveform",
    "manifest",
    "oversized_stems",
    "render_multichannel",
    "stems",
    "ultrasonic_waveform",
]
