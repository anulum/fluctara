# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme video media tests
"""Real encode, probe, decode and media-failure evidence for paid MP4 files."""

from __future__ import annotations

import json
import subprocess
import time
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import cast

import numpy as np
import pytest

from fluctara.audiovisual import programme_video_media as media
from fluctara.audiovisual.film_manifest import sha256_file
from fluctara.audiovisual.film_media import FilmRenderError
from fluctara.audiovisual.programme_video_media import (
    encode_phase_cycle,
    mux_programme,
    render_programme_video,
    repeat_phase_cycle,
)
from fluctara.audiovisual.programme_video_plan import (
    ProgrammeVideoPlan,
)
from fluctara.audiovisual.programme_video_probe import (
    decode_audio_window,
    probe_programme_video,
)
from tests.unit._programme_video_samples import (
    sample_plan,
    sample_tags,
    sample_wav,
)


def test_real_short_render_is_deterministic_and_meets_the_media_contract(tmp_path: Path) -> None:
    plan = sample_plan()
    audio = sample_wav(tmp_path / "audio.wav")
    first = tmp_path / "first.mp4"
    second = tmp_path / "second.mp4"

    envelope = render_programme_video(plan, audio, first, sample_tags())
    render_programme_video(plan, audio, second, sample_tags())

    assert envelope.passed
    assert envelope.maximum_saturated_red_share == 0.0
    assert sha256_file(first) == sha256_file(second)
    probe = probe_programme_video(first, plan)
    assert probe["format"]
    decoded = decode_audio_window(first, 0.0, 1.0)
    assert decoded.shape == (48_000, 2)


def test_public_media_surfaces_fail_closed_on_invalid_requests(tmp_path: Path) -> None:
    plan = sample_plan()
    audio = sample_wav(tmp_path / "audio.wav")
    destination = tmp_path / "video.mp4"
    destination.write_bytes(b"occupied")
    with pytest.raises(FilmRenderError, match="already exists"):
        render_programme_video(plan, audio, destination, sample_tags())
    destination.unlink()
    with pytest.raises(FilmRenderError, match="ordinary file"):
        render_programme_video(plan, tmp_path / "absent.wav", destination, sample_tags())
    with pytest.raises(FilmRenderError, match="at least one phase"):
        mux_programme(plan, [], audio, destination, sample_tags())
    with pytest.raises(FilmRenderError, match="at least one output frame"):
        repeat_phase_cycle(tmp_path / "cycle.mp4", destination, 0)
    with pytest.raises(FilmRenderError, match="nonnegative start"):
        decode_audio_window(audio, -1.0, 1.0)
    with pytest.raises(FilmRenderError, match="could not start"):
        encode_phase_cycle(plan, plan.phases[0], destination, ffmpeg="not-a-video-tool")
    with pytest.raises(FilmRenderError, match="could not inspect"):
        probe_programme_video(audio, plan, ffprobe="not-a-probe")
    with pytest.raises(FilmRenderError, match="could not complete"):
        repeat_phase_cycle(audio, destination, 1, ffmpeg="not-a-video-tool")
    with pytest.raises(FilmRenderError, match="command failed"):
        repeat_phase_cycle(audio, destination, 1, ffmpeg="false")
    with pytest.raises(FilmRenderError, match="could not decode"):
        decode_audio_window(audio, 0.0, 1.0, ffmpeg="not-a-video-tool")
    with pytest.raises(FilmRenderError, match="invalid stereo"):
        decode_audio_window(audio, 0.0, 1.0, ffmpeg="false")
    empty = replace(plan, phases=())
    with pytest.raises(FilmRenderError, match="visual phase"):
        render_programme_video(empty, audio, destination, sample_tags())


def valid_probe(plan: ProgrammeVideoPlan) -> dict[str, object]:
    """Return the ffprobe shape accepted for a planned paid video."""

    return {
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "profile": "High",
                "pix_fmt": "yuv420p",
                "width": plan.width,
                "height": plan.height,
                "r_frame_rate": f"{plan.frame_rate}/1",
                "color_space": "bt709",
                "color_transfer": "bt709",
                "color_primaries": "bt709",
                "nb_read_packets": str(plan.frame_count),
            },
            {
                "codec_type": "audio",
                "codec_name": "aac",
                "sample_rate": "48000",
                "channels": 2,
            },
        ]
    }


def completed_probe(payload: object, returncode: int = 0) -> SimpleNamespace:
    """Return the subprocess result shape consumed by the probe surface."""

    return SimpleNamespace(
        returncode=returncode,
        stdout=json.dumps(payload).encode(),
        stderr=b"probe error",
    )


def assert_probe_refusal(
    monkeypatch: pytest.MonkeyPatch,
    mutate: Callable[[dict[str, object]], None],
    match: str,
) -> None:
    """Assert that one observed ffprobe contract drift is refused."""

    plan = sample_plan()
    document = valid_probe(plan)
    mutate(document)
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: completed_probe(document))
    with pytest.raises(FilmRenderError, match=match):
        probe_programme_video(Path("video.mp4"), plan)


def test_media_probe_refuses_a_missing_stream_collection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert_probe_refusal(
        monkeypatch,
        lambda document: document.__setitem__("streams", None),
        "no streams",
    )


def test_media_probe_refuses_missing_audio_and_video_streams(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert_probe_refusal(
        monkeypatch,
        lambda document: document.__setitem__("streams", []),
        "one video and one audio",
    )


def test_media_probe_refuses_a_non_h264_video(monkeypatch: pytest.MonkeyPatch) -> None:
    def mutate(document: dict[str, object]) -> None:
        cast(list[dict[str, object]], document["streams"])[0]["codec_name"] = "hevc"

    assert_probe_refusal(monkeypatch, mutate, "codec_name")


def test_media_probe_refuses_the_wrong_frame_count(monkeypatch: pytest.MonkeyPatch) -> None:
    def mutate(document: dict[str, object]) -> None:
        cast(list[dict[str, object]], document["streams"])[0]["nb_read_packets"] = "1"

    assert_probe_refusal(monkeypatch, mutate, "frame count")


def test_media_probe_refuses_non_48khz_audio(monkeypatch: pytest.MonkeyPatch) -> None:
    def mutate(document: dict[str, object]) -> None:
        cast(list[dict[str, object]], document["streams"])[1]["sample_rate"] = "44100"

    assert_probe_refusal(monkeypatch, mutate, "48 kHz AAC")


def test_media_probe_refuses_non_stereo_audio(monkeypatch: pytest.MonkeyPatch) -> None:
    def mutate(document: dict[str, object]) -> None:
        cast(list[dict[str, object]], document["streams"])[1]["channels"] = 1

    assert_probe_refusal(monkeypatch, mutate, "stereo")


def test_media_probe_and_decode_reject_malformed_process_output(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    plan = sample_plan()
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=1, stdout=b"", stderr=b""),
    )
    with pytest.raises(FilmRenderError, match="ffprobe refused"):
        probe_programme_video(Path("video.mp4"), plan)
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=b"{", stderr=b""),
    )
    with pytest.raises(FilmRenderError, match="valid JSON"):
        probe_programme_video(Path("video.mp4"), plan)
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=b"[]", stderr=b""),
    )
    with pytest.raises(FilmRenderError, match="object"):
        probe_programme_video(Path("video.mp4"), plan)
    monkeypatch.setattr(
        subprocess,
        "run",
        lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=b"x", stderr=b""),
    )
    with pytest.raises(FilmRenderError, match="invalid stereo"):
        decode_audio_window(Path("video.mp4"), 0.0, 1.0)


def test_cycle_encoder_reports_pipe_timeout_and_encoder_refusal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    class Input:
        def __init__(self, broken: bool) -> None:
            self.broken = broken

        def write(self, payload: bytes) -> int:
            if self.broken:
                raise BrokenPipeError
            return len(payload)

        def close(self) -> None:
            return None

    class Output:
        def read(self) -> bytes:
            return b"encoder refused"

        def close(self) -> None:
            return None

    class Process:
        def __init__(self, *, broken: bool = False, timeout: bool = False, code: int = 0) -> None:
            self.stdin = Input(broken)
            self.stdout = None
            self.stderr = Output()
            self.timeout = timeout
            self.code = code

        def wait(self, timeout: int | None = None) -> int:
            if self.timeout and timeout is not None:
                raise subprocess.TimeoutExpired("ffmpeg", timeout)
            return self.code

        def kill(self) -> None:
            self.timeout = False

    plan = sample_plan()
    for process, match in (
        (Process(broken=True), "stopped while receiving"),
        (Process(timeout=True), "stopped while receiving"),
        (Process(code=1), "encoder refused"),
    ):
        monkeypatch.setattr(subprocess, "Popen", lambda *args, _process=process, **kwargs: _process)
        with pytest.raises(FilmRenderError, match=match):
            encode_phase_cycle(plan, plan.phases[0], tmp_path / "cycle.mp4")


def test_a_dead_encoder_fed_small_frames_reports_the_render_error(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A real encoder that has exited is reported as a render error, not a broken pipe.

    Frames of at most half the write buffer (2,700 bytes here) fail part-way: one write
    raises while earlier bytes are still buffered, and closing the input then raises again.
    The encoder is a real process that exits at once, and the frames are held back until it
    has gone.
    """
    encoder = tmp_path / "encoder"
    encoder.write_text("#!/bin/sh\nexit 3\n", encoding="utf-8")
    encoder.chmod(0o755)

    started = time.monotonic()

    def small_frame(*_arguments: object) -> np.ndarray:
        while time.monotonic() - started < 0.5:
            time.sleep(0.05)
        return np.zeros((30, 30, 3), dtype=np.uint8)

    monkeypatch.setattr(media, "render_programme_frame", small_frame)
    plan = sample_plan()
    with pytest.raises(FilmRenderError, match="stopped while receiving programme frames"):
        encode_phase_cycle(plan, plan.phases[0], tmp_path / "cycle.mp4", ffmpeg=str(encoder))
