# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Governed YouTube Preview Package Tests
"""Real-file public-surface tests for local not-uploaded preview packages."""

from __future__ import annotations

import json
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from fluctara.programmes.build import build_programme_candidate
from fluctara.programmes.youtube_preview import (
    YOUTUBE_PLATFORM_BOUNDARY,
    YOUTUBE_PREVIEW_FILENAME,
    YouTubePreviewPackageV1,
    YouTubePreviewViolation,
    build_youtube_preview_package,
    canonical_youtube_preview_json,
    load_youtube_preview_package,
    seal_youtube_preview_package,
    youtube_preview_package_digest,
)
from tests.fixtures.programme_build_test_support import create_programme_build_fixture

UPLOAD_ASSET_ID = "asset.alpha-focus.youtube"


def _candidate(root: Path) -> Path:
    fixture = create_programme_build_fixture(root, include_youtube=True)
    return build_programme_candidate(
        build_id="build.alpha-focus.youtube.1",
        built_at=datetime(2026, 8, 26, tzinfo=UTC),
        passport=fixture.passport,
        primary_root=fixture.primary_root,
        confirmation_root=fixture.confirmation_root,
        release_root=fixture.release_root,
        gate_results=fixture.gates,
        output_root=fixture.output_root,
    )


def _package(root: Path) -> Path:
    return build_youtube_preview_package(
        package_id="youtube.alpha-focus.1",
        candidate_dir=_candidate(root),
        upload_asset_id=UPLOAD_ASSET_ID,
        output_root=root / "youtube-packages",
    )


def _valid_body() -> dict[str, Any]:
    assets = [
        {
            "asset_id": "asset.caption",
            "role": "captions",
            "original_filename": "media/preview.en.vtt",
            "package_filename": "assets/media/preview.en.vtt",
            "media_type": "text/vtt",
            "artifact_sha256": "1" * 64,
            "byte_length": 10,
            "delivery_class": "exact_download",
        },
        {
            "asset_id": "asset.static",
            "role": "artwork",
            "original_filename": "media/static.png",
            "package_filename": "assets/media/static.png",
            "media_type": "image/png",
            "artifact_sha256": "2" * 64,
            "byte_length": 20,
            "delivery_class": "exact_download",
        },
        {
            "asset_id": "asset.transcript",
            "role": "transcript",
            "original_filename": "media/preview.txt",
            "package_filename": "assets/media/preview.txt",
            "media_type": "text/plain",
            "artifact_sha256": "3" * 64,
            "byte_length": 30,
            "delivery_class": "exact_download",
        },
        {
            "asset_id": "asset.youtube",
            "role": "preview_video",
            "original_filename": "media/preview.mp4",
            "package_filename": "assets/media/preview.mp4",
            "media_type": "video/mp4",
            "artifact_sha256": "4" * 64,
            "byte_length": 40,
            "delivery_class": "platform_transcoded_preview",
            "source_asset_ids": ["asset.master"],
            "publication_targets": ["youtube"],
            "visual_intent": "rhythmic_visual_stimulus",
            "spoken_content": True,
        },
    ]
    return {
        "package_id": "youtube.fixture.1",
        "source_build_id": "build.fixture.1",
        "source_build_manifest_sha256": "5" * 64,
        "source_public_projection_sha256": "6" * 64,
        "passport_sha256": "7" * 64,
        "programme_id": "programme.fixture",
        "programme_version": "1.0.0",
        "upload_asset_id": "asset.youtube",
        "caption_asset_id": "asset.caption",
        "transcript_asset_id": "asset.transcript",
        "static_alternative_asset_id": "asset.static",
        "visual_dose_receipt_sha256": "8" * 64,
        "assets": assets,
        "source_lineage": [
            {
                "asset_id": "asset.master",
                "role": "commercial_audio",
                "filename": "media/master.wav",
                "artifact_sha256": "9" * 64,
                "byte_length": 50,
            }
        ],
        "limitations": ["platform preview only"],
    }


def test_build_copies_exact_upload_accessibility_and_lineage(tmp_path: Path) -> None:
    package = _package(tmp_path)
    manifest = load_youtube_preview_package(package)

    assert manifest.package_state == "not_uploaded"
    assert manifest.upload_asset_id == UPLOAD_ASSET_ID
    assert manifest.platform_boundary == YOUTUBE_PLATFORM_BOUNDARY
    assert manifest.visual_dose_receipt_sha256 == "a" * 64
    assert manifest.source_lineage[0].asset_id == "asset.alpha-focus.master"
    assert {item.role.value for item in manifest.assets} == {
        "artwork",
        "captions",
        "preview_video",
        "transcript",
    }
    assert {
        path.relative_to(package).as_posix() for path in package.rglob("*") if path.is_file()
    } == {
        YOUTUBE_PREVIEW_FILENAME,
        "assets/media/preview-static.png",
        "assets/media/preview.en.txt",
        "assets/media/preview.en.vtt",
        "assets/media/preview.mp4",
    }
    assert json.loads(canonical_youtube_preview_json(manifest))["package_sha256"] == (
        manifest.package_sha256
    )
    assert youtube_preview_package_digest(manifest) == manifest.package_sha256


def test_build_rejects_unknown_upload_asset(tmp_path: Path) -> None:
    with pytest.raises(YouTubePreviewViolation, match="not present"):
        build_youtube_preview_package(
            package_id="youtube.unknown.1",
            candidate_dir=_candidate(tmp_path),
            upload_asset_id="asset.unknown",
            output_root=tmp_path / "packages",
        )


def test_build_rejects_non_youtube_asset(tmp_path: Path) -> None:
    with pytest.raises(YouTubePreviewViolation, match="not an approved YouTube preview"):
        build_youtube_preview_package(
            package_id="youtube.audio.1",
            candidate_dir=_candidate(tmp_path),
            upload_asset_id="asset.alpha-focus.master",
            output_root=tmp_path / "packages",
        )


def test_build_rejects_nested_package_id(tmp_path: Path) -> None:
    with pytest.raises(YouTubePreviewViolation, match="single safe directory component"):
        build_youtube_preview_package(
            package_id="nested/package",
            candidate_dir=tmp_path / "unused",
            upload_asset_id=UPLOAD_ASSET_ID,
            output_root=tmp_path / "packages",
        )


def test_build_rejects_invalid_package_identifier(tmp_path: Path) -> None:
    with pytest.raises(YouTubePreviewViolation, match="manifest failed closed"):
        build_youtube_preview_package(
            package_id="INVALID",
            candidate_dir=_candidate(tmp_path),
            upload_asset_id=UPLOAD_ASSET_ID,
            output_root=tmp_path / "packages",
        )


def test_build_preserves_existing_destination(tmp_path: Path) -> None:
    candidate = _candidate(tmp_path)
    destination = tmp_path / "packages" / "youtube.existing.1"
    destination.mkdir(parents=True)
    marker = destination / "owner-marker"
    marker.write_text("preserve")

    with pytest.raises(YouTubePreviewViolation, match="already exists"):
        build_youtube_preview_package(
            package_id="youtube.existing.1",
            candidate_dir=candidate,
            upload_asset_id=UPLOAD_ASSET_ID,
            output_root=tmp_path / "packages",
        )
    assert marker.read_text() == "preserve"


def test_atomic_rename_race_preserves_competing_destination(tmp_path: Path) -> None:
    candidate = _candidate(tmp_path)
    output_root = tmp_path / "packages"
    destination = output_root / "youtube.race.1"
    marker = destination / "owner-marker"
    competitor_finished = threading.Event()

    def create_competing_destination() -> None:
        deadline = time.monotonic() + 120
        while time.monotonic() < deadline:
            if output_root.exists() and any(output_root.glob(".youtube.race.1.*")):
                destination.mkdir()
                marker.write_text("preserve")
                competitor_finished.set()
                return

    competitor = threading.Thread(target=create_competing_destination)
    competitor.start()
    with pytest.raises(OSError):
        build_youtube_preview_package(
            package_id="youtube.race.1",
            candidate_dir=candidate,
            upload_asset_id=UPLOAD_ASSET_ID,
            output_root=output_root,
        )
    competitor.join(timeout=120)

    assert competitor_finished.is_set()
    assert marker.read_text() == "preserve"
    assert not tuple(output_root.glob(".youtube.race.1.*"))


def test_load_rejects_missing_package(tmp_path: Path) -> None:
    with pytest.raises(YouTubePreviewViolation, match="is missing"):
        load_youtube_preview_package(tmp_path / "missing")


def test_load_rejects_file_package_root(tmp_path: Path) -> None:
    root = tmp_path / "package"
    root.write_text("file")
    with pytest.raises(YouTubePreviewViolation, match="must be a directory"):
        load_youtube_preview_package(root)


def test_load_rejects_symlink_package_root(tmp_path: Path) -> None:
    target = tmp_path / "target"
    target.mkdir()
    root = tmp_path / "package"
    root.symlink_to(target, target_is_directory=True)
    with pytest.raises(YouTubePreviewViolation, match="cannot be a symlink"):
        load_youtube_preview_package(root)


def test_load_rejects_symlink_inside_package(tmp_path: Path) -> None:
    package = _package(tmp_path)
    outside = tmp_path / "outside"
    outside.write_text("outside")
    (package / "unexpected-link").symlink_to(outside)
    with pytest.raises(YouTubePreviewViolation, match="cannot contain symlinks"):
        load_youtube_preview_package(package)


def test_load_rejects_unexpected_file(tmp_path: Path) -> None:
    package = _package(tmp_path)
    (package / "unexpected.bin").write_bytes(b"unexpected")
    with pytest.raises(YouTubePreviewViolation, match="missing or unexpected"):
        load_youtube_preview_package(package)


def test_load_rejects_tampered_asset_bytes(tmp_path: Path) -> None:
    package = _package(tmp_path)
    (package / "assets" / "media" / "preview.mp4").write_bytes(b"tampered")
    with pytest.raises(YouTubePreviewViolation, match="bytes do not match"):
        load_youtube_preview_package(package)


def test_load_rejects_missing_manifest(tmp_path: Path) -> None:
    package = _package(tmp_path)
    (package / YOUTUBE_PREVIEW_FILENAME).unlink()
    with pytest.raises(YouTubePreviewViolation, match="metadata is invalid"):
        load_youtube_preview_package(package)


def test_load_rejects_manifest_directory(tmp_path: Path) -> None:
    package = _package(tmp_path)
    (package / YOUTUBE_PREVIEW_FILENAME).unlink()
    (package / YOUTUBE_PREVIEW_FILENAME).mkdir()
    with pytest.raises(YouTubePreviewViolation, match="metadata is invalid"):
        load_youtube_preview_package(package)


def test_load_rejects_malformed_metadata(tmp_path: Path) -> None:
    package = _package(tmp_path)
    (package / YOUTUBE_PREVIEW_FILENAME).write_text("{")
    with pytest.raises(YouTubePreviewViolation, match="metadata is invalid"):
        load_youtube_preview_package(package)


def test_seal_rejects_unordered_limitations() -> None:
    body = _valid_body()
    body["limitations"] = ["z limitation", "a limitation"]
    with pytest.raises(ValueError, match="limitations must be unique and ascending"):
        seal_youtube_preview_package(body)


def test_seal_rejects_unordered_assets() -> None:
    body = _valid_body()
    body["assets"] = list(reversed(body["assets"]))
    with pytest.raises(ValueError, match="assets must be ascending"):
        seal_youtube_preview_package(body)


def test_seal_rejects_duplicate_asset_ids() -> None:
    body = _valid_body()
    assets = body["assets"]
    assert isinstance(assets, list)
    assets[1]["asset_id"] = "asset.caption"
    with pytest.raises(ValueError, match="IDs and filenames must be unique"):
        seal_youtube_preview_package(body)


def test_seal_rejects_duplicate_package_filenames() -> None:
    body = _valid_body()
    assets = body["assets"]
    assert isinstance(assets, list)
    assets[1]["package_filename"] = assets[0]["package_filename"]
    with pytest.raises(ValueError, match="IDs and filenames must be unique"):
        seal_youtube_preview_package(body)


def test_seal_rejects_non_youtube_upload() -> None:
    body = _valid_body()
    assets = body["assets"]
    assert isinstance(assets, list)
    assets[-1]["publication_targets"] = []
    with pytest.raises(ValueError, match="YouTube platform-transcoded video"):
        seal_youtube_preview_package(body)


def test_seal_rejects_wrong_accessibility_role() -> None:
    body = _valid_body()
    body["caption_asset_id"] = "asset.static"
    with pytest.raises(ValueError, match="wrong role"):
        seal_youtube_preview_package(body)


def test_seal_rejects_an_unlinked_extra_asset() -> None:
    body = _valid_body()
    body["caption_asset_id"] = None
    with pytest.raises(ValueError, match="only the upload and its linked companions"):
        seal_youtube_preview_package(body)


def test_seal_rejects_spoken_upload_without_captions() -> None:
    body = _valid_body()
    assets = body["assets"]
    assert isinstance(assets, list)
    del assets[0]
    body["caption_asset_id"] = None
    with pytest.raises(ValueError, match="spoken upload requires captions"):
        seal_youtube_preview_package(body)


def test_seal_rejects_caption_links_for_nonspoken_upload() -> None:
    body = _valid_body()
    assets = body["assets"]
    assert isinstance(assets, list)
    assets[-1]["spoken_content"] = False
    with pytest.raises(ValueError, match="links require spoken content"):
        seal_youtube_preview_package(body)


def test_seal_rejects_rhythmic_upload_without_dose_evidence() -> None:
    body = _valid_body()
    body["visual_dose_receipt_sha256"] = None
    with pytest.raises(ValueError, match="requires dose evidence"):
        seal_youtube_preview_package(body)


def test_seal_rejects_visual_dose_on_nonrhythmic_upload() -> None:
    body = _valid_body()
    assets = body["assets"]
    assert isinstance(assets, list)
    assets[-1]["visual_intent"] = "explanatory_visualisation"
    with pytest.raises(ValueError, match="reserved for rhythmic uploads"):
        seal_youtube_preview_package(body)


def test_seal_rejects_cymatics_without_provenance_class() -> None:
    body = _valid_body()
    assets = body["assets"]
    assert isinstance(assets, list)
    upload = assets[-1]
    upload["role"] = "cymatics_video"
    upload["visual_intent"] = "cymatics_demonstration"
    body["visual_dose_receipt_sha256"] = None
    with pytest.raises(ValueError, match="explicit provenance class"):
        seal_youtube_preview_package(body)


def test_seal_rejects_cymatics_provenance_on_a_preview_video() -> None:
    body = _valid_body()
    assets = body["assets"]
    assert isinstance(assets, list)
    assets[-1]["cymatics_source_class"] = "simulated"
    with pytest.raises(ValueError, match="reserved for cymatics uploads"):
        seal_youtube_preview_package(body)


def test_seal_rejects_unordered_source_lineage() -> None:
    body = _valid_body()
    lineage = body["source_lineage"]
    assert isinstance(lineage, list)
    lineage.append(
        {
            "asset_id": "asset.earlier",
            "role": "source_material",
            "filename": "source/earlier.bin",
            "artifact_sha256": "a" * 64,
            "byte_length": 10,
        }
    )
    with pytest.raises(ValueError, match="lineage must be ascending"):
        seal_youtube_preview_package(body)


def test_seal_rejects_duplicate_source_lineage_ids() -> None:
    body = _valid_body()
    lineage = body["source_lineage"]
    assert isinstance(lineage, list)
    lineage.append(dict(lineage[0]))
    with pytest.raises(ValueError, match="lineage asset IDs must be unique"):
        seal_youtube_preview_package(body)


def test_seal_rejects_source_lineage_drift() -> None:
    body = _valid_body()
    lineage = body["source_lineage"]
    assert isinstance(lineage, list)
    lineage[0]["asset_id"] = "asset.other"
    with pytest.raises(ValueError, match="must match the upload asset exactly"):
        seal_youtube_preview_package(body)


def test_seal_rejects_unsafe_package_filename() -> None:
    body = _valid_body()
    assets = body["assets"]
    assert isinstance(assets, list)
    assets[0]["package_filename"] = "../caption.vtt"
    with pytest.raises(ValueError, match="normalized safe relative"):
        seal_youtube_preview_package(body)


def test_seal_rejects_unsafe_lineage_filename() -> None:
    body = _valid_body()
    lineage = body["source_lineage"]
    assert isinstance(lineage, list)
    lineage[0]["filename"] = "/master.wav"
    with pytest.raises(ValueError, match="normalized safe relative"):
        seal_youtube_preview_package(body)


def test_model_rejects_a_tampered_package_digest() -> None:
    sealed = seal_youtube_preview_package(_valid_body())
    body = sealed.model_dump(mode="json", by_alias=True)
    body["package_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="does not authenticate"):
        YouTubePreviewPackageV1.model_validate(body)


def test_digest_rejects_an_unsupported_runtime_value() -> None:
    with pytest.raises(TypeError, match="unsupported preview-package value"):
        youtube_preview_package_digest({"unsupported": object()})
