# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Paid programme video manifests
"""Canonical identities and verification for paid audiovisual releases."""

from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import cast

from fluctara.audiovisual.film_manifest import VisualEnvelope, sha256_file
from fluctara.audiovisual.programme_video_plan import ProgrammeVideoPlan
from fluctara.canonical import canonical_digest

PROGRAMME_VIDEO_SCHEMA = "fluctara.public-offer-videos.v1"
VIDEO_FORMAT_ID = "mp4_1080p30"


class ProgrammeVideoManifestError(ValueError):
    """A paid-video record whose identity, shape, or bytes disagree."""


def programme_video_identity(
    plan: ProgrammeVideoPlan,
    *,
    audio_sha256: str,
    safety_report_sha256: str,
    source_sha256s: dict[str, str],
) -> str:
    """Return the deterministic identity of the audiovisual render inputs."""

    return canonical_digest(
        {
            "plan": asdict(plan),
            "audio_sha256": audio_sha256,
            "safety_report_sha256": safety_report_sha256,
            "source_sha256s": dict(sorted(source_sha256s.items())),
            "video_codec": "h264",
            "audio_codec": "aac",
            "pixel_format": "yuv420p",
            "colour_space": "bt709",
            "crf": 18,
        }
    )


def video_entry(
    plan: ProgrammeVideoPlan,
    video: Path,
    *,
    audio_sha256: str,
    build_sha256: str,
    visual_envelope: VisualEnvelope,
) -> dict[str, object]:
    """Return the canonical manifest entry for one verified MP4."""

    if not video.is_file() or video.is_symlink():
        raise ProgrammeVideoManifestError("a programme video must be an ordinary file")
    if not visual_envelope.passed:
        raise ProgrammeVideoManifestError("a programme video cycle failed its visual envelope")
    return {
        "slug": plan.slug,
        "template_id": plan.template_id,
        "minutes": plan.minutes,
        "figure": plan.figure,
        "width": plan.width,
        "height": plan.height,
        "frame_rate": plan.frame_rate,
        "frame_count": plan.frame_count,
        "audio_source_sha256": audio_sha256,
        "build_sha256": build_sha256,
        "phases": [asdict(phase) for phase in plan.phases],
        "visual_envelope": asdict(visual_envelope),
        "formats": {
            VIDEO_FORMAT_ID: {
                "file": video.name,
                "bytes": video.stat().st_size,
                "sha256": sha256_file(video),
                "media_type": "video/mp4",
                "video_codec": "h264",
                "audio_codec": "aac",
                "pixel_format": "yuv420p",
                "colour_space": "bt709",
            }
        },
    }


def render_video_manifest(
    entries: list[dict[str, object]],
    *,
    release_date: str,
    safety_report_sha256: str,
) -> str:
    """Return stable JSON bytes for the complete paid-video catalogue."""

    payload = {
        "schema_id": PROGRAMME_VIDEO_SCHEMA,
        "release_date": release_date,
        "safety_report_sha256": safety_report_sha256,
        "screening_boundary": (
            "Geometry-only screening; display luminance is not measured "
            "and safety is not certified."
        ),
        "videos": entries,
    }
    return json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def _mapping(value: object, field: str) -> dict[str, object]:
    if not isinstance(value, dict) or any(not isinstance(key, str) for key in value):
        raise ProgrammeVideoManifestError(f"{field} must be an object")
    return cast(dict[str, object], value)


def _list(value: object, field: str) -> list[object]:
    if not isinstance(value, list):
        raise ProgrammeVideoManifestError(f"{field} must be a list")
    return cast(list[object], value)


def verify_video_manifest(path: Path, release_dir: Path) -> dict[str, object]:
    """Verify schema, unique offers, containment, size and SHA-256 of every MP4."""

    if not path.is_file():
        raise ProgrammeVideoManifestError("programme video manifest does not exist")
    try:
        decoded = cast(object, json.loads(path.read_text(encoding="utf-8")))
    except json.JSONDecodeError as exc:
        raise ProgrammeVideoManifestError("programme video manifest is not valid JSON") from exc
    manifest = _mapping(decoded, "manifest")
    if manifest.get("schema_id") != PROGRAMME_VIDEO_SCHEMA:
        raise ProgrammeVideoManifestError("programme video manifest schema is not supported")
    videos = _list(manifest.get("videos"), "videos")
    seen: set[str] = set()
    root = release_dir.resolve()
    for raw_video in videos:
        video = _mapping(raw_video, "video")
        slug = video.get("slug")
        if not isinstance(slug, str) or not slug or slug in seen:
            raise ProgrammeVideoManifestError("programme video slugs must be unique strings")
        seen.add(slug)
        formats = _mapping(video.get("formats"), f"{slug}.formats")
        record = _mapping(formats.get(VIDEO_FORMAT_ID), f"{slug}.{VIDEO_FORMAT_ID}")
        filename = record.get("file")
        expected_size = record.get("bytes")
        expected_digest = record.get("sha256")
        if (
            not isinstance(filename, str)
            or not isinstance(expected_size, int)
            or not isinstance(expected_digest, str)
        ):
            raise ProgrammeVideoManifestError(f"{slug}: video asset fields have invalid types")
        raw_candidate = root / filename
        candidate = raw_candidate.resolve()
        try:
            candidate.relative_to(root)
        except ValueError as exc:
            raise ProgrammeVideoManifestError(
                f"{slug}: video path escapes the release root"
            ) from exc
        if not raw_candidate.is_file() or raw_candidate.is_symlink():
            raise ProgrammeVideoManifestError(f"{slug}: programme video is missing")
        if candidate.stat().st_size != expected_size:
            raise ProgrammeVideoManifestError(f"{slug}: programme video size changed")
        if sha256_file(candidate) != expected_digest:
            raise ProgrammeVideoManifestError(f"{slug}: programme video digest changed")
        envelope = _mapping(video.get("visual_envelope"), f"{slug}.visual_envelope")
        if envelope.get("passed") is not True:
            raise ProgrammeVideoManifestError(f"{slug}: visual envelope is not passing")
    return manifest
