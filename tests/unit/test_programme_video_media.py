# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme video media tests
"""Real encode, probe, decode and media-failure evidence for paid MP4 files."""

from __future__ import annotations

import gc
import json
import os
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

from fluctara.audiovisual.film_manifest import sha256_file
from fluctara.audiovisual.film_media import (
    VISUAL_SCAN_HEIGHT,
    VISUAL_SCAN_WIDTH,
    FilmRenderError,
    encode_base_visual,
    scan_visual_envelope,
)
from fluctara.audiovisual.film_timeline import four_oscillator_profile
from fluctara.audiovisual.programme_video_media import (
    encode_phase_cycle,
    mux_programme,
    render_programme_video,
    repeat_phase_cycle,
)
from fluctara.audiovisual.programme_video_plan import ProgrammeVideoPlan
from fluctara.audiovisual.programme_video_probe import (
    decode_audio_window,
    probe_programme_video,
)
from tests.unit._programme_video_samples import (
    sample_plan,
    sample_tags,
    sample_wav,
)


def next_free_fd() -> int:
    """Return the lowest currently unused POSIX file descriptor slot."""

    probe = os.dup(0)
    os.close(probe)
    return probe


def write_executable(path: Path, script: str) -> str:
    """Write a POSIX shell executable for real subprocess boundary checks."""

    path.write_text(f"#!/bin/sh\n{script}\n", encoding="utf-8")
    path.chmod(0o755)
    return str(path)


def write_probe_executable(tmp_path: Path, name: str, payload: object) -> str:
    """Write a real ffprobe script that prints one exact JSON payload to stdout."""

    payload_path = tmp_path / f"{name}.json"
    payload_path.write_text(json.dumps(payload), encoding="utf-8")
    return write_executable(tmp_path / name, f"cat '{payload_path.as_posix()}'")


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


def mutate_stream(
    document: dict[str, object],
    index: int,
    key: str,
    value: object,
) -> None:
    """Update one stream entry field on a probe document before serialisation."""

    cast(list[dict[str, object]], document["streams"])[index][key] = value


def assert_probe_refusal(
    tmp_path: Path,
    name: str,
    mutate: Callable[[dict[str, object]], None],
    match: str,
) -> None:
    """Assert that one observed ffprobe contract drift is refused."""

    plan = sample_plan()
    document = valid_probe(plan)
    mutate(document)
    probe_bin = write_probe_executable(tmp_path, name, document)
    with pytest.raises(FilmRenderError, match=match):
        probe_programme_video(tmp_path / "video.mp4", plan, ffprobe=probe_bin)


def test_real_short_render_is_deterministic_and_meets_the_media_contract(tmp_path: Path) -> None:
    """Two real renders of the same plan produce identical verified H.264/AAC files."""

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


def test_media_subprocesses_close_all_pipes_across_completion_and_failure(
    tmp_path: Path,
) -> None:
    """Managed subprocess pipes close immediately without FD leaks on success or failure."""

    plan = sample_plan()
    profile = four_oscillator_profile(width=160, height=90, frame_rate=24, duration_s=2.0)
    video = tmp_path / "placeholder.mp4"
    video.write_bytes(b"video")
    drain_ok = write_executable(tmp_path / "drain-ok", "cat >/dev/null")
    partial_scan = write_executable(tmp_path / "partial-scan", "printf 'x'")
    raw_frame = tmp_path / "one.rgb"
    raw_frame.write_bytes(bytes(VISUAL_SCAN_WIDTH * VISUAL_SCAN_HEIGHT * 3))
    one_frame_scan = write_executable(
        tmp_path / "one-frame-scan",
        f"cat '{raw_frame.as_posix()}'",
    )

    gc.collect()
    baseline_fd = next_free_fd()

    with pytest.raises(FilmRenderError, match="stopped while receiving") as base_exc:
        encode_base_visual(profile, tmp_path / "broken-base.mkv", "/bin/false")
    assert next_free_fd() == baseline_fd
    del base_exc

    encode_base_visual(profile, tmp_path / "ok-base.mkv", drain_ok)
    assert next_free_fd() == baseline_fd

    with pytest.raises(FilmRenderError, match="partial visual-scan frame") as partial_exc:
        scan_visual_envelope(video, ffmpeg=partial_scan)
    assert next_free_fd() == baseline_fd
    del partial_exc

    with pytest.raises(FilmRenderError) as failed_scan_exc:
        scan_visual_envelope(video, ffmpeg="/bin/false")
    assert next_free_fd() == baseline_fd
    del failed_scan_exc

    envelope = scan_visual_envelope(video, ffmpeg=one_frame_scan)
    assert envelope.frames_scanned == 1
    assert envelope.passed
    assert next_free_fd() == baseline_fd

    with pytest.raises(FilmRenderError, match="stopped while receiving") as cycle_exc:
        encode_phase_cycle(plan, plan.phases[0], tmp_path / "broken-cycle.mp4", ffmpeg="/bin/false")
    assert next_free_fd() == baseline_fd
    del cycle_exc

    encode_phase_cycle(plan, plan.phases[0], tmp_path / "ok-cycle.mp4", ffmpeg=drain_ok)
    assert next_free_fd() == baseline_fd

    gc.collect()
    assert next_free_fd() == baseline_fd


def test_public_media_surfaces_fail_closed_on_invalid_requests(tmp_path: Path) -> None:
    """Every public media entry point refuses invalid inputs and unavailable tools."""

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
    for bad_timeout in (0.0, -1.0, float("nan"), float("inf"), True):
        with pytest.raises(FilmRenderError, match="positive finite"):
            encode_phase_cycle(
                plan,
                plan.phases[0],
                destination,
                timeout_seconds=bad_timeout,
            )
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


def test_media_probe_refuses_a_missing_stream_collection(tmp_path: Path) -> None:
    """A probe document without a stream list fails closed."""

    assert_probe_refusal(
        tmp_path,
        "missing-streams",
        lambda document: document.__setitem__("streams", None),
        "no streams",
    )


def test_media_probe_refuses_missing_audio_and_video_streams(tmp_path: Path) -> None:
    """A probe document without both video and audio streams fails closed."""

    assert_probe_refusal(
        tmp_path,
        "empty-streams",
        lambda document: document.__setitem__("streams", []),
        "one video and one audio",
    )


def test_media_probe_refuses_a_non_h264_video(tmp_path: Path) -> None:
    """A video stream encoded with a codec other than H.264 fails closed."""

    assert_probe_refusal(
        tmp_path,
        "non-h264",
        lambda document: mutate_stream(document, 0, "codec_name", "hevc"),
        "codec_name",
    )


def test_media_probe_refuses_the_wrong_frame_count(tmp_path: Path) -> None:
    """A video stream whose read packet count diverges from the plan fails closed."""

    assert_probe_refusal(
        tmp_path,
        "wrong-frames",
        lambda document: mutate_stream(document, 0, "nb_read_packets", "1"),
        "frame count",
    )


def test_media_probe_refuses_non_48khz_audio(tmp_path: Path) -> None:
    """An audio stream not sampled at 48 kHz fails closed."""

    assert_probe_refusal(
        tmp_path,
        "non-48khz",
        lambda document: mutate_stream(document, 1, "sample_rate", "44100"),
        "48 kHz AAC",
    )


def test_media_probe_refuses_non_stereo_audio(tmp_path: Path) -> None:
    """An audio stream that is not two-channel stereo fails closed."""

    assert_probe_refusal(
        tmp_path,
        "non-stereo",
        lambda document: mutate_stream(document, 1, "channels", 1),
        "stereo",
    )


def test_media_probe_and_decode_reject_malformed_process_output(tmp_path: Path) -> None:
    """Malformed JSON, non-object JSON, non-zero probe exits, and odd PCM fail closed."""

    plan = sample_plan()
    media = tmp_path / "video.mp4"
    broken_json = write_executable(tmp_path / "broken-json", "printf '{'")
    json_array = write_executable(tmp_path / "json-array", "printf '[]'")
    odd_pcm = write_executable(tmp_path / "odd-pcm", "printf 'x'")

    with pytest.raises(FilmRenderError, match="ffprobe refused"):
        probe_programme_video(media, plan, ffprobe="/bin/false")
    with pytest.raises(FilmRenderError, match="valid JSON"):
        probe_programme_video(media, plan, ffprobe=broken_json)
    with pytest.raises(FilmRenderError, match="object"):
        probe_programme_video(media, plan, ffprobe=json_array)
    with pytest.raises(FilmRenderError, match="invalid stereo"):
        decode_audio_window(media, 0.0, 1.0, ffmpeg=odd_pcm)


def test_cycle_encoder_reports_pipe_timeout_and_encoder_refusal(tmp_path: Path) -> None:
    """Broken pipes, real stalled-encoder timeouts, and non-zero exits fail closed."""

    plan = sample_plan()
    hang_after_drain = write_executable(
        tmp_path / "hang-after-drain",
        "cat >/dev/null\nexec sleep 5",
    )
    refuse_after_drain = write_executable(
        tmp_path / "refuse-after-drain",
        "cat >/dev/null\nprintf 'encoder refused\\n' >&2\nexit 1",
    )

    gc.collect()
    baseline_fd = next_free_fd()

    with pytest.raises(FilmRenderError, match="stopped while receiving"):
        encode_phase_cycle(plan, plan.phases[0], tmp_path / "pipe.mp4", ffmpeg="/bin/false")

    with pytest.raises(FilmRenderError, match="stopped while receiving") as timeout_exc:
        encode_phase_cycle(
            plan,
            plan.phases[0],
            tmp_path / "timeout.mp4",
            ffmpeg=hang_after_drain,
            timeout_seconds=0.05,
        )
    assert next_free_fd() == baseline_fd
    del timeout_exc

    with pytest.raises(FilmRenderError, match="encoder refused"):
        encode_phase_cycle(
            plan,
            plan.phases[0],
            tmp_path / "refused.mp4",
            ffmpeg=refuse_after_drain,
        )
    assert next_free_fd() == baseline_fd


def test_a_dead_encoder_fed_small_frames_reports_the_render_error(tmp_path: Path) -> None:
    """A real encoder exiting mid-stream with buffered stdin bytes still raises FilmRenderError."""

    small_plan = replace(sample_plan(), width=64, height=64)
    dead_encoder = write_executable(
        tmp_path / "dead-encoder",
        "dd bs=1 count=1 >/dev/null 2>&1\nexit 3",
    )
    gc.collect()
    baseline_fd = next_free_fd()

    with pytest.raises(FilmRenderError, match="stopped while receiving programme frames") as exc:
        encode_phase_cycle(
            small_plan,
            small_plan.phases[0],
            tmp_path / "small-frames.mp4",
            ffmpeg=dead_encoder,
        )
    assert next_free_fd() == baseline_fd
    del exc
