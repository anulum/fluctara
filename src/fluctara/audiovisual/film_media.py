# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2027 Miroslav Šotek. All rights reserved.
# © Code 2020–2027 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Channel film media transport
"""PCM generation, lossless encoding, derivatives, probing and sensory scans."""

from __future__ import annotations

import contextlib
import json
import subprocess
from math import pi
from pathlib import Path
from typing import BinaryIO, Final, cast

import numpy as np

from fluctara.audio.synthesizer import stereo_to_wav_bytes
from fluctara.audiovisual.film_manifest import VisualEnvelope
from fluctara.audiovisual.film_timeline import FilmProfile
from fluctara.audiovisual.film_visuals import (
    FONT_PATH,
    RgbFrame,
    escape_drawtext,
    render_mathematical_frame,
    text_filters,
)

# Match the 15-minute budget used by the paid programme encoder and probe.
COMMAND_TIMEOUT_SECONDS: Final = 15 * 60
VISUAL_SCAN_WIDTH: Final = 160
VISUAL_SCAN_HEIGHT: Final = 90
MAXIMUM_MEAN_LUMA_STEP: Final = 0.08
MAXIMUM_BRIGHT_AREA_STEP: Final = 0.10
MAXIMUM_SATURATED_RED_SHARE: Final = 0.05


class FilmRenderError(RuntimeError):
    """A local render, encode, probe or sensory measurement that failed."""


def soundtrack_wav(profile: FilmProfile, sample_rate: int = 48_000) -> bytes:
    """Return a comfortable-level, dual-mono procedural PCM soundtrack."""
    if sample_rate != 48_000:
        raise FilmRenderError("channel film audio must remain at 48 kHz")
    samples = int(round(profile.duration_s * sample_rate))
    time = np.arange(samples, dtype=np.float64) / sample_rate
    envelope = np.sin(0.5 * np.pi * np.minimum(time / 3.0, 1.0)) ** 2
    envelope *= np.sin(0.5 * np.pi * np.minimum((profile.duration_s - time) / 3.0, 1.0)) ** 2
    slow = 0.72 + 0.18 * np.sin(2.0 * pi * 0.035 * time)
    mono = (
        0.055 * np.sin(2.0 * pi * 110.0 * time)
        + 0.032 * np.sin(2.0 * pi * 165.0 * time + 0.4)
        + 0.018 * np.sin(2.0 * pi * 220.0 * time + 1.1)
    )
    signal = np.asarray(mono * envelope * slow, dtype=np.float32)
    return stereo_to_wav_bytes(signal, signal, sample_rate, 24)


def _run(
    command: list[str],
    *,
    input_bytes: bytes | None = None,
    timeout_seconds: float = COMMAND_TIMEOUT_SECONDS,
    failure: str | None = None,
) -> bytes:
    """Run a single film command with a deadline and return its captured output."""
    if isinstance(timeout_seconds, bool) or not 0 < timeout_seconds <= COMMAND_TIMEOUT_SECONDS:
        raise FilmRenderError(
            f"film command timeout must be positive and at most {COMMAND_TIMEOUT_SECONDS} seconds"
        )
    try:
        return subprocess.run(
            command, input=input_bytes, check=True, capture_output=True, timeout=timeout_seconds
        ).stdout
    except subprocess.TimeoutExpired as exc:
        tool = Path(command[0]).name
        raise FilmRenderError(f"{tool} timed out after {timeout_seconds:g} seconds") from exc
    except (OSError, subprocess.CalledProcessError) as exc:
        detail = ""
        if failure is None and isinstance(exc, subprocess.CalledProcessError) and exc.stderr:
            detail = exc.stderr.decode("utf-8", errors="replace").strip()
        raise FilmRenderError(failure or detail or f"command failed: {command[0]}") from exc


def close_process_pipes(process: subprocess.Popen[bytes]) -> None:
    """Close a child process's pipes and wait for it to exit.

    Flushing buffered input into a pipe whose reader has gone raises ``BrokenPipeError``.
    The caller reports a stopped encoder itself, so that flush is not raised again here.
    """
    for stream in (process.stdout, process.stderr):
        if stream is not None:
            stream.close()
    if process.stdin is not None:
        with contextlib.suppress(BrokenPipeError):
            process.stdin.close()
    process.wait()


def encode_base_visual(profile: FilmProfile, destination: Path, ffmpeg: str) -> None:
    """Stream deterministic RGB frames into a lossless FFV1 intermediate.

    Parameters
    ----------
    profile : FilmProfile
        Verified channel-film dimensions, frame rate, and duration profile.
    destination : Path
        Filesystem target for the lossless FFV1 intermediate video file.
    ffmpeg : str
        Executable name or path used to encode the raw RGB24 stream.

    Raises
    ------
    FilmRenderError
        If the encoder cannot start, stops reading frames early, or exits
        with a non-zero status.
    """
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
        f"{profile.width}x{profile.height}",
        "-framerate",
        str(profile.frame_rate),
        "-i",
        "pipe:0",
        "-an",
        "-c:v",
        "ffv1",
        "-level",
        "3",
        "-g",
        "1",
        "-slicecrc",
        "1",
        "-pix_fmt",
        "yuv444p",
        str(destination),
    ]
    try:
        process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as exc:
        raise FilmRenderError(f"could not start {ffmpeg}") from exc
    raw_input = cast(BinaryIO, process.stdin)
    raw_error = cast(BinaryIO, process.stderr)
    try:
        for frame_index in range(profile.frame_count):
            raw_input.write(render_mathematical_frame(profile, frame_index).tobytes())
        raw_input.close()
        stderr = raw_error.read()
        return_code = process.wait()
    except BrokenPipeError as exc:
        process.kill()
        raise FilmRenderError("ffmpeg stopped while receiving frames") from exc
    finally:
        close_process_pipes(process)
    if return_code != 0:
        raise FilmRenderError(stderr.decode("utf-8", errors="replace").strip())


def mux_master(
    profile: FilmProfile,
    base_video: Path,
    audio: Path,
    destination: Path,
    ffmpeg: str,
    capture: Path | None,
) -> None:
    """Combine the lossless visual, audio and optional real app capture."""
    command = [ffmpeg, "-hide_banner", "-loglevel", "error", "-y", "-i", str(base_video)]
    capture_index: int | None = None
    if capture is not None:
        command.extend(("-stream_loop", "-1", "-i", str(capture)))
        capture_index = 1
    audio_index = 2 if capture_index is not None else 1
    command.extend(("-i", str(audio)))
    labels = text_filters(profile)
    if capture_index is None:
        command.extend(("-vf", labels, "-map", "0:v:0"))
    else:
        app_width = int(profile.width * (0.82 if not profile.vertical else 0.88)) & ~1
        app_height = int(profile.height * (0.66 if not profile.vertical else 0.34)) & ~1
        filter_graph = (
            f"[{capture_index}:v]scale={app_width}:{app_height}:"
            "force_original_aspect_ratio=decrease:force_divisible_by=2,setsar=1,"
            f"pad={app_width}:{app_height}:(ow-iw)/2:(oh-ih)/2:color=0x071018,"
            f"trim=duration={profile.duration_s:.3f},setpts=PTS-STARTPTS[app];"
            "[0:v][app]overlay=x=(W-w)/2:y=(H-h)/2:enable='between(t,6,28)',"
            f"{labels}[video]"
        )
        command.extend(("-filter_complex", filter_graph, "-map", "[video]"))
    command.extend(
        (
            "-map",
            f"{audio_index}:a:0",
            "-t",
            f"{profile.duration_s:.3f}",
            "-c:v",
            "ffv1",
            "-level",
            "3",
            "-g",
            "1",
            "-slicecrc",
            "1",
            "-pix_fmt",
            "yuv444p",
            "-c:a",
            "flac",
            "-ar",
            "48000",
            str(destination),
        )
    )
    _run(command)


def encode_platform_derivative(
    master: Path,
    destination: Path,
    ffmpeg: str = "ffmpeg",
    *,
    timeout_seconds: float = COMMAND_TIMEOUT_SECONDS,
) -> None:
    """Encode a progressive BT.709 H.264/AAC fast-start upload derivative.

    Parameters
    ----------
    master : Path
        Lossless channel film to encode.
    destination : Path
        Output MP4. Discard any partial file if the command fails.
    ffmpeg : str
        FFmpeg executable.
    timeout_seconds : float
        Time allowed for this command, positive and at most 900 seconds.

    Notes
    -----
    An invalid deadline, a failing encoder and a command that runs out of time end with
    :class:`FilmRenderError`.
    """
    _run(
        [
            ffmpeg,
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(master),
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
            "-color_primaries",
            "bt709",
            "-color_trc",
            "bt709",
            "-colorspace",
            "bt709",
            "-c:a",
            "aac",
            "-b:a",
            "320k",
            "-ar",
            "48000",
            "-movflags",
            "+faststart",
            str(destination),
        ],
        timeout_seconds=timeout_seconds,
    )


def write_png(
    profile: FilmProfile,
    frame: RgbFrame,
    destination: Path,
    title: str,
    ffmpeg: str,
) -> None:
    """Write one labelled RGB frame as a lossless PNG."""
    font = escape_drawtext(str(FONT_PATH))
    text = escape_drawtext(title)
    status = escape_drawtext(profile.status_label)
    status_size = max(5, min(profile.height // 30, profile.width // 30))
    title_size = max(5, min(profile.height // 18, profile.width // 22))
    filter_value = ",".join(
        (
            f"scale={profile.width}:{profile.height}:flags=lanczos",
            (
                f"drawtext=fontfile='{font}':text='{status}':"
                f"fontcolor=0x00d4ff:fontsize={status_size}:"
                "x=w*0.06:y=h*0.08"
            ),
            (
                f"drawtext=fontfile='{font}':text='{text}':"
                f"fontcolor=0xe8eff0:fontsize={title_size}:"
                "x=w*0.06:y=h*0.15"
            ),
        )
    )
    _run(
        [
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
            f"{profile.width}x{profile.height}",
            "-i",
            "pipe:0",
            "-frames:v",
            "1",
            "-vf",
            filter_value,
            str(destination),
        ],
        input_bytes=frame.tobytes(),
    )


def scan_visual_envelope(video: Path, ffmpeg: str = "ffmpeg") -> VisualEnvelope:
    """Measure conservative frame-to-frame brightness and red-area bounds.

    Parameters
    ----------
    video : Path
        Encoded video file to decode into downscaled RGB24 screening frames.
    ffmpeg : str
        Executable name or path used to decode the video into raw RGB24 frames.
        Defaults to ``"ffmpeg"``.

    Returns
    -------
    VisualEnvelope
        Measured frame count, brightness step, bright-area step, saturated-red
        share, and pass/fail status against the screening envelope.

    Raises
    ------
    FilmRenderError
        If the decoder cannot start, emits a partial frame, exits with a
        non-zero status, or yields zero frames.
    """
    command = [
        ffmpeg,
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(video),
        "-vf",
        f"scale={VISUAL_SCAN_WIDTH}:{VISUAL_SCAN_HEIGHT}:flags=area",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "pipe:1",
    ]
    try:
        process = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except OSError as exc:
        raise FilmRenderError(f"could not start {ffmpeg}") from exc
    try:
        raw_output = cast(BinaryIO, process.stdout)
        raw_error = cast(BinaryIO, process.stderr)
        frame_bytes = VISUAL_SCAN_WIDTH * VISUAL_SCAN_HEIGHT * 3
        previous_mean: float | None = None
        previous_bright: float | None = None
        maximum_mean_step = 0.0
        maximum_bright_step = 0.0
        maximum_red_share = 0.0
        frames = 0
        while True:
            raw = raw_output.read(frame_bytes)
            if not raw:
                break
            if len(raw) != frame_bytes:
                process.kill()
                raise FilmRenderError("ffmpeg returned a partial visual-scan frame")
            rgb = np.frombuffer(raw, dtype=np.uint8).reshape(
                VISUAL_SCAN_HEIGHT, VISUAL_SCAN_WIDTH, 3
            )
            floating = rgb.astype(np.float32) / 255.0
            luma = (
                0.2126 * floating[:, :, 0] + 0.7152 * floating[:, :, 1] + 0.0722 * floating[:, :, 2]
            )
            mean_luma = float(np.mean(luma))
            bright_share = float(np.mean(luma >= 0.80))
            red_share = float(
                np.mean(
                    (floating[:, :, 0] >= 0.80)
                    & (floating[:, :, 0] >= floating[:, :, 1] * 1.5)
                    & (floating[:, :, 0] >= floating[:, :, 2] * 1.5)
                )
            )
            if previous_mean is not None and previous_bright is not None:
                maximum_mean_step = max(maximum_mean_step, abs(mean_luma - previous_mean))
                maximum_bright_step = max(maximum_bright_step, abs(bright_share - previous_bright))
            previous_mean = mean_luma
            previous_bright = bright_share
            maximum_red_share = max(maximum_red_share, red_share)
            frames += 1
        stderr = raw_error.read()
        return_code = process.wait()
    finally:
        close_process_pipes(process)
    if return_code != 0:
        raise FilmRenderError(stderr.decode("utf-8", errors="replace").strip())
    if frames == 0:
        raise FilmRenderError("visual-envelope scan decoded no frames")
    passed = (
        maximum_mean_step <= MAXIMUM_MEAN_LUMA_STEP
        and maximum_bright_step <= MAXIMUM_BRIGHT_AREA_STEP
        and maximum_red_share <= MAXIMUM_SATURATED_RED_SHARE
    )
    return VisualEnvelope(
        frames_scanned=frames,
        maximum_mean_luma_step=maximum_mean_step,
        maximum_bright_area_step=maximum_bright_step,
        maximum_saturated_red_share=maximum_red_share,
        passed=passed,
    )


def enforce_visual_envelope(envelope: VisualEnvelope) -> None:
    """Fail closed when a measured derivative exceeds the channel envelope."""
    if not envelope.passed:
        raise FilmRenderError("film derivative exceeds the declared visual envelope")


def probe_media(
    path: Path,
    ffprobe: str = "ffprobe",
    *,
    timeout_seconds: float = COMMAND_TIMEOUT_SECONDS,
) -> dict[str, object]:
    """Inspect the streams and container of one master or derivative.

    Parameters
    ----------
    path : Path
        Media file to inspect.
    ffprobe : str
        FFprobe executable.
    timeout_seconds : float
        Time allowed for this inspection, positive and at most 900 seconds.

    Returns
    -------
    dict[str, object]
        The JSON object reported by FFprobe.

    Raises
    ------
    FilmRenderError
        If the deadline is invalid, the probe fails or times out, or the output
        is not a JSON object.
    """
    output = _run(
        [ffprobe, "-v", "error", "-show_streams", "-show_format", "-of", "json", str(path)],
        timeout_seconds=timeout_seconds,
        failure=f"ffprobe failed for {path}",
    )
    try:
        decoded = cast(object, json.loads(output.decode("utf-8")))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FilmRenderError("ffprobe did not return valid JSON") from exc
    if not isinstance(decoded, dict):
        raise FilmRenderError("ffprobe did not return an object")
    return cast(dict[str, object], decoded)
