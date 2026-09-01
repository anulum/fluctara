# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Paid custody staging command tests
"""Runtime and failure contracts for staging paid audio and video objects."""

from __future__ import annotations

import hashlib
import json
import runpy
import sys
from pathlib import Path
from typing import Any

import pytest
from tools import stage_release_custody as custody


def digest(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def release_record(slug: str, filename: str, format_id: str, payload: bytes) -> dict[str, Any]:
    return {
        "slug": slug,
        "template_id": f"{slug}_template",
        "formats": {
            format_id: {
                "file": filename,
                "bytes": len(payload),
                "sha256": digest(payload),
            }
        },
    }


def configure_release(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> tuple[Path, Path, Path, bytes, bytes]:
    """Bind the command to a minimal real audio-and-video release."""

    release_dir = tmp_path / "release"
    video_dir = release_dir / "video"
    release_dir.mkdir()
    video_dir.mkdir()
    audio = b"audio-object"
    video = b"video-object"
    (release_dir / "sample.wav").write_bytes(audio)
    (video_dir / "sample.mp4").write_bytes(video)
    audio_manifest = tmp_path / "audio.json"
    video_manifest = tmp_path / "video.json"
    assets = tmp_path / "assets.json"
    audio_manifest.write_text(
        json.dumps(
            {
                "release_date": "2026-09-01",
                "releases": [release_record("sample", "sample.wav", "wav_48000_24", audio)],
            }
        ),
        encoding="utf-8",
    )
    video_manifest.write_text(
        json.dumps(
            {
                "release_date": "2026-09-01",
                "videos": [release_record("sample", "sample.mp4", "mp4_1080p30", video)],
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(custody, "MANIFEST_PATH", audio_manifest)
    monkeypatch.setattr(custody, "VIDEO_MANIFEST_PATH", video_manifest)
    monkeypatch.setattr(custody, "ASSETS_PATH", assets)
    monkeypatch.setattr(custody, "RELEASE_DIR", release_dir)
    monkeypatch.setattr(custody, "VIDEO_RELEASE_DIR", video_dir)
    return release_dir, video_dir, assets, audio, video


def test_stage_places_audio_and_video_then_verifies_idempotently(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    _, _, assets, audio, video = configure_release(tmp_path, monkeypatch)
    root = tmp_path / "custody"

    assert custody.stage(root, check_only=False) == 0
    exported = json.loads(assets.read_text(encoding="utf-8"))
    assert len(exported["assets"]) == 2
    assert custody.custody_path(root, digest(audio)).read_bytes() == audio
    assert custody.custody_path(root, digest(video)).read_bytes() == video

    assert custody.stage(root, check_only=False) == 0
    assert "already there" in capsys.readouterr().out
    assert custody.stage(root, check_only=True) == 0
    assert "2 objects verified" in capsys.readouterr().out


@pytest.mark.parametrize("missing", ["audio", "video"])
def test_stage_requires_both_manifests(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, missing: str
) -> None:
    configure_release(tmp_path, monkeypatch)
    target = custody.MANIFEST_PATH if missing == "audio" else custody.VIDEO_MANIFEST_PATH
    target.unlink()
    assert custody.stage(tmp_path / "custody", check_only=False) == 1


@pytest.mark.parametrize("fault", ["missing", "length", "digest"])
def test_check_refuses_every_custody_fault(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    _, _, _, audio, _ = configure_release(tmp_path, monkeypatch)
    root = tmp_path / "custody"
    assert custody.stage(root, check_only=False) == 0
    target = custody.custody_path(root, digest(audio))
    if fault == "missing":
        target.unlink()
    elif fault == "length":
        target.unlink()
        target.write_bytes(b"x")
    else:
        target.unlink()
        target.write_bytes(b"wrong-object")
    assert custody.stage(root, check_only=True) == 1


@pytest.mark.parametrize("fault", ["missing", "digest"])
def test_stage_refuses_invalid_source_objects(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, fault: str
) -> None:
    release_dir, _, _, _, _ = configure_release(tmp_path, monkeypatch)
    source = release_dir / "sample.wav"
    if fault == "missing":
        source.unlink()
    else:
        source.write_bytes(b"corrupted")
    assert custody.stage(tmp_path / "custody", check_only=False) == 1


def test_main_resolves_relative_roots_and_reports_contract_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    seen: list[tuple[Path, bool]] = []

    def accept(root: Path, *, check_only: bool) -> int:
        seen.append((root, check_only))
        return 0

    monkeypatch.setattr(custody, "REPO", tmp_path)
    monkeypatch.setattr(custody, "stage", accept)
    monkeypatch.setattr(sys, "argv", ["stage_release_custody.py", "--root", "objects", "--check"])
    assert custody.main() == 0
    assert seen == [((tmp_path / "objects").resolve(), True)]

    def refuse(root: Path, *, check_only: bool) -> int:
        raise custody.CustodyError(f"refused {root} {check_only}")

    monkeypatch.setattr(custody, "stage", refuse)
    monkeypatch.setattr(sys, "argv", ["stage_release_custody.py", "--root", str(tmp_path)])
    assert custody.main() == 1
    assert "refused" in capsys.readouterr().err


def test_module_entry_point_returns_the_cli_status(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(
        sys,
        "argv",
        ["stage_release_custody.py", "--root", str(tmp_path), "--check"],
    )
    assert custody.__file__ is not None
    with pytest.raises(SystemExit) as stopped:
        runpy.run_path(custody.__file__, run_name="__main__")
    assert stopped.value.code == 1
