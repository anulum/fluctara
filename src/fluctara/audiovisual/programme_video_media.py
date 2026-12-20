# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Paid programme video media
"""Render short phase cycles, repeat them exactly, and mux reviewed audio."""

from __future__ import annotations

import math
import subprocess
import tempfile
from pathlib import Path
from typing import BinaryIO, cast

from fluctara.audio.tagging import SessionTags, ffmpeg_metadata_arguments
from fluctara.audiovisual.film_manifest import VisualEnvelope
from fluctara.audiovisual.film_media import (
    FilmRenderError,
    close_process_pipes,
    enforce_visual_envelope,
    scan_visual_envelope,
)
from fluctara.audiovisual.programme_video_plan import ProgrammeVideoPlan, VideoPhase
from fluctara.audiovisual.programme_video_visuals import render_programme_frame, visual_field

COMMAND_TIMEOUT_SECONDS = 900


def _run(command: list[str]) -> None:
    """Run one bounded media command and translate process failures into FilmRenderError."""
    try:
        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            timeout=COMMAND_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise FilmRenderError(f"command could not complete: {command[0]}") from exc
    if result.returncode != 0:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise FilmRenderError(detail or f"command failed: {command[0]}")


def encode_phase_cycle(
    plan: ProgrammeVideoPlan,
    phase: VideoPhase,
    destination: Path,
    *,
    ffmpeg: str = "ffmpeg",
    timeout_seconds: float = COMMAND_TIMEOUT_SECONDS,
) -> None:
    """Encode one loop-closing H.264 field cycle from deterministic RGB frames.

    Parameters
    ----------
    plan : ProgrammeVideoPlan
        Verified programme-video dimensions, frame rate, figure, and phase schedule.
    phase : VideoPhase
        Phase cycle descriptor defining frame count, start angle, and angular step.
    destination : Path
        Filesystem target for the encoded H.264 phase-cycle MP4 segment.
    ffmpeg : str
        Executable name or path used to encode the raw RGB24 stream.
        Defaults to ``"ffmpeg"``.
    timeout_seconds : float
        Positive finite completion deadline in seconds after frame streaming closes.
        Defaults to ``COMMAND_TIMEOUT_SECONDS``.

    Raises
    ------
    FilmRenderError
        If ``timeout_seconds`` is non-positive, boolean, or non-finite, or if the
        encoder cannot start, closes its input pipe early, exceeds its timeout, or
        exits with a non-zero status.
    """
    if (
        isinstance(timeout_seconds, bool)
        or not math.isfinite(timeout_seconds)
        or timeout_seconds <= 0
    ):
        raise FilmRenderError("programme phase encoding timeout must be a positive finite number")
    pair = visual_field(plan.figure, plan.width, plan.height)
    command = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        "-f",
        "rawvideo",
        "-pixel_format",
        "rgb24",
        "-video_size",
        f"{plan.width}x{plan.height}",
        "-framerate",
        str(plan.frame_rate),
        "-i",
        "pipe:0",
        "-an",
        "-c:v",
        "libx264",
        "-profile:v",
        "high",
        "-pix_fmt",
        "yuv420p",
        "-preset",
        "slow",
        "-crf",
        "18",
        "-threads",
        "2",
        "-g",
        str(phase.cycle_frames),
        "-keyint_min",
        str(phase.cycle_frames),
        "-sc_threshold",
        "0",
        "-color_primaries",
        "bt709",
        "-color_trc",
        "bt709",
        "-colorspace",
        "bt709",
        "-map_metadata",
        "-1",
        "-fflags",
        "+bitexact",
        "-flags:v",
        "+bitexact",
        str(destination),
    ]
    try:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as exc:
        raise FilmRenderError(f"could not start {ffmpeg}") from exc
    raw_input = cast(BinaryIO, process.stdin)
    raw_error = cast(BinaryIO, process.stderr)
    try:
        for frame_index in range(phase.cycle_frames):
            angle = phase.start_angle + frame_index * phase.angle_step
            raw_input.write(render_programme_frame(pair, plan.figure, angle).tobytes())
        raw_input.close()
        return_code = process.wait(timeout=timeout_seconds)
        stderr = raw_error.read()
    except (BrokenPipeError, subprocess.TimeoutExpired) as exc:
        process.kill()
        raise FilmRenderError("ffmpeg stopped while receiving programme frames") from exc
    finally:
        close_process_pipes(process)
    if return_code != 0:
        raise FilmRenderError(stderr.decode("utf-8", errors="replace").strip())


def repeat_phase_cycle(
    cycle: Path,
    destination: Path,
    frame_count: int,
    *,
    ffmpeg: str = "ffmpeg",
) -> None:
    """Repeat one closed H.264 cycle to an exact number of frames without re-encoding."""
    if frame_count < 1:
        raise FilmRenderError("a programme phase needs at least one output frame")
    _run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-stream_loop",
            "-1",
            "-i",
            str(cycle),
            "-map",
            "0:v:0",
            "-frames:v",
            str(frame_count),
            "-c:v",
            "copy",
            "-an",
            "-map_metadata",
            "-1",
            "-fflags",
            "+bitexact",
            str(destination),
        ]
    )


def _concat_path(path: Path) -> str:
    """Format an absolute POSIX path escaped for an ffmpeg ffconcat manifest."""
    return path.resolve().as_posix().replace("'", "'\\''")


def mux_programme(
    plan: ProgrammeVideoPlan,
    segments: list[Path],
    audio: Path,
    destination: Path,
    tags: SessionTags,
    *,
    ffmpeg: str = "ffmpeg",
) -> None:
    """Concatenate phase video and mux the exact reviewed WAV as AAC audio."""
    if not segments:
        raise FilmRenderError("a programme video needs at least one phase segment")
    concat = destination.parent / f".{destination.stem}.concat.txt"
    concat.write_text(
        "ffconcat version 1.0\n"
        + "".join(f"file '{_concat_path(segment)}'\n" for segment in segments),
        encoding="utf-8",
    )
    try:
        _run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(concat),
                "-i",
                str(audio),
                "-map",
                "0:v:0",
                "-map",
                "1:a:0",
                "-frames:v",
                str(plan.frame_count),
                "-c:v",
                "copy",
                "-c:a",
                "aac",
                "-b:a",
                "320k",
                "-ar",
                "48000",
                "-ac",
                "2",
                *ffmpeg_metadata_arguments(tags),
                "-map_metadata",
                "-1",
                "-movflags",
                "+faststart+use_metadata_tags",
                "-video_track_timescale",
                str(plan.frame_rate * 1000),
                "-fflags",
                "+bitexact",
                "-flags:a",
                "+bitexact",
                str(destination),
            ]
        )
    finally:
        concat.unlink(missing_ok=True)


def _combined_envelope(envelopes: list[VisualEnvelope]) -> VisualEnvelope:
    """Aggregate per-phase visual screening measurements into one summary envelope."""
    return VisualEnvelope(
        frames_scanned=sum(item.frames_scanned for item in envelopes),
        maximum_mean_luma_step=max(item.maximum_mean_luma_step for item in envelopes),
        maximum_bright_area_step=max(item.maximum_bright_area_step for item in envelopes),
        maximum_saturated_red_share=max(item.maximum_saturated_red_share for item in envelopes),
        passed=all(item.passed for item in envelopes),
    )


def render_programme_video(
    plan: ProgrammeVideoPlan,
    audio: Path,
    destination: Path,
    tags: SessionTags,
    *,
    ffmpeg: str = "ffmpeg",
) -> VisualEnvelope:
    """Build one full paid MP4 from short screened cycles and existing audio."""
    if destination.exists():
        raise FilmRenderError(f"programme video already exists: {destination}")
    if not audio.is_file() or audio.is_symlink():
        raise FilmRenderError("programme video audio source must be an ordinary file")
    if not plan.phases:
        raise FilmRenderError("programme video needs at least one visual phase")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=f".{plan.slug}-", dir=destination.parent) as raw:
        workspace = Path(raw)
        segments: list[Path] = []
        envelopes: list[VisualEnvelope] = []
        for index, phase in enumerate(plan.phases):
            cycle = workspace / f"cycle-{index:02d}.mp4"
            segment = workspace / f"segment-{index:02d}.mp4"
            encode_phase_cycle(plan, phase, cycle, ffmpeg=ffmpeg)
            envelope = scan_visual_envelope(cycle, ffmpeg)
            enforce_visual_envelope(envelope)
            envelopes.append(envelope)
            repeat_phase_cycle(cycle, segment, phase.duration_frames, ffmpeg=ffmpeg)
            segments.append(segment)
        mux_programme(plan, segments, audio, destination, tags, ffmpeg=ffmpeg)
    return _combined_envelope(envelopes)
