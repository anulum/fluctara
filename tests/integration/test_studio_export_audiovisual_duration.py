# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual audiovisual duration and transition qualification
"""Verify original audio duration, truncated previews and actual scene transitions."""

import json
import shutil
import time
from collections.abc import Callable
from functools import partial
from pathlib import Path

import pytest

from fluctara.contracts.studio_export import StudioExportManifest
from fluctara.contracts.studio_project import StudioProjectContent, portable_studio_document
from fluctara.studio.export_audiovisual_media import render_studio_audiovisual_media
from fluctara.studio.export_audiovisual_probe import probe_studio_video
from fluctara.studio.export_codec import StudioExportRenderError
from fluctara.studio.export_identity import studio_renderer_identity
from fluctara.studio.export_render import render_studio_export
from fluctara.studio.validation import normalize_studio_settings
from tests.integration.test_studio_export_render import manifest


@pytest.mark.parametrize(
    ("duration", "numerator", "denominator", "rate"),
    [(1.1, 30000, 1001, 44100), (11.1, 1, 1, 48000), (11.1, 30000, 1001, 44100)],
)
def test_actual_audio_duration_and_preview_cut_follow_original_samples(
    tmp_path: Path, duration: float, numerator: int, denominator: int, rate: int
) -> None:
    """Actual decoded first/transition/last frames and AAC declarations keep the original clock."""
    encoder, probe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    assert encoder is not None and probe is not None
    content = StudioProjectContent.model_validate(
        {
            "title": "Original audiovisual duration",
            "settings": {
                "generator": "binaural",
                "parameters": {"duration_s": duration, "sample_rate": rate},
            },
        }
    )
    content = content.model_copy(update={"settings": normalize_studio_settings(content.settings)})
    payload = manifest(rate=rate).model_dump(mode="json")
    payload.update(
        portable=portable_studio_document(content).model_dump(mode="json"),
        frame_count=int(duration * rate),
    )
    original = StudioExportManifest.model_validate(payload)
    deadline = time.monotonic() + 40

    def checkpoint() -> None:
        """Bound the complete real original-audio/media/probe chain without an extended retry."""
        if time.monotonic() >= deadline:
            raise TimeoutError("Actual audiovisual duration qualification expired")

    audio = render_studio_export(
        "c" * 32,
        original,
        tmp_path / "original",
        checkpoint=checkpoint,
        max_master_bytes=8 * 2**20,
        codec_seconds=10,
    )
    payload.update(
        schema_version="fluctara.studio-audiovisual-export.v1",
        renderer=studio_renderer_identity(ffmpeg=encoder, ffprobe=probe).model_dump(mode="json"),
        settings={
            "format": "audiovisual",
            "bit_depth": 24,
            "cycles": 1,
            "video": {
                "width": 640,
                "height": 360,
                "frame_rate": {"numerator": numerator, "denominator": denominator},
                "scenes": [
                    {"start_audio_frame": 0, "figure": "spiral-right", "seed": 0},
                    {"start_audio_frame": rate + 13, "figure": "spiral-left", "seed": 2**31},
                ],
            },
        },
    )
    frozen = StudioExportManifest.model_validate(payload)
    workspace = tmp_path / "media"
    workspace.mkdir(mode=0o700)
    measured = render_studio_audiovisual_media(
        frozen,
        audio.path,
        workspace,
        canonical_pcm_sha256=audio.receipt.canonical_pcm_sha256,
        checkpoint=checkpoint,
        seconds=35,
        max_file_bytes=64 * 2**20,
        ffmpeg=encoder,
        ffprobe=probe,
        timeout_command="timeout",
    )
    for role in ("lossless_master", "upload", "preview"):
        observed = measured[role]
        assert isinstance(observed, dict)
        assert observed["duration_verified"] is True
        count = observed["frame_count"]
        assert isinstance(count, int)
        expected = (
            min(frozen.frame_count, count * denominator * rate // numerator)
            if role == "preview"
            else frozen.frame_count
        )
        assert observed["audio_frame_count"] == expected
        assert observed["rational_pts_verified"] is True
    upload = measured["upload"]
    assert isinstance(upload, dict)
    upload_count = upload["frame_count"]
    assert isinstance(upload_count, int)
    streams = upload["streams"]
    assert isinstance(streams, list)

    def damaged_probe(
        command: list[str],
        name: str,
        consume: Callable[[bytes], None] | None,
        *,
        declaration: bytes,
    ) -> None:
        """Alter only a measured actual declaration to exercise a fail-closed boundary."""
        assert "-show_streams" in command and name.endswith("-probe")
        assert consume is not None
        consume(declaration)

    for fault in ("duration", "start", "time-base", "video-duration"):
        altered = [dict(stream) for stream in streams]
        for stream in altered:
            if stream["codec_type"] == "audio":
                if fault == "duration":
                    stream["duration_ts"] += 1000
                elif fault == "start":
                    stream["start_pts"] = 1
                elif fault == "time-base":
                    stream["time_base"] = "1/48001"
            elif fault == "video-duration":
                stream["duration_ts"] += 1

        with pytest.raises(StudioExportRenderError, match="original sample clock"):
            probe_studio_video(
                workspace / "upload.mp4",
                frozen,
                ffprobe=probe,
                role="upload",
                frame_count=upload_count,
                lossless=False,
                run=partial(damaged_probe, declaration=json.dumps({"streams": altered}).encode()),
            )
    (workspace / "qualification.json").write_text(json.dumps(measured, indent=2) + "\n")
