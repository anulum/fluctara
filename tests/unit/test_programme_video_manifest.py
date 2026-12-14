# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Programme video manifest tests
"""Identity, serialisation and file-integrity evidence for paid MP4 manifests."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import cast

import pytest

from fluctara.audiovisual.programme_video_manifest import (
    PROGRAMME_VIDEO_SCHEMA,
    ProgrammeVideoManifestError,
    programme_video_identity,
    render_video_manifest,
    verify_video_manifest,
    video_entry,
)
from tests.unit._programme_video_samples import (
    json_roundtrip,
    passing_envelope,
    sample_plan,
)


def test_manifest_identity_and_exact_file_verification(tmp_path: Path) -> None:
    """Order-independent build identities verify exact manifest files and reject size drift."""
    plan = sample_plan()
    video = tmp_path / "instant-calm-1min-1080p30.mp4"
    video.write_bytes(b"video bytes")
    identity = programme_video_identity(
        plan,
        audio_sha256="b" * 64,
        safety_report_sha256="c" * 64,
        source_sha256s={"z": "d" * 64, "a": "e" * 64},
    )
    assert identity == programme_video_identity(
        plan,
        audio_sha256="b" * 64,
        safety_report_sha256="c" * 64,
        source_sha256s={"a": "e" * 64, "z": "d" * 64},
    )
    entry = video_entry(
        plan,
        video,
        audio_sha256="b" * 64,
        build_sha256=identity,
        visual_envelope=passing_envelope(),
    )
    manifest = tmp_path / "offer_videos.json"
    manifest.write_text(
        render_video_manifest([entry], release_date="2026-08-30", safety_report_sha256="c" * 64),
        encoding="utf-8",
    )
    assert verify_video_manifest(manifest, tmp_path)["schema_id"] == PROGRAMME_VIDEO_SCHEMA
    video.write_bytes(b"changed")
    with pytest.raises(ProgrammeVideoManifestError, match="size changed"):
        verify_video_manifest(manifest, tmp_path)


def test_manifest_verifier_rejects_every_asset_integrity_failure(tmp_path: Path) -> None:
    """Refuse malformed slugs, path escapes, digest mismatches, failed envelopes and symlinks."""
    video = tmp_path / "video.mp4"
    video.write_bytes(b"abc")
    entry = video_entry(
        sample_plan(),
        video,
        audio_sha256="a" * 64,
        build_sha256="b" * 64,
        visual_envelope=passing_envelope(),
    )

    def verify_changed(change: Callable[[dict[str, object]], None], match: str) -> None:
        """Mutate one manifest copy and assert verification raises the expected error."""
        changed = json_roundtrip(entry)
        change(changed)
        manifest = tmp_path / "changed.json"
        manifest.write_text(
            render_video_manifest(
                [changed], release_date="2026-08-30", safety_report_sha256="c" * 64
            ),
            encoding="utf-8",
        )
        with pytest.raises(ProgrammeVideoManifestError, match=match):
            verify_video_manifest(manifest, tmp_path)

    verify_changed(lambda item: item.__setitem__("slug", ""), "unique strings")
    verify_changed(
        lambda item: cast_formats(item)["mp4_1080p30"].__setitem__("bytes", "3"),
        "invalid types",
    )
    verify_changed(
        lambda item: cast_formats(item)["mp4_1080p30"].__setitem__("file", "../outside.mp4"),
        "escapes",
    )
    verify_changed(
        lambda item: cast_formats(item)["mp4_1080p30"].__setitem__("file", "missing.mp4"),
        "missing",
    )
    verify_changed(
        lambda item: cast_formats(item)["mp4_1080p30"].__setitem__("sha256", "0" * 64),
        "digest changed",
    )
    verify_changed(
        lambda item: cast_envelope(item).__setitem__("passed", False),
        "not passing",
    )
    target = tmp_path / "target.mp4"
    target.write_bytes(b"abc")
    link = tmp_path / "link.mp4"
    link.symlink_to(target)
    with pytest.raises(ProgrammeVideoManifestError, match="ordinary file"):
        video_entry(
            sample_plan(),
            link,
            audio_sha256="a" * 64,
            build_sha256="b" * 64,
            visual_envelope=passing_envelope(),
        )


def cast_formats(value: dict[str, object]) -> dict[str, dict[str, object]]:
    """Return the typed format mapping from a test manifest entry."""

    formats = value["formats"]
    assert isinstance(formats, dict)
    return cast(dict[str, dict[str, object]], formats)


def cast_envelope(value: dict[str, object]) -> dict[str, object]:
    """Return the typed envelope mapping from a test manifest entry."""

    envelope = value["visual_envelope"]
    assert isinstance(envelope, dict)
    return cast(dict[str, object], envelope)


def assert_manifest_refusal(tmp_path: Path, document: str, match: str) -> None:
    """Assert that one malformed on-disk manifest is refused."""

    manifest = tmp_path / "manifest.json"
    manifest.write_text(document, encoding="utf-8")
    with pytest.raises(ProgrammeVideoManifestError, match=match):
        verify_video_manifest(manifest, tmp_path)


def test_manifest_refuses_a_non_object_document(tmp_path: Path) -> None:
    """Reject a top-level JSON array in place of a manifest object."""
    assert_manifest_refusal(tmp_path, "[]", "object")


def test_manifest_refuses_a_missing_schema(tmp_path: Path) -> None:
    """Reject a manifest object missing its declared schema identifier."""
    assert_manifest_refusal(tmp_path, "{}", "schema")


def test_manifest_refuses_a_non_list_video_collection(tmp_path: Path) -> None:
    """Reject a manifest whose ``videos`` field is not a JSON array."""
    assert_manifest_refusal(
        tmp_path,
        '{"schema_id":"fluctara.public-offer-videos.v1","videos":{}}',
        "list",
    )


def test_manifest_refuses_an_entry_without_formats(tmp_path: Path) -> None:
    """Reject a video entry missing its required ``formats`` mapping."""
    assert_manifest_refusal(
        tmp_path,
        '{"schema_id":"fluctara.public-offer-videos.v1","videos":[{"slug":"x"}]}',
        "formats",
    )


def test_manifest_refuses_missing_invalid_and_unsafe_assets(tmp_path: Path) -> None:
    """Reject absent assets, failed visual envelopes, absent manifests and invalid JSON."""
    with pytest.raises(ProgrammeVideoManifestError, match="ordinary file"):
        video_entry(
            sample_plan(),
            tmp_path / "absent.mp4",
            audio_sha256="a" * 64,
            build_sha256="b" * 64,
            visual_envelope=passing_envelope(),
        )
    video = tmp_path / "video.mp4"
    video.write_bytes(b"x")
    with pytest.raises(ProgrammeVideoManifestError, match="failed"):
        video_entry(
            sample_plan(),
            video,
            audio_sha256="a" * 64,
            build_sha256="b" * 64,
            visual_envelope=replace(passing_envelope(), passed=False),
        )
    absent = tmp_path / "absent.json"
    with pytest.raises(ProgrammeVideoManifestError, match="does not exist"):
        verify_video_manifest(absent, tmp_path)
    invalid = tmp_path / "invalid.json"
    invalid.write_text("{", encoding="utf-8")
    with pytest.raises(ProgrammeVideoManifestError, match="valid JSON"):
        verify_video_manifest(invalid, tmp_path)
