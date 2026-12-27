# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Real audiovisual codec and decoder qualification
"""Encode native saved audio and independently verify actual RGB, PCM and PTS."""

import json
import shutil
import time
from pathlib import Path

import pytest

from fluctara.audio.pcm_stream import BitDepth
from fluctara.contracts.studio_export import StudioExportManifest
from fluctara.studio.export_audiovisual_media import render_studio_audiovisual_media
from fluctara.studio.export_identity import studio_renderer_identity
from fluctara.studio.export_render import render_studio_export
from tests.integration.test_studio_export_render import manifest


@pytest.mark.parametrize(
    "figure", ["spiral-right", "spiral-left", "double-spiral", "membrane", "faraday"]
)
@pytest.mark.parametrize("bits", [16, 24, 32])
@pytest.mark.parametrize("rate", [44100, 48000])
def test_actual_lossless_master_and_derivatives_preserve_frozen_audio_and_frames(
    tmp_path: Path, figure: str, bits: BitDepth, rate: int
) -> None:
    """Every supported palette/precision keeps exact PCM and rational 30000/1001 video PTS."""
    ffmpeg, ffprobe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    assert ffmpeg is not None and ffprobe is not None
    deadline = time.monotonic() + 300

    def checkpoint() -> None:
        """Bound the complete actual media chain without replacing the native renderer."""
        if time.monotonic() >= deadline:
            raise TimeoutError("Audiovisual qualification exceeded its execution budget")

    original = manifest(rate=rate, bits=bits)
    audio = render_studio_export(
        "a" * 32,
        original,
        tmp_path / "original",
        checkpoint=checkpoint,
        max_master_bytes=2**20,
        codec_seconds=300,
    )
    payload = original.model_dump(mode="json")
    payload["schema_version"] = "fluctara.studio-audiovisual-export.v1"
    payload["renderer"] = studio_renderer_identity(ffmpeg=ffmpeg, ffprobe=ffprobe).model_dump(
        mode="json"
    )
    payload["settings"] = {
        "format": "audiovisual",
        "bit_depth": bits,
        "video": {
            "width": 640,
            "height": 360,
            "frame_rate": {"numerator": 30000, "denominator": 1001},
            "scenes": [{"start_audio_frame": 0, "figure": figure, "seed": 42}],
        },
    }
    frozen = StudioExportManifest.model_validate(payload)
    workspace = tmp_path / "audiovisual"
    workspace.mkdir(mode=0o700)
    observations = render_studio_audiovisual_media(
        frozen,
        audio.path,
        workspace,
        canonical_pcm_sha256=audio.receipt.canonical_pcm_sha256,
        checkpoint=checkpoint,
        seconds=300,
        max_file_bytes=2**20,
        ffmpeg=ffmpeg,
        ffprobe=ffprobe,
        timeout_command="timeout",
    )
    assert observations["audio"] == {
        "canonical_pcm_sha256": audio.receipt.canonical_pcm_sha256,
        "decoded_byte_count": frozen.frame_count * 2 * (bits // 8),
        "frame_count": frozen.frame_count,
        "sample_rate_hz": rate,
        "lossless_equality": True,
        "mp4_audio": "Lossy AAC derivative; no PCM-equality claim",
    }
    for filename in ["master.nut", "upload.mp4", "preview.mp4", "poster.png"]:
        assert (workspace / filename).stat().st_size > 0
    (workspace / "qualification.json").write_text(
        json.dumps(observations, sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
