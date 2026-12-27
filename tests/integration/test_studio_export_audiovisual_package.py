# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Actual audiovisual package integrity and custody qualification
"""Package actual decoded native media and reject changed roles, metadata and assets."""

import copy
import hashlib
import json
import shutil
import stat
import struct
from collections.abc import Callable
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

import pytest

from fluctara.contracts.studio_export import StudioExportManifest
from fluctara.studio.export_audiovisual_package import (
    build_studio_audiovisual_package,
    verify_studio_audiovisual_package,
)
from fluctara.studio.export_codec import StudioExportRenderError
from fluctara.studio.export_identity import studio_renderer_identity
from fluctara.studio.export_render import render_studio_export
from tests.integration.test_studio_export_render import manifest
from tests.unit.test_studio_export_contract import manifest_payload

PackageFixture = tuple[StudioExportManifest, Path, dict[str, object]]


@pytest.fixture(scope="module")
def actual_package(tmp_path_factory: pytest.TempPathFactory) -> PackageFixture:
    """Produce one complete package through actual native audio, codecs and decoding."""
    encoder, probe = shutil.which("ffmpeg"), shutil.which("ffprobe")
    assert encoder is not None and probe is not None
    original = manifest()
    payload = original.model_dump(mode="json")
    payload.update(
        schema_version="fluctara.studio-audiovisual-export.v1",
        renderer=studio_renderer_identity(ffmpeg=encoder, ffprobe=probe).model_dump(mode="json"),
        settings={
            "format": "audiovisual",
            "bit_depth": 24,
            "video": {
                "width": 640,
                "height": 360,
                "frame_rate": {"numerator": 30000, "denominator": 1001},
                "scenes": [{"start_audio_frame": 0, "figure": "spiral-right", "seed": 42}],
            },
        },
    )
    frozen = StudioExportManifest.model_validate(payload)
    workspace = tmp_path_factory.mktemp("actual-package") / "media"
    result = render_studio_export(
        "e" * 32,
        frozen,
        workspace,
        checkpoint=lambda: None,
        max_master_bytes=2**20,
        max_audiovisual_bytes=8 * 2**20,
        codec_seconds=300,
        ffmpeg=encoder,
        ffprobe=probe,
    )
    assert result.path == workspace / "package.zip"
    assert result.receipt.media_type == "application/zip"
    assert (
        hashlib.sha256(result.path.read_bytes()).hexdigest()
        == result.receipt.artifact.artifact_sha256
    )
    with ZipFile(result.path) as package:
        metadata: object = json.loads(package.read("delivery.json"))
    assert isinstance(metadata, dict) and isinstance(metadata["observations"], dict)
    return frozen, workspace, metadata["observations"]


def copy_assets(source: Path, destination: Path) -> None:
    """Copy only the producer's five already-qualified original media assets for a bounded case."""
    for filename in ("master.nut", "upload.mp4", "preview.mp4", "poster.png", "master.wav"):
        shutil.copyfile(source / filename, destination / filename)


def rewrite_package(
    source: Path,
    destination: Path,
    *,
    fault: str,
    change: Callable[[dict[str, object]], None] | None = None,
) -> None:
    """Alter an actual archive boundary, recomputing ZIP CRCs for deliberate inner corruption."""
    with ZipFile(source) as original, ZipFile(destination, "w") as altered:
        for entry in original.infolist():
            if fault == "missing" and entry.filename == "poster.png":
                continue
            info = copy.copy(entry)
            data = original.read(entry)
            if entry.filename == "delivery.json":
                if fault == "metadata-size":
                    data = b" " * (2**20 + 1)
                elif change is not None:
                    value: object = json.loads(data)
                    assert isinstance(value, dict)
                    change(value)
                    data = json.dumps(value).encode()
            if entry.filename == "poster.png":
                if fault == "symlink":
                    info.external_attr = (stat.S_IFLNK | 0o600) << 16
                elif fault == "compression":
                    info.compress_type = ZIP_DEFLATED
                elif fault == "asset-bytes":
                    data = bytes([data[0] ^ 1]) + data[1:]
            altered.writestr(info, data)


def test_same_actual_assets_and_manifest_rebuild_identical_package_bytes(
    actual_package: PackageFixture, tmp_path: Path
) -> None:
    """Fixed archive metadata makes an unchanged measured asset set reproducible locally."""
    frozen, source, observations = actual_package
    copy_assets(source, tmp_path)
    rebuilt = build_studio_audiovisual_package(
        frozen, tmp_path, observations, checkpoint=lambda: None, max_package_bytes=8 * 2**20
    )
    assert rebuilt.read_bytes() == (source / "package.zip").read_bytes()
    assert verify_studio_audiovisual_package(
        rebuilt, frozen, checkpoint=lambda: None, max_package_bytes=8 * 2**20
    )["input_manifest"] == frozen.model_dump(mode="json")


def test_actual_small_package_fits_the_supported_one_mib_operator_limit(
    actual_package: PackageFixture, tmp_path: Path
) -> None:
    """A configured one-MiB ceiling admits an actual smaller file with unchanged hard bounds."""
    frozen, source, observations = actual_package
    assert (source / "package.zip").stat().st_size < 2**20
    copy_assets(source, tmp_path)
    rebuilt = build_studio_audiovisual_package(
        frozen, tmp_path, observations, checkpoint=lambda: None, max_package_bytes=2**20
    )
    assert rebuilt.read_bytes() == (source / "package.zip").read_bytes()


@pytest.mark.parametrize(
    "fault", ["missing", "symlink", "empty", "asset-size", "whole-size", "metadata-size"]
)
def test_invalid_actual_asset_custody_cannot_produce_a_package(
    actual_package: PackageFixture, tmp_path: Path, fault: str
) -> None:
    """Missing/linked/empty assets and bounded metadata fail before a complete ZIP exists."""
    frozen, source, observations = actual_package
    copy_assets(source, tmp_path)
    poster = tmp_path / "poster.png"
    if fault in {"missing", "symlink"}:
        poster.unlink()
        if fault == "symlink":
            poster.symlink_to(source / "poster.png")
    elif fault == "empty":
        poster.write_bytes(b"")
    measured: dict[str, object] = (
        {"oversized": "x" * 2**20} if fault == "metadata-size" else observations
    )
    bound = (
        100
        if fault == "asset-size"
        else (source / "package.zip").stat().st_size - 1
        if fault == "whole-size"
        else 8 * 2**20
    )
    with pytest.raises(StudioExportRenderError):
        build_studio_audiovisual_package(
            frozen, tmp_path, measured, checkpoint=lambda: None, max_package_bytes=bound
        )
    assert not (tmp_path / "package.zip").exists()


@pytest.mark.parametrize("fault", ["stream-growth", "directory-growth"])
def test_late_actual_asset_growth_cannot_bypass_the_whole_archive_bound(
    actual_package: PackageFixture, tmp_path: Path, fault: str
) -> None:
    """A late file change remains bounded during writing and directory close."""
    frozen, source, observations = actual_package
    copy_assets(source, tmp_path)
    bound, changed = 2 * 2**20, False
    with ZipFile(source / "package.zip") as original:
        raw = (source / "package.zip").read_bytes()
        directory = struct.unpack_from("<I", raw, len(raw) - 6)[0]
        overhead = directory - sum(entry.file_size for entry in original.infolist())

    def grow() -> None:
        """Mutate the owned copy after the writer has passed initial byte admission."""
        nonlocal changed
        if changed or not (tmp_path / "package.zip").exists():
            return
        changed = True
        other_bytes = sum(
            (tmp_path / filename).stat().st_size
            for filename in (
                "master.nut",
                "upload.mp4",
                "preview.mp4",
                "poster.png",
                "delivery.json",
                "review.txt",
            )
        )
        size = bound + 1 if fault == "stream-growth" else bound - 1 - other_bytes - overhead
        assert size > (tmp_path / "master.wav").stat().st_size
        with (tmp_path / "master.wav").open("r+b") as output:
            output.truncate(size)

    failure = "package exceeded its bound" if fault == "stream-growth" else "directory exceeds"
    with pytest.raises(StudioExportRenderError, match=failure):
        build_studio_audiovisual_package(
            frozen, tmp_path, observations, checkpoint=grow, max_package_bytes=bound
        )
    assert changed and (tmp_path / "package.zip").exists()


@pytest.mark.parametrize("bound", [0, True, 2**32 + 65537])
def test_invalid_package_bound_leaves_existing_assets_untouched(
    actual_package: PackageFixture, tmp_path: Path, bound: int
) -> None:
    """Invalid execution declarations refuse before acquiring any new filesystem output."""
    frozen, _, observations = actual_package
    with pytest.raises(ValueError, match="package byte bound"):
        build_studio_audiovisual_package(
            frozen, tmp_path, observations, checkpoint=lambda: None, max_package_bytes=bound
        )
    assert not list(tmp_path.iterdir())


def test_audio_only_manifest_cannot_relabel_assets_as_an_audiovisual_package(
    tmp_path: Path,
) -> None:
    """The package builder requires the separately validated audiovisual schema."""
    with pytest.raises(ValueError, match="explicit audiovisual manifest"):
        build_studio_audiovisual_package(
            StudioExportManifest.model_validate(manifest_payload(timeline=False)),
            tmp_path,
            {},
            checkpoint=lambda: None,
            max_package_bytes=2**20,
        )
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(
    "fault", ["missing", "symlink", "compression", "asset-bytes", "metadata-size"]
)
def test_archive_structure_or_actual_asset_change_refuses(
    actual_package: PackageFixture, tmp_path: Path, fault: str
) -> None:
    """A rewritten ZIP cannot change ordinary fixed roles or any original measured asset."""
    frozen, source, _ = actual_package
    destination = tmp_path / "changed.zip"
    rewrite_package(source / "package.zip", destination, fault=fault)
    with pytest.raises(StudioExportRenderError):
        verify_studio_audiovisual_package(
            destination, frozen, max_package_bytes=8 * 2**20, checkpoint=lambda: None
        )


@pytest.mark.parametrize(
    "fault",
    [
        "schema",
        "publication",
        "input-digest",
        "input-manifest",
        "assets-type",
        "assets-count",
        "asset-record",
        "asset-role",
        "duplicate-role",
        "asset-file",
        "asset-size",
        "asset-digest",
    ],
)
def test_changed_inner_declarations_cannot_rebind_actual_assets(
    actual_package: PackageFixture, tmp_path: Path, fault: str
) -> None:
    """Valid ZIP CRCs do not make a changed manifest, role, byte count or digest trustworthy."""
    frozen, source, _ = actual_package

    def change(value: dict[str, object]) -> None:
        """Change exactly one declaration in metadata from the actual successful producer."""
        if fault == "schema":
            value["schema_version"] = "future"
        elif fault == "publication":
            value["publication_state"] = "published"
        elif fault == "input-digest":
            value["input_manifest_sha256"] = "0" * 64
        elif fault == "input-manifest":
            value["input_manifest"] = {}
        elif fault == "assets-type":
            value["assets"] = None
        else:
            assets = value["assets"]
            assert isinstance(assets, list)
            if fault == "assets-count":
                assets.pop()
            elif fault == "asset-record":
                assets[0] = None
            else:
                asset = assets[0]
                assert isinstance(asset, dict)
                if fault == "asset-role":
                    asset["role"] = "unknown"
                elif fault == "duplicate-role":
                    assert isinstance(assets[1], dict)
                    asset["role"] = assets[1]["role"]
                elif fault == "asset-file":
                    asset["file"] = "other.nut"
                elif fault == "asset-size":
                    asset["bytes"] = 0
                else:
                    asset["sha256"] = "0" * 64

    destination = tmp_path / "changed.zip"
    rewrite_package(source / "package.zip", destination, fault=fault, change=change)
    with pytest.raises(StudioExportRenderError):
        verify_studio_audiovisual_package(
            destination, frozen, max_package_bytes=8 * 2**20, checkpoint=lambda: None
        )


def test_missing_linked_or_oversized_archive_refuses_before_read(
    actual_package: PackageFixture, tmp_path: Path
) -> None:
    """Physical package custody remains required even when the expected manifest is valid."""
    frozen, source, _ = actual_package
    linked = tmp_path / "linked.zip"
    linked.symlink_to(source / "package.zip")
    for path, bound in [
        (tmp_path / "absent.zip", 8 * 2**20),
        (linked, 8 * 2**20),
        (source / "package.zip", 1),
    ]:
        with pytest.raises(StudioExportRenderError, match="custody is unavailable"):
            verify_studio_audiovisual_package(
                path, frozen, max_package_bytes=bound, checkpoint=lambda: None
            )


def test_cancelled_archive_verification_preserves_original_bytes(
    actual_package: PackageFixture,
) -> None:
    """Cancellation during an actual ZIP asset read never mutates original successful custody."""
    frozen, source, _ = actual_package
    original = (source / "package.zip").read_bytes()

    def cancel() -> None:
        """Inject a cancellation at the real streamed read checkpoint."""
        raise InterruptedError("Original verification cancelled")

    with pytest.raises(InterruptedError):
        verify_studio_audiovisual_package(
            source / "package.zip", frozen, max_package_bytes=8 * 2**20, checkpoint=cancel
        )
    assert (source / "package.zip").read_bytes() == original
