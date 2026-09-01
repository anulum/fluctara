#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Verify paid audiovisual release identity
"""Prove paid MP4 bytes and identities against the current reviewed inputs."""

from __future__ import annotations

import argparse
import sys
from dataclasses import asdict
from pathlib import Path
from typing import cast

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO))

from fluctara.audiovisual.film_manifest import sha256_file  # noqa: E402
from fluctara.audiovisual.film_media import FilmRenderError  # noqa: E402
from fluctara.audiovisual.programme_video_manifest import (  # noqa: E402
    ProgrammeVideoManifestError,
    programme_video_identity,
    verify_video_manifest,
)
from fluctara.audiovisual.programme_video_plan import (  # noqa: E402
    ProgrammeVideoPlan,
    ProgrammeVideoPlanError,
)
from tools import build_offer_videos as videos  # noqa: E402
from tools import offer_video_catalogue as catalogue  # noqa: E402


class OfferVideoReleaseError(RuntimeError):
    """A paid-video release that does not belong to the current source truth."""


def _entries(value: object) -> list[dict[str, object]]:
    """Return a typed manifest video collection."""

    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise OfferVideoReleaseError("video manifest entries are not objects")
    return [cast(dict[str, object], item) for item in value]


def _wav_sha256(release: dict[str, object], slug: str) -> str:
    """Return the reviewed WAV digest used by one programme video."""

    formats = release.get("formats")
    if not isinstance(formats, dict):
        raise OfferVideoReleaseError(f"{slug}: audio formats are missing")
    wav = formats.get("wav_48000_24")
    if not isinstance(wav, dict) or not isinstance(wav.get("sha256"), str):
        raise OfferVideoReleaseError(f"{slug}: reviewed WAV digest is missing")
    return str(wav["sha256"])


def verify_current_identities(
    manifest: dict[str, object],
    planned: list[tuple[ProgrammeVideoPlan, dict[str, object]]],
    *,
    release_date: str,
    safety_report_sha256: str,
    renderer_source_sha256s: dict[str, str],
) -> None:
    """Refuse any manifest entry not derived from the current reviewed inputs."""

    if manifest.get("release_date") != release_date:
        raise OfferVideoReleaseError("video manifest release date is stale")
    if manifest.get("safety_report_sha256") != safety_report_sha256:
        raise OfferVideoReleaseError("video manifest safety report is stale")
    entries = _entries(manifest.get("videos"))
    by_slug = {str(entry.get("slug")): entry for entry in entries}
    if len(by_slug) != len(entries):
        raise OfferVideoReleaseError("video manifest contains duplicate slugs")

    expected_slugs = {plan.slug for plan, _ in planned}
    if set(by_slug) != expected_slugs:
        raise OfferVideoReleaseError("video manifest does not cover the current offer shelf")
    for plan, release in planned:
        entry = by_slug[plan.slug]
        audio_sha256 = _wav_sha256(release, plan.slug)
        expected_identity = programme_video_identity(
            plan,
            audio_sha256=audio_sha256,
            safety_report_sha256=safety_report_sha256,
            source_sha256s=renderer_source_sha256s,
        )
        expected_fields: dict[str, object] = {
            "template_id": plan.template_id,
            "minutes": plan.minutes,
            "figure": plan.figure,
            "width": plan.width,
            "height": plan.height,
            "frame_rate": plan.frame_rate,
            "frame_count": plan.frame_count,
            "phases": [asdict(phase) for phase in plan.phases],
            "audio_source_sha256": audio_sha256,
            "build_sha256": expected_identity,
        }
        for field, expected in expected_fields.items():
            if entry.get(field) != expected:
                raise OfferVideoReleaseError(f"{plan.slug}: {field} is stale")


def parser() -> argparse.ArgumentParser:
    """Return the complete release-verification command contract."""

    command = argparse.ArgumentParser(description=__doc__)
    command.add_argument("--manifest", type=Path, default=catalogue.VIDEO_MANIFEST_PATH)
    command.add_argument("--output-dir", type=Path, default=catalogue.VIDEO_RELEASE_DIR)
    command.add_argument("--ffprobe", default="ffprobe")
    return command


def main() -> int:
    """Verify media bytes first and then bind them to current source truth."""

    arguments = parser().parse_args()
    try:
        videos.verify_all(
            manifest_path=arguments.manifest,
            output_dir=arguments.output_dir,
            ffprobe=arguments.ffprobe,
        )
        manifest = verify_video_manifest(arguments.manifest, arguments.output_dir)
        audio_manifest = catalogue.load_mapping(catalogue.AUDIO_MANIFEST_PATH)
        verify_current_identities(
            manifest,
            catalogue.plans(),
            release_date=str(audio_manifest.get("release_date")),
            safety_report_sha256=sha256_file(catalogue.SAFETY_REPORT_PATH),
            renderer_source_sha256s=catalogue.source_sha256s(),
        )
    except (
        FilmRenderError,
        OfferVideoReleaseError,
        ProgrammeVideoManifestError,
        ProgrammeVideoPlanError,
        catalogue.OfferVideoError,
    ) as exc:
        print(f"offer-video-release: FAIL — {exc}", file=sys.stderr)
        return 1
    print("offer-video-release: PASS (15 audiovisual programmes are current)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
