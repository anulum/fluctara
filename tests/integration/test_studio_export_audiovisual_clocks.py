# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual supported audiovisual clock qualification
"""Exercise admitted AAC sample clocks against high and relatively prime rational FPS."""

import json
import shutil
import time
from pathlib import Path
from zipfile import ZipFile

import pytest

from fluctara.contracts.studio_export import StudioExportManifest
from fluctara.studio.export_identity import studio_renderer_identity
from fluctara.studio.export_render import render_studio_export
from tests.integration.test_studio_export_render import manifest


@pytest.mark.parametrize(
    "rate", [8000, 11025, 12000, 16000, 22050, 24000, 32000, 44100, 48000, 64000, 88200, 96000]
)
@pytest.mark.parametrize(("numerator", "denominator"), [(60000, 1001), (59999, 1000)])
def test_every_admitted_audio_clock_retains_actual_media_duration(
    tmp_path: Path, rate: int, numerator: int, denominator: int
) -> None:
    """Preserve original PCM and rational video ticks at every admitted AAC sample rate."""
    encoder, probe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    assert encoder is not None and probe is not None
    payload = manifest(rate=rate).model_dump(mode="json")
    payload.update(
        schema_version="fluctara.studio-audiovisual-export.v1",
        renderer=studio_renderer_identity(ffmpeg=encoder, ffprobe=probe).model_dump(mode="json"),
        settings={
            "format": "audiovisual",
            "bit_depth": 24,
            "video": {
                "width": 640,
                "height": 360,
                "frame_rate": {"numerator": numerator, "denominator": denominator},
                "scenes": [{"start_audio_frame": 0, "figure": "spiral-right", "seed": 42}],
            },
        },
    )
    frozen = StudioExportManifest.model_validate(payload)
    deadline = time.monotonic() + 300

    def checkpoint() -> None:
        """Keep each complete real clock case within its independently finite media budget."""
        if time.monotonic() >= deadline:
            raise TimeoutError("Actual audiovisual clock qualification expired")

    result = render_studio_export(
        "f" * 32,
        frozen,
        tmp_path / "media",
        checkpoint=checkpoint,
        max_master_bytes=2**20,
        max_audiovisual_bytes=8 * 2**20,
        codec_seconds=300,
        ffmpeg=encoder,
        ffprobe=probe,
    )
    with ZipFile(result.path) as package:
        measured = json.loads(package.read("delivery.json"))["observations"]
    for role in ("lossless_master", "upload", "preview"):
        assert measured[role]["duration_verified"] is True
        assert measured[role]["audio_frame_count"] == frozen.frame_count
        assert measured[role]["rational_pts_verified"] is True
    (tmp_path / "qualification.json").write_text(json.dumps(measured, indent=2) + "\n")
