# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Frame-domain saved timeline export orchestration
"""Schedule existing player-equivalent streams and shared fade tables in bounded blocks."""

from __future__ import annotations

import math
from collections.abc import Callable, Iterator
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from fluctara.audio.ambient_headroom import (
    boundary_curve,
    fade_curve_table,
    scenes_are_correlated,
)
from fluctara.audio.block_render import block_ranges
from fluctara.audio.pcm_stream import BitDepth, PcmWavStream
from fluctara.contracts.ambient_scene import BinauralBody, IsochronicBody, NoiseBody, SolfeggioBody
from fluctara.contracts.studio_timeline import StudioTimelineContent, TimelineScene, VolumePoint
from fluctara.studio.export_streams import (
    NoiseConfiguration,
    NoiseStream,
    Phase,
    StreamBackend,
    TonalConfiguration,
    TonalStream,
)


@dataclass(frozen=True)
class _Occurrence:
    """One scene's exact authored frame interval, outgoing tail and inherited phase."""

    scene: TimelineScene
    start: int
    boundary: int
    stop: int
    phase: Phase
    fade_in: tuple[float, ...]
    fade_out: tuple[float, ...] | None
    fade_out_frames: int
    noise_seed: int


def _rates(body: BinauralBody | IsochronicBody | SolfeggioBody) -> Phase:
    """Return existing player's left/right/pulse rates, including its 0.1 Hz solfeggio beat."""
    if isinstance(body, BinauralBody):
        return body.carrier_hz, body.carrier_hz + body.beat_hz, body.beat_hz
    if isinstance(body, IsochronicBody):
        return body.carrier_hz, body.carrier_hz, body.pulse_hz
    return body.frequency_hz, body.frequency_hz + 0.1, 0.1


def _wrap(value: float) -> float:
    """Match the player's canonical phase cursor, snapping near-full turns to zero."""
    wrapped = value % math.tau
    return 0.0 if wrapped < 1e-9 or math.tau - wrapped < 1e-9 else wrapped


def _occurrences(content: StudioTimelineContent, cycles: int) -> list[_Occurrence]:
    """Carry rates and phase through all authored scenes, including muted/noise intervals."""
    total = sum(scene.duration_frames for scene in content.scenes) * cycles
    result: list[_Occurrence] = []
    phase: Phase = (0.0, 0.0, 0.0)
    rates: Phase = (0.0, 0.0, 0.0)
    start = 0
    for cycle in range(cycles):
        for index, scene in enumerate(content.scenes):
            boundary = start + scene.duration_frames
            has_prev = index > 0 or (content.loop and cycle > 0)
            previous = content.scenes[(index - 1) % len(content.scenes)]
            in_correlated = has_prev and scenes_are_correlated(previous.body, scene.body)
            fade_in = tuple(
                fade_curve_table(
                    boundary_curve(scene.transition_curve, correlated=in_correlated),
                    outgoing=False,
                )
            )
            following = content.scenes[(index + 1) % len(content.scenes)]
            has_next = index + 1 < len(content.scenes) or content.loop
            out_correlated = has_next and scenes_are_correlated(scene.body, following.body)
            fade_out = (
                tuple(
                    fade_curve_table(
                        boundary_curve(following.transition_curve, correlated=out_correlated),
                        outgoing=True,
                    )
                )
                if has_next
                else None
            )
            result.append(
                _Occurrence(
                    scene,
                    start,
                    boundary,
                    min(total, boundary + following.transition_frames) if has_next else boundary,
                    phase,
                    fade_in,
                    fade_out,
                    following.transition_frames,
                    (42 + (index + 1) * 0x9E3779B1 + cycle) & 0xFFFFFFFF,
                )
            )
            if not isinstance(scene.body, NoiseBody):
                rates = _rates(scene.body)
            duration = scene.duration_frames / content.sample_rate_hz
            phase = (
                _wrap(phase[0] + math.tau * rates[0] * duration),
                _wrap(phase[1] + math.tau * rates[1] * duration),
                _wrap(phase[2] + math.tau * rates[2] * duration),
            )
            start = boundary
    return result


def _volume(points: list[VolumePoint], positions: npt.NDArray[np.int64]) -> npt.NDArray[np.float32]:
    """Evaluate arriving step/linear knots, holding the final value in an outgoing tail."""
    frames = np.asarray([point.frame for point in points], dtype=np.int64)
    index = np.searchsorted(frames, positions, side="right") - 1
    values = np.asarray([point.value for point in points], dtype=np.float64)
    result = values[index].copy()
    for at, point in enumerate(points[1:], start=1):
        if point.rule == "linear":
            selection = index == at - 1
            previous = points[at - 1]
            progress = (positions[selection] - previous.frame) / (point.frame - previous.frame)
            result[selection] = previous.value + (point.value - previous.value) * progress
    return result.astype(np.float32)


def _fade(occurrence: _Occurrence, positions: npt.NDArray[np.int64]) -> npt.NDArray[np.float32]:
    """Read the exact shared float32 curve tables at each sample-clock position."""
    scene = occurrence.scene
    table = occurrence.fade_in
    knots = np.linspace(0.0, 1.0, len(table))
    relative = positions - occurrence.start
    result = np.interp(relative / scene.transition_frames, knots, table)
    if occurrence.fade_out is not None:
        tail = positions >= occurrence.boundary
        result[tail] = np.interp(
            (positions[tail] - occurrence.boundary) / occurrence.fade_out_frames,
            knots,
            occurrence.fade_out,
        )
    return result.astype(np.float32)


def timeline_wav_stream(
    content: StudioTimelineContent,
    *,
    cycles: int,
    bit_depth: BitDepth,
    checkpoint: Callable[[], None],
    backend: StreamBackend = "native",
) -> PcmWavStream:
    """Render a bounded exact saved composition using original player semantics.

    Parameters
    ----------
    content : StudioTimelineContent
        Validated authored carrier scenes, sample rate, gain and loop flag.
    cycles : int
        Explicit finite count, one through 32; more than one requires authored loop.
    bit_depth : BitDepth
        Existing PCM writer precision; 32 means IEEE float.
    checkpoint : Callable[[], None]
        Worker cancellation/deadline check, called before every bounded block and
        before measuring begins. Raising aborts without publishing output.
    backend : StreamBackend
        Required actual compiled kernels or an explicitly selected parity reference.

    Returns
    -------
    PcmWavStream
        Two-channel measured stream with original level, no implicit normalization.

    Raises
    ------
    ValueError
        Cycles or writer declarations exceed the supported finite scope.

    Notes
    -----
    ``StudioNativeUnavailable`` — Required installed kernels are absent or from an
    older interface.

    ``Exception`` — The caller's checkpoint refused further work.
    """
    content = StudioTimelineContent.model_validate_json(content.model_dump_json())
    if type(cycles) is not int or not 1 <= cycles <= 32 or (cycles > 1 and not content.loop):
        raise ValueError("Export cycles must be finite and match the authored loop")
    checkpoint()
    occurrences = _occurrences(content, cycles)
    total = sum(scene.duration_frames for scene in content.scenes) * cycles
    solo = any(scene.solo for scene in content.scenes)

    def blocks() -> Iterator[npt.NDArray[np.float64]]:
        """Create fresh stream state for every measurement/encoding pass."""
        voices: list[TonalStream | NoiseStream] = []
        for occurrence in occurrences:
            body = occurrence.scene.body
            if isinstance(body, NoiseBody):
                voice: TonalStream | NoiseStream = NoiseStream(
                    NoiseConfiguration(
                        color=body.color,
                        seed=occurrence.noise_seed,
                        amplitude=body.amplitude,
                        sample_rate=content.sample_rate_hz,
                    ),
                    backend=backend,
                )
            else:
                left, right, pulse = _rates(body)
                voice = TonalStream(
                    TonalConfiguration(
                        sample_rate=content.sample_rate_hz,
                        left_hz=left,
                        right_hz=right,
                        pulse_hz=pulse,
                        amplitude=body.amplitude,
                        isochronic=isinstance(body, IsochronicBody),
                        duty_cycle=body.duty_cycle if isinstance(body, IsochronicBody) else 1.0,
                        initial_phase=occurrence.phase,
                    ),
                    backend=backend,
                )
            voices.append(voice)
        for start, stop in block_ranges(total):
            checkpoint()
            mixed = np.zeros((2, stop - start), dtype=np.float32)
            for occurrence, voice in zip(occurrences, voices, strict=True):
                low, high = max(start, occurrence.start), min(stop, occurrence.stop)
                if low >= high:
                    continue
                positions = np.arange(low, high, dtype=np.int64)
                samples = voice.generate(high - low)
                if isinstance(voice, NoiseStream):
                    samples = np.stack((samples, samples))
                scene = occurrence.scene
                gain = (
                    np.zeros(high - low, dtype=np.float32)
                    if scene.muted or (solo and not scene.solo)
                    else _volume(scene.volume, positions - occurrence.start)
                )
                # Match separate float32 Web Audio gain nodes and the master bus.
                automated = samples * gain
                mixed[:, low - start : high - start] += automated * _fade(occurrence, positions)
            mixed *= np.float32(content.master_volume)
            yield mixed.astype(np.float64)

    return PcmWavStream.measure(
        sample_rate=content.sample_rate_hz,
        frame_count=total,
        channels=2,
        peak=None,
        blocks=blocks,
        bit_depth=bit_depth,
    )
