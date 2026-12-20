# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Generator streams
"""Bounded-memory renders of the ``/api/v1/audio`` generators, identical to their whole renders.

Until 2026-09-14 these routes built each signal as whole arrays and encoded the WAV in memory:
peak memory was about 21 times the file for a stereo generator and 11 times for a mono one, so a
five-minute binaural beat at 44.1 kHz took 1.1 GB. Each function here returns a
:class:`~fluctara.audio.pcm_stream.PcmWavStream`, or a stored ZIP of them, that renders one block
at a time and writes the bytes the whole render wrote.

* Binaural, monaural, isochronic and multichannel renders use the exact NumPy ports of the
  compiled oscillators (:mod:`fluctara.audio.lut_oscillator`) on both backends. The stereo mix
  uses the engine mixer's ``generate_range`` when it is installed and its exact port
  (:mod:`fluctara.audio.lut_mixer`) otherwise; the port is several times slower for many carriers.
* Noise reads one seeded :class:`~fluctara.audio.synthesizer.NoiseStream` in blocks.
* Chaos renders continue one attractor trajectory across blocks: the engine's
  ``raw_modulation`` and ``generate_chaos_modulated_from`` when it is installed, the resumable
  :class:`~fluctara.audio.chaos.ChaosTrajectory` otherwise. A chaos modulation is normalised by
  the extremes of its whole trajectory, which a first pass finds.
"""

from __future__ import annotations

import math
from collections.abc import Iterator, Mapping, Sequence
from functools import partial
from typing import Any, Literal

import numpy as np
import numpy.typing as npt

from fluctara.audio.block_render import block_ranges, frame_count, sample_times
from fluctara.audio.carrier_mix import MixNormalisationMode, edge_samples_from_ms
from fluctara.audio.chaos import ChaosDivergence, ChaosTrajectory, _divergence_message
from fluctara.audio.lut_mixer import MixerCarrier, channel_names, mixer_carriers, mixer_stereo
from fluctara.audio.lut_oscillator import lut_binaural, lut_isochronic
from fluctara.audio.pcm_stream import BitDepth, BlockFactory, PcmWavStream, wav_content_length
from fluctara.audio.synthesizer import (
    IsochronicParams,
    NoiseColorName,
    NoiseParams,
    NoiseStream,
    engine_class,
    python_isochronic_range,
)
from fluctara.audio.zip_stream import ArchiveEntry, StoredZipStream

Signal = npt.NDArray[np.float64]
Mono = npt.NDArray[np.floating[Any]]
ChaosState = tuple[float, float, float] | None
Ear = Literal[0, 1] | None

#: A chaos modulation whose extremes are closer than this is silent, as in the engine.
CHAOS_FLAT_RANGE = 1e-9
#: Integration step of the attractor that modulates a chaos beat.
CHAOS_BEAT_DT = 0.01
#: The divisor of the chaos amplitude law ``amplitude * max(0, 1 + intensity * value / 20)``.
_CHAOS_LEVEL_DIVISOR = 20.0


def _stereo(left: Mono, right: Mono) -> Signal:
    """Stack two channels into one float64 ``(2, frames)`` block."""
    return np.stack((left, right)).astype(np.float64)


def _written(
    frames: int, sample_rate: int, blocks: BlockFactory, bit_depth: BitDepth
) -> PcmWavStream:
    """Measure a stereo block factory that is written at its rendered level."""
    return PcmWavStream.measure(
        sample_rate=sample_rate,
        frame_count=frames,
        channels=2,
        peak=None,
        blocks=blocks,
        bit_depth=bit_depth,
    )


def binaural_stream(
    *,
    carrier_hz: float,
    beat_hz: float,
    amplitude: float,
    phase_offset: float,
    duration_s: float,
    sample_rate: int,
    bit_depth: BitDepth,
) -> PcmWavStream:
    """Return a binaural beat: the left ear at ``carrier_hz``, the right ear ``beat_hz`` higher."""
    frames = frame_count(duration_s, sample_rate)

    def blocks() -> Iterator[Signal]:
        """Yield both ears block by block."""
        for start, stop in block_ranges(frames):
            left, right = lut_binaural(
                carrier_hz=carrier_hz,
                beat_hz=beat_hz,
                amplitude=amplitude,
                phase_offset=phase_offset,
                sample_rate=sample_rate,
                start=start,
                stop=stop,
            )
            yield _stereo(left, right)

    return _written(frames, sample_rate, blocks, bit_depth)


def monaural_stream(
    *,
    carrier_hz: float,
    beat_hz: float,
    amplitude: float,
    phase_offset: float,
    duration_s: float,
    sample_rate: int,
    bit_depth: BitDepth,
) -> PcmWavStream:
    """Sum both unit carriers and scale the monaural beat to peak at ``amplitude``."""
    frames = frame_count(duration_s, sample_rate)
    level = float(np.clip(amplitude, 0.0, 1.0))

    def blocks() -> Iterator[Signal]:
        """Yield the summed carriers in both channels."""
        for start, stop in block_ranges(frames):
            left, right = lut_binaural(
                carrier_hz=carrier_hz,
                beat_hz=beat_hz,
                amplitude=1.0,
                phase_offset=phase_offset,
                sample_rate=sample_rate,
                start=start,
                stop=stop,
            )
            summed = left.astype(np.float64) + right.astype(np.float64)
            if level == 0.0:
                # Scaling to silence keeps the sign of each zero, which a 32-bit file records.
                summed = summed * 0.0
            yield np.stack((summed, summed))

    return PcmWavStream.measure(
        sample_rate=sample_rate,
        frame_count=frames,
        channels=2,
        peak=None if level == 0.0 else level,
        blocks=blocks,
        linked=True,
        bit_depth=bit_depth,
    )


def isochronic_stream(
    *,
    carrier_hz: float,
    pulse_hz: float,
    amplitude: float,
    duty_cycle: float,
    edge_samples: int,
    duration_s: float,
    sample_rate: int,
    bit_depth: BitDepth,
    edge_ms: float | None = None,
) -> PcmWavStream:
    """Return an isochronic tone in both channels."""
    frames = frame_count(duration_s, sample_rate)
    resolved_edge = (
        edge_samples_from_ms(edge_ms, sample_rate) if edge_ms is not None else edge_samples
    )

    def blocks() -> Iterator[Signal]:
        """Yield the pulsed carrier in both channels."""
        for start, stop in block_ranges(frames):
            mono = lut_isochronic(
                carrier_hz=carrier_hz,
                pulse_hz=pulse_hz,
                amplitude=amplitude,
                duty_cycle=duty_cycle,
                edge_samples=resolved_edge,
                sample_rate=sample_rate,
                start=start,
                stop=stop,
            )
            yield _stereo(mono, mono)

    return _written(frames, sample_rate, blocks, bit_depth)


def noise_stream(
    *,
    color: NoiseColorName,
    amplitude: float,
    seed: int,
    duration_s: float,
    sample_rate: int,
    bit_depth: BitDepth,
) -> PcmWavStream:
    """Coloured noise from its seed in both channels."""
    frames = frame_count(duration_s, sample_rate)
    params = NoiseParams(color=color, amplitude=amplitude, seed=seed)

    def blocks() -> Iterator[Signal]:
        """Yield one fresh stream from its seed, block after block."""
        stream = NoiseStream(params, sample_rate=sample_rate)
        for start, stop in block_ranges(frames):
            mono = stream.generate(stop - start)
            yield _stereo(mono, mono)

    return _written(frames, sample_rate, blocks, bit_depth)


def mix_stream(
    carriers: Sequence[Mapping[str, object]],
    *,
    master_amplitude: float,
    ramp_seconds: float,
    duration_s: float,
    sample_rate: int,
    bit_depth: BitDepth,
    normalisation_mode: MixNormalisationMode = "rms",
) -> PcmWavStream:
    """Mix ``carriers`` in stereo using the engine mixer when installed.

    Parameters
    ----------
    carriers : Sequence[Mapping[str, object]]
        Per-carrier synthesis and mixing settings.
    master_amplitude : float
        Overall output level of the mix.
    ramp_seconds : float
        Duration in seconds of the mix level ramp.
    duration_s : float
        Length of the rendered signal in seconds.
    sample_rate : int
        Sampling frequency in hertz.
    bit_depth : BitDepth
        Sample precision used to encode the output.
    normalisation_mode : MixNormalisationMode
        Rule for scaling the combined signal.

    Returns
    -------
    PcmWavStream
        Stream of mixed PCM frames with a WAV header.

    Raises
    ------
    ValueError
        A carrier the mixer cannot read or an unknown ``normalisation_mode``.
    """
    frames = frame_count(duration_s, sample_rate)
    typed = mixer_carriers(carriers, sample_rate=sample_rate)
    if normalisation_mode not in ("rms", "peak_safe"):
        raise ValueError(
            f"unknown normalisation_mode '{normalisation_mode}': expected rms|peak_safe"
        )
    mixer_type = engine_class("RustMultiCarrierMixer")

    def engine_blocks(mixer_class: Any) -> Iterator[Signal]:
        """Yield the engine mixer's ranges, which join into its whole mix."""
        if normalisation_mode == "rms":
            mixer = mixer_class(list(carriers), sample_rate, master_amplitude, ramp_seconds)
        else:
            mixer = mixer_class(
                list(carriers), sample_rate, master_amplitude, ramp_seconds, normalisation_mode
            )
        for start, stop in block_ranges(frames):
            left, right = mixer.generate_range(frames, start, stop - start)
            yield _stereo(np.asarray(left, dtype=np.float32), np.asarray(right, dtype=np.float32))

    def blocks() -> Iterator[Signal]:
        """Yield the mix block by block."""
        for start, stop in block_ranges(frames):
            left, right = mixer_stereo(
                typed,
                sample_rate=sample_rate,
                master_amplitude=master_amplitude,
                ramp_seconds=ramp_seconds,
                frames=frames,
                start=start,
                stop=stop,
                normalisation_mode=normalisation_mode,
            )
            yield _stereo(left, right)

    if mixer_type is None:
        return _written(frames, sample_rate, blocks, bit_depth)
    return _written(frames, sample_rate, partial(engine_blocks, mixer_type), bit_depth)


def _carrier_block(
    carrier: MixerCarrier, ear: Ear, amplitude: float, sample_rate: int, start: int, stop: int
) -> npt.NDArray[np.float32]:
    """Return samples ``start`` to ``stop`` of one binaural channel or the pulsed tone."""
    if ear is not None:
        return lut_binaural(
            carrier_hz=carrier.carrier_hz,
            beat_hz=carrier.beat_hz,
            amplitude=amplitude,
            phase_offset=0.0,
            sample_rate=sample_rate,
            start=start,
            stop=stop,
        )[ear]
    return lut_isochronic(
        carrier_hz=carrier.carrier_hz,
        pulse_hz=carrier.beat_hz,
        amplitude=amplitude,
        duty_cycle=carrier.duty_cycle,
        edge_samples=carrier.edge_samples,
        sample_rate=sample_rate,
        start=start,
        stop=stop,
    )


def _channels(carriers: Sequence[MixerCarrier]) -> list[tuple[str, MixerCarrier, Ear]]:
    """Each channel's name, carrier and ear, in the engine's carrier order."""
    ears: list[tuple[MixerCarrier, Ear]] = []
    for carrier in carriers:
        if carrier.kind == "binaural":
            ears.extend(((carrier, 0), (carrier, 1)))
        else:
            ears.append((carrier, None))
    names = channel_names(carriers)
    return [(name, carrier, ear) for name, (carrier, ear) in zip(names, ears, strict=True)]


def multichannel_archive(
    carriers: Sequence[MixerCarrier],
    *,
    master_amplitude: float,
    duration_s: float,
    sample_rate: int,
    bit_depth: BitDepth,
) -> StoredZipStream:
    """Each carrier channel as its own WAV, the channel in both ears, in a stored ZIP.

    Entries are ``ch_<n>.wav``, or ``ch_<n>_L.wav`` and ``ch_<n>_R.wav`` for a binaural
    carrier, in carrier order and with the archive's fixed timestamps, so the same request
    always gives the same file. Each channel is at the carrier's level times the master
    level in single precision, as the engine computes it.
    """
    frames = frame_count(duration_s, sample_rate)
    entries: list[ArchiveEntry] = []
    for name, carrier, ear in _channels(carriers):
        with np.errstate(over="ignore", invalid="ignore"):
            amplitude = float(carrier.amplitude * np.float32(master_amplitude))

        def blocks(
            carrier: MixerCarrier = carrier, ear: Ear = ear, amplitude: float = amplitude
        ) -> Iterator[Signal]:
            """Yield this channel in both ears."""
            for start, stop in block_ranges(frames):
                mono = _carrier_block(carrier, ear, amplitude, sample_rate, start, stop)
                yield _stereo(mono, mono)

        stream = _written(frames, sample_rate, blocks, bit_depth)
        entries.append(ArchiveEntry(f"{name}.wav", stream.content_length, stream.iter_bytes))
    return StoredZipStream(entries)


def multichannel_archive_bytes(
    carriers: Sequence[MixerCarrier], *, duration_s: float, sample_rate: int, bit_depth: BitDepth
) -> int:
    """Compute the exact size of :func:`multichannel_archive` without rendering."""
    size = wav_content_length(frame_count(duration_s, sample_rate), 2, bit_depth)
    entries = [ArchiveEntry(f"{name}.wav", size, tuple) for name, _, _ in _channels(carriers)]
    return StoredZipStream(entries).content_length


def _chaos_engine(attractor_type: str, dt: float, initial_state: ChaosState) -> Any | None:
    """Return a compiled chaos integrator at ``initial_state``, or ``None`` without the engine."""
    engine_type = engine_class("RustChaosEngine")
    if engine_type is None:
        return None
    try:
        engine = engine_type(attractor_type, dt)
    except ValueError as exc:
        if "diverges at dt=" in str(exc):
            raise ChaosDivergence(_divergence_message(attractor_type, dt)) from exc
        raise
    if initial_state:
        engine.set_state(*initial_state)
    return engine


def _raw_chaos(
    attractor_type: str, dt: float, initial_state: ChaosState, frames: int
) -> Iterator[Signal]:
    """Yield the attractor's ``0.5x + 0.3y + 0.2z`` projection from its start in blocks."""
    engine = _chaos_engine(attractor_type, dt, initial_state)
    if engine is None:
        trajectory = ChaosTrajectory(attractor_type, dt, initial_state)
        for start, stop in block_ranges(frames):
            yield trajectory.take(stop - start)
        return
    for start, stop in block_ranges(frames):
        try:
            block = engine.raw_modulation(stop - start)
        except ValueError as exc:
            raise ChaosDivergence(_divergence_message(attractor_type, dt)) from exc
        yield np.asarray(block, dtype=np.float64)


def chaos_stream(
    *,
    attractor_type: str,
    dt: float,
    initial_state: ChaosState,
    duration_s: float,
    sample_rate: int,
    bit_depth: BitDepth,
) -> PcmWavStream:
    """Return stereo attractor modulation normalised to [-1, 1] across the render.

    Parameters
    ----------
    attractor_type : str
        Dynamical system used to generate the modulation.
    dt : float
        Time step of the attractor integrator.
    initial_state : ChaosState
        Starting coordinates for the attractor integration.
    duration_s : float
        Length of the rendered signal in seconds.
    sample_rate : int
        Sampling frequency in hertz.
    bit_depth : BitDepth
        Sample precision used to encode the output.

    Returns
    -------
    PcmWavStream
        WAV stream generated from the attractor trajectory.

    Raises
    ------
    ChaosDivergence
        The trajectory reaches an infinite or undefined value at this step and start.

    Notes
    -----
    ``ValueError`` — The attractor type is unknown.
    """
    frames = frame_count(duration_s, sample_rate)
    lowest, highest = math.inf, -math.inf
    for values in _raw_chaos(attractor_type, dt, initial_state, frames):
        if not np.isfinite(values).all():
            raise ChaosDivergence(_divergence_message(attractor_type, dt))
        lowest = min(lowest, float(values.min()))
        highest = max(highest, float(values.max()))
    spread = highest - lowest

    def blocks() -> Iterator[Signal]:
        """Yield the normalised modulation in both channels."""
        for values in _raw_chaos(attractor_type, dt, initial_state, frames):
            if spread > CHAOS_FLAT_RANGE:
                mono = (2.0 * (values - lowest) / spread - 1.0).astype(np.float32)
            else:
                mono = np.zeros(values.size, dtype=np.float32)
            yield _stereo(mono, mono)

    return _written(frames, sample_rate, blocks, bit_depth)


def _chaos_level(
    trajectory: ChaosTrajectory, amplitude: float, intensity: float, count: int
) -> Signal:
    """Return the next ``count`` values of the chaos amplitude law on the NumPy floor."""
    values = trajectory.take(count)
    return amplitude * np.maximum(0.0, 1.0 + intensity * (values / _CHAOS_LEVEL_DIVISOR))


def binaural_chaos_stream(
    *,
    carrier_hz: float,
    beat_hz: float,
    amplitude: float,
    phase_offset: float,
    chaos_type: str,
    chaos_intensity: float,
    duration_s: float,
    sample_rate: int,
    bit_depth: BitDepth,
) -> PcmWavStream:
    """Return a binaural beat whose level follows an attractor by ``chaos_intensity``.

    Parameters
    ----------
    carrier_hz : float
        Carrier frequency in hertz.
    beat_hz : float
        Beat frequency in hertz.
    amplitude : float
        Signal amplitude before output quantisation.
    phase_offset : float
        Initial phase offset for the binaural signal.
    chaos_type : str
        Attractor used to modulate the carrier.
    chaos_intensity : float
        Strength of the attractor's amplitude modulation.
    duration_s : float
        Length of the rendered signal in seconds.
    sample_rate : int
        Sampling frequency in hertz.
    bit_depth : BitDepth
        Sample precision used to encode the output.

    Returns
    -------
    PcmWavStream
        Binaural PCM stream with attractor modulation.

    Notes
    -----
    ``ValueError`` — The attractor type is unknown.
    """
    frames = frame_count(duration_s, sample_rate)

    def engine_blocks(engine: Any) -> Iterator[Signal]:
        """Yield both ears from the engine, continuing its trajectory across blocks."""
        # An engine integrator exists only when the engine is installed, so its class exists.
        generator_type: Any = engine_class("RustBinauralGenerator")
        generator = generator_type(sample_rate)
        for start, stop in block_ranges(frames):
            left, right = generator.generate_chaos_modulated_from(
                carrier_hz,
                beat_hz,
                amplitude,
                phase_offset,
                engine,
                chaos_intensity,
                start,
                stop - start,
            )
            yield _stereo(np.asarray(left, dtype=np.float32), np.asarray(right, dtype=np.float32))

    def blocks() -> Iterator[Signal]:
        """Yield both ears, continuing one trajectory across blocks."""
        engine = _chaos_engine(chaos_type, CHAOS_BEAT_DT, None)
        if engine is not None:
            yield from engine_blocks(engine)
            return
        trajectory = ChaosTrajectory(chaos_type, CHAOS_BEAT_DT, None)
        for start, stop in block_ranges(frames):
            level = _chaos_level(trajectory, amplitude, chaos_intensity, stop - start)
            t = sample_times(start, stop, sample_rate)
            left = level * np.sin(2.0 * np.pi * carrier_hz * t + phase_offset)
            right = level * np.sin(2.0 * np.pi * (carrier_hz + beat_hz) * t + phase_offset)
            yield _stereo(left.astype(np.float32), right.astype(np.float32))

    return _written(frames, sample_rate, blocks, bit_depth)


def isochronic_chaos_stream(
    *,
    carrier_hz: float,
    pulse_hz: float,
    amplitude: float,
    duty_cycle: float,
    edge_samples: int,
    chaos_type: str,
    chaos_intensity: float,
    duration_s: float,
    sample_rate: int,
    bit_depth: BitDepth,
    edge_ms: float | None = None,
) -> PcmWavStream:
    """Return an isochronic tone whose level follows an attractor by ``chaos_intensity``.

    Parameters
    ----------
    carrier_hz : float
        Carrier frequency in hertz.
    pulse_hz : float
        Pulse repetition rate in hertz.
    amplitude : float
        Signal amplitude before output quantisation.
    duty_cycle : float
        Fraction of each pulse period spent on.
    edge_samples : int
        Number of samples used to smooth pulse transitions.
    chaos_type : str
        Attractor used to modulate the carrier.
    chaos_intensity : float
        Strength of the attractor's amplitude modulation.
    duration_s : float
        Length of the rendered signal in seconds.
    sample_rate : int
        Sampling frequency in hertz.
    bit_depth : BitDepth
        Sample precision used to encode the output.
    edge_ms : float | None
        Requested transition duration in milliseconds.

    Returns
    -------
    PcmWavStream
        Pulsed PCM stream with attractor modulation.

    Notes
    -----
    ``ValueError`` — The attractor type is unknown or ``edge_ms`` is out of range.
    """
    frames = frame_count(duration_s, sample_rate)
    resolved_edge = (
        edge_samples_from_ms(edge_ms, sample_rate) if edge_ms is not None else edge_samples
    )
    unit = IsochronicParams(
        carrier_hz=carrier_hz,
        pulse_hz=pulse_hz,
        amplitude=1.0,
        duty_cycle=duty_cycle,
        edge_samples=resolved_edge,
    )

    def engine_blocks(engine: Any) -> Iterator[Signal]:
        """Yield the tone from the engine, continuing its trajectory across blocks."""
        # An engine integrator exists only when the engine is installed, so its class exists.
        generator_type: Any = engine_class("RustIsochronicGenerator")
        generator = generator_type(sample_rate)
        for start, stop in block_ranges(frames):
            samples = generator.generate_chaos_modulated_from(
                carrier_hz,
                pulse_hz,
                amplitude,
                duty_cycle,
                resolved_edge,
                engine,
                chaos_intensity,
                start,
                stop - start,
            )
            mono = np.asarray(samples, dtype=np.float32)
            yield _stereo(mono, mono)

    def blocks() -> Iterator[Signal]:
        """Yield the tone in both channels, continuing one trajectory across blocks."""
        engine = _chaos_engine(chaos_type, CHAOS_BEAT_DT, None)
        if engine is not None:
            yield from engine_blocks(engine)
            return
        trajectory = ChaosTrajectory(chaos_type, CHAOS_BEAT_DT, None)
        for start, stop in block_ranges(frames):
            level = _chaos_level(trajectory, amplitude, chaos_intensity, stop - start)
            base = python_isochronic_range(unit, start, stop, sample_rate)
            mono = (level * base.astype(np.float64)).astype(np.float32)
            yield _stereo(mono, mono)

    return _written(frames, sample_rate, blocks, bit_depth)


__all__ = [
    "CHAOS_BEAT_DT",
    "CHAOS_FLAT_RANGE",
    "ChaosDivergence",
    "binaural_chaos_stream",
    "binaural_stream",
    "chaos_stream",
    "isochronic_chaos_stream",
    "isochronic_stream",
    "mix_stream",
    "monaural_stream",
    "multichannel_archive",
    "multichannel_archive_bytes",
    "noise_stream",
]
