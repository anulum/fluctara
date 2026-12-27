# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual audiovisual execution and PCM refusal qualification
"""Refuse invalid execution and a real codec's deliberately altered final PCM."""

import json
import shutil
import sys
import time
from pathlib import Path

import pytest

from fluctara.contracts.studio_export import StudioExportManifest
from fluctara.studio.export_audiovisual_media import render_studio_audiovisual_media
from fluctara.studio.export_codec import StudioExportRenderError
from fluctara.studio.export_render import render_studio_export
from tests.integration.test_studio_export_render import manifest
from tests.unit.test_studio_export_contract import manifest_payload


def frozen_manifest() -> StudioExportManifest:
    """Load the standalone Python/TypeScript original audiovisual contract vector."""
    value: object = json.loads(
        (Path(__file__).parents[1] / "fixtures/studio-audiovisual-vectors.json").read_text()
    )
    assert isinstance(value, dict)
    return StudioExportManifest.model_validate(value["manifest"])


@pytest.mark.parametrize("seconds", [0, 21601, True])
def test_invalid_execution_budget_creates_no_media(tmp_path: Path, seconds: int) -> None:
    """Invalid bounds refuse before opening a master or launching a media process."""
    with pytest.raises(ValueError, match="execution budget"):
        render_studio_audiovisual_media(
            frozen_manifest(),
            tmp_path / "not-opened.wav",
            tmp_path,
            canonical_pcm_sha256="0" * 64,
            checkpoint=lambda: None,
            seconds=seconds,
            max_file_bytes=2**20,
            ffmpeg="must-not-run",
            ffprobe="must-not-run",
            timeout_command="must-not-run",
        )
    assert not list(tmp_path.iterdir())


def test_original_audio_manifest_cannot_start_an_audiovisual_chain(tmp_path: Path) -> None:
    """A standalone audio schema never acquires a video execution path implicitly."""
    with pytest.raises(ValueError, match="explicit frozen settings"):
        render_studio_audiovisual_media(
            StudioExportManifest.model_validate(manifest_payload(timeline=False)),
            tmp_path / "not-opened.wav",
            tmp_path,
            canonical_pcm_sha256="0" * 64,
            checkpoint=lambda: None,
            seconds=1,
            max_file_bytes=2**20,
            ffmpeg="must-not-run",
            ffprobe="must-not-run",
            timeout_command="must-not-run",
        )
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("bound", [0, True, 2**33])
def test_invalid_review_package_budget_creates_no_master(tmp_path: Path, bound: int) -> None:
    """The public renderer refuses invalid AV file limits before creating its private workspace."""
    with pytest.raises(ValueError, match="audiovisual package byte bound"):
        render_studio_export(
            "a" * 32,
            frozen_manifest(),
            tmp_path / "not-created",
            checkpoint=lambda: None,
            max_master_bytes=2**26,
            codec_seconds=300,
            max_audiovisual_bytes=bound,
        )
    assert not list(tmp_path.iterdir())


def test_elapsed_owner_budget_is_not_renewed_after_a_slow_checkpoint(tmp_path: Path) -> None:
    """Time spent in an actual delayed cancellation check remains part of the original budget."""
    with pytest.raises(StudioExportRenderError, match="media budget elapsed"):
        render_studio_audiovisual_media(
            frozen_manifest(),
            tmp_path / "not-opened.wav",
            tmp_path,
            canonical_pcm_sha256="0" * 64,
            checkpoint=lambda: time.sleep(1.05),
            seconds=1,
            max_file_bytes=2**20,
            ffmpeg="must-not-run",
            ffprobe="must-not-run",
            timeout_command="must-not-run",
        )
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("fault", ["digest", "excess-bytes"])
def test_actual_media_refuses_final_pcm_corruption(tmp_path: Path, fault: str) -> None:
    """Real original audio, video codecs and probes cannot conceal altered decoded PCM custody."""
    encoder, probe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    assert encoder is not None and probe is not None
    deadline = time.monotonic() + 300

    def checkpoint() -> None:
        """Keep the complete actual negative media chain within its unchanged finite budget."""
        if time.monotonic() >= deadline:
            raise TimeoutError("Actual PCM refusal exceeded its qualification budget")

    original = manifest()
    audio = render_studio_export(
        "d" * 32,
        original,
        tmp_path / "original",
        checkpoint=checkpoint,
        max_master_bytes=2**20,
        codec_seconds=300,
    )
    payload = original.model_dump(mode="json")
    payload.update(schema_version="fluctara.studio-audiovisual-export.v1")
    payload["renderer"]["renderer"] = "fluctara.studio-audiovisual-renderer.v1"
    payload["settings"] = frozen_manifest().settings.model_dump(mode="json")
    frozen = StudioExportManifest.model_validate(payload)
    workspace = tmp_path / "media"
    workspace.mkdir(mode=0o700)
    if fault == "excess-bytes":
        wrapper = tmp_path / "faulted-decoder"
        wrapper.write_text(
            f"#!{sys.executable}\n"
            "import os,subprocess,sys\n"
            f"encoder={encoder!r}\n"
            "args=sys.argv[1:]\n"
            "if args[-1]=='pipe:1' and '0:a:0' in args:\n"
            "    result=subprocess.run([encoder,*args],check=True)\n"
            "    os.write(1,b'x')\n"
            "else:\n"
            "    os.execv(encoder,[encoder,*args])\n"
        )
        wrapper.chmod(0o700)
        encoder = str(wrapper)
    expected = "0" * 64 if fault == "digest" else audio.receipt.canonical_pcm_sha256
    failure = (
        "differs from the original saved master"
        if fault == "digest"
        else "exceeds its original master"
    )
    with pytest.raises(StudioExportRenderError, match=failure):
        render_studio_audiovisual_media(
            frozen,
            audio.path,
            workspace,
            canonical_pcm_sha256=expected,
            checkpoint=checkpoint,
            seconds=300,
            max_file_bytes=2**20,
            ffmpeg=encoder,
            ffprobe=probe,
            timeout_command="timeout",
        )
    assert (workspace / "master.nut").stat().st_size > 0
    assert (workspace / "lossless-audio-decode.log").exists()
    assert not (workspace / "package.zip").exists()
