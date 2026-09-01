# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Paid programme video inspection
"""Probe encoded video contracts and decode bounded audio evidence windows."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import cast

import numpy as np
import numpy.typing as npt

from fluctara.audiovisual.film_media import FilmRenderError
from fluctara.audiovisual.programme_video_plan import ProgrammeVideoPlan

COMMAND_TIMEOUT_SECONDS = 900


def probe_programme_video(
    path: Path,
    plan: ProgrammeVideoPlan,
    *,
    ffprobe: str = "ffprobe",
) -> dict[str, object]:
    """Verify the advertised H.264/AAC, 1080p/30 programme-video contract."""

    try:
        result = subprocess.run(
            [
                ffprobe,
                "-v",
                "error",
                "-count_packets",
                "-show_streams",
                "-show_format",
                "-of",
                "json",
                str(path),
            ],
            check=False,
            capture_output=True,
            timeout=COMMAND_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise FilmRenderError(f"ffprobe could not inspect {path}") from exc
    if result.returncode != 0:
        raise FilmRenderError(f"ffprobe refused {path}")
    try:
        decoded = cast(object, json.loads(result.stdout.decode("utf-8")))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FilmRenderError("ffprobe did not return valid JSON") from exc
    if not isinstance(decoded, dict):
        raise FilmRenderError("ffprobe did not return an object")
    probe = cast(dict[str, object], decoded)
    streams = probe.get("streams")
    if not isinstance(streams, list):
        raise FilmRenderError("programme video probe has no streams")
    typed_streams = [cast(dict[str, object], item) for item in streams if isinstance(item, dict)]
    videos = [item for item in typed_streams if item.get("codec_type") == "video"]
    audios = [item for item in typed_streams if item.get("codec_type") == "audio"]
    if len(videos) != 1 or len(audios) != 1:
        raise FilmRenderError("programme video must contain one video and one audio stream")
    video, audio = videos[0], audios[0]
    expected_video = {
        "codec_name": "h264",
        "profile": "High",
        "pix_fmt": "yuv420p",
        "width": plan.width,
        "height": plan.height,
        "r_frame_rate": f"{plan.frame_rate}/1",
        "color_space": "bt709",
        "color_transfer": "bt709",
        "color_primaries": "bt709",
    }
    for key, expected in expected_video.items():
        if video.get(key) != expected:
            raise FilmRenderError(
                f"programme video {key} is {video.get(key)!r}, expected {expected!r}"
            )
    if int(str(video.get("nb_read_packets", "-1"))) != plan.frame_count:
        raise FilmRenderError("programme video frame count does not match its plan")
    if audio.get("codec_name") != "aac" or audio.get("sample_rate") != "48000":
        raise FilmRenderError("programme video audio must be 48 kHz AAC")
    if int(str(audio.get("channels", "0"))) != 2:
        raise FilmRenderError("programme video audio must remain stereo")
    return probe


def decode_audio_window(
    path: Path,
    start_seconds: float,
    duration_seconds: float,
    *,
    ffmpeg: str = "ffmpeg",
) -> npt.NDArray[np.float64]:
    """Decode a bounded stereo window from a programme video as float samples."""

    if start_seconds < 0 or duration_seconds <= 0:
        raise FilmRenderError("an audio decode window needs a nonnegative start and duration")
    try:
        result = subprocess.run(
            [
                ffmpeg,
                "-hide_banner",
                "-loglevel",
                "error",
                "-ss",
                f"{start_seconds:.6f}",
                "-t",
                f"{duration_seconds:.6f}",
                "-i",
                str(path),
                "-f",
                "f32le",
                "-acodec",
                "pcm_f32le",
                "-ac",
                "2",
                "pipe:1",
            ],
            check=False,
            capture_output=True,
            timeout=COMMAND_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise FilmRenderError(f"ffmpeg could not decode {path}") from exc
    if result.returncode != 0 or len(result.stdout) % 8:
        raise FilmRenderError(f"ffmpeg returned invalid stereo audio for {path}")
    return np.frombuffer(result.stdout, dtype=np.float32).astype(np.float64).reshape(-1, 2)
