#!/usr/bin/env python3
# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Build paid audiovisual programme variants
"""Build or verify the H.264 MP4 shipped beside each three-format audio set."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import cast

import numpy as np

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "src"))
sys.path.insert(0, str(REPO))

from fluctara.audio.tagging import SessionTags  # noqa: E402
from fluctara.audiovisual.film_manifest import sha256_file  # noqa: E402
from fluctara.audiovisual.film_media import FilmRenderError  # noqa: E402
from fluctara.audiovisual.programme_video_audio import (  # noqa: E402
    ProgrammeVideoAudioError,
    measure_interchannel_beat,
)
from fluctara.audiovisual.programme_video_manifest import (  # noqa: E402
    programme_video_identity,
    render_video_manifest,
    verify_video_manifest,
    video_entry,
)
from fluctara.audiovisual.programme_video_media import render_programme_video  # noqa: E402
from fluctara.audiovisual.programme_video_plan import (  # noqa: E402
    VIDEO_FORMAT_ID,
    ProgrammeVideoPlan,
    ProgrammeVideoPlanError,
)
from fluctara.audiovisual.programme_video_probe import (  # noqa: E402
    decode_audio_window,
    probe_programme_video,
)
from tools.offer_video_catalogue import (  # noqa: E402
    AUDIO_MANIFEST_PATH,
    AUDIO_RELEASE_DIR,
    SAFETY_REPORT_PATH,
    VIDEO_MANIFEST_PATH,
    VIDEO_RELEASE_DIR,
    OfferVideoError,
    load_mapping,
    object_list,
    plans,
    source_sha256s,
)

MEASURE_SECONDS = 12.0
BEAT_TOLERANCE_HZ = 0.01
PEAK_CEILING = 0.99


def _wav_record(release: dict[str, object]) -> dict[str, object]:
    formats = release.get("formats")
    if not isinstance(formats, dict) or not isinstance(formats.get("wav_48000_24"), dict):
        raise OfferVideoError(f"{release.get('slug')}: reviewed WAV is missing")
    return cast(dict[str, object], formats["wav_48000_24"])


def _tags(plan: ProgrammeVideoPlan, release: dict[str, object], build_sha256: str) -> SessionTags:
    return SessionTags(
        title=plan.title,
        programme_id=plan.template_id,
        programme_version=str(load_mapping(AUDIO_MANIFEST_PATH).get("release_date")),
        band=str(release.get("band")),
        beat_hz=float(str(release.get("beat_hz"))),
        carrier_hz=float(str(release.get("carrier_hz"))),
        duration_minutes=plan.minutes,
        build_sha256=build_sha256,
        release_date=str(load_mapping(AUDIO_MANIFEST_PATH).get("release_date")),
    )


def _measure_video(path: Path, release: dict[str, object]) -> tuple[float, float]:
    start = float(str(release.get("main_phase_starts_at_minute"))) * 60.0
    decoded = decode_audio_window(path, start, MEASURE_SECONDS)
    if len(decoded) < 48_000 * 5:
        raise OfferVideoError(f"{release.get('slug')}: decoded video audio is too short")
    measured = measure_interchannel_beat(decoded[:, 0], decoded[:, 1])
    peak = float(np.max(np.abs(decoded)))
    expected = float(str(release.get("beat_hz")))
    if abs(measured - expected) > BEAT_TOLERANCE_HZ:
        raise OfferVideoError(
            f"{release.get('slug')}: MP4 audio beat is {measured:.4f} Hz, expected {expected:g} Hz"
        )
    if peak > PEAK_CEILING:
        raise OfferVideoError(f"{release.get('slug')}: MP4 audio peak {peak:.4f} would clip")
    return measured, peak


def build_one(
    plan: ProgrammeVideoPlan,
    release: dict[str, object],
    *,
    output_dir: Path,
    safety_report_sha256: str,
    renderer_sha256s: dict[str, str],
    ffmpeg: str,
    ffprobe: str,
) -> dict[str, object]:
    """Render and independently verify one catalogue MP4."""

    wav = _wav_record(release)
    audio = AUDIO_RELEASE_DIR / str(wav.get("file"))
    audio_sha256 = str(wav.get("sha256"))
    if not audio.is_file() or sha256_file(audio) != audio_sha256:
        raise OfferVideoError(f"{plan.slug}: reviewed WAV no longer matches its manifest")
    build_sha256 = programme_video_identity(
        plan,
        audio_sha256=audio_sha256,
        safety_report_sha256=safety_report_sha256,
        source_sha256s=renderer_sha256s,
    )
    destination = output_dir / f"{plan.slug}-{plan.minutes}min-1080p30.mp4"
    envelope = render_programme_video(
        plan,
        audio,
        destination,
        _tags(plan, release, build_sha256),
        ffmpeg=ffmpeg,
    )
    probe_programme_video(destination, plan, ffprobe=ffprobe)
    measured, peak = _measure_video(destination, release)
    entry = video_entry(
        plan,
        destination,
        audio_sha256=audio_sha256,
        build_sha256=build_sha256,
        visual_envelope=envelope,
    )
    entry["measured_audio_beat_hz"] = round(measured, 4)
    entry["decoded_audio_peak"] = round(peak, 4)
    return entry


def verify_all(*, manifest_path: Path, output_dir: Path, ffprobe: str) -> None:
    """Verify the manifest, media contract, catalogue coverage and decoded beats."""

    manifest = verify_video_manifest(manifest_path, output_dir)
    videos = object_list(manifest.get("videos"), "videos")
    by_slug = {str(item.get("slug")): item for item in videos}
    planned = plans()
    if set(by_slug) != {plan.slug for plan, _ in planned}:
        raise OfferVideoError("video manifest and offer catalogue contain different slugs")
    for plan, release in planned:
        entry = by_slug[plan.slug]
        formats = cast(dict[str, object], entry["formats"])
        record = cast(dict[str, object], formats[VIDEO_FORMAT_ID])
        path = output_dir / str(record["file"])
        probe_programme_video(path, plan, ffprobe=ffprobe)
        _measure_video(path, release)


def parser() -> argparse.ArgumentParser:
    """Return the paid-video command-line contract."""

    command = argparse.ArgumentParser(description=__doc__)
    command.add_argument("--only", help="Build one offer by slug")
    command.add_argument("--check", action="store_true", help="Verify every staged paid video")
    command.add_argument("--output-dir", type=Path, default=VIDEO_RELEASE_DIR)
    command.add_argument("--manifest", type=Path, default=VIDEO_MANIFEST_PATH)
    command.add_argument("--ffmpeg", default="ffmpeg")
    command.add_argument("--ffprobe", default="ffprobe")
    return command


def main() -> int:
    """Build or verify paid audiovisual catalogue variants."""

    arguments = parser().parse_args()
    try:
        if arguments.check:
            if arguments.only:
                raise OfferVideoError("--only and --check cannot be combined")
            verify_all(
                manifest_path=arguments.manifest,
                output_dir=arguments.output_dir,
                ffprobe=arguments.ffprobe,
            )
            print("offer-videos: PASS (15 audiovisual programmes verified)")
            return 0

        selected = plans()
        if arguments.only:
            selected = [item for item in selected if item[0].slug == arguments.only]
            if not selected:
                raise OfferVideoError(f"no offer named {arguments.only!r}")
        arguments.output_dir.mkdir(parents=True, exist_ok=True)
        safety_sha256 = sha256_file(SAFETY_REPORT_PATH)
        sources = source_sha256s()
        entries: list[dict[str, object]] = []
        for plan, release in selected:
            entry = build_one(
                plan,
                release,
                output_dir=arguments.output_dir,
                safety_report_sha256=safety_sha256,
                renderer_sha256s=sources,
                ffmpeg=arguments.ffmpeg,
                ffprobe=arguments.ffprobe,
            )
            entries.append(entry)
            record = cast(
                dict[str, object],
                cast(dict[str, object], entry["formats"])[VIDEO_FORMAT_ID],
            )
            print(
                f"  {plan.slug:34} {plan.minutes:3d} min  {plan.figure:13} "
                f"{int(str(record['bytes'])) / 1e6:7.1f} MB"
            )
        if not arguments.only:
            release_date = str(load_mapping(AUDIO_MANIFEST_PATH).get("release_date"))
            arguments.manifest.write_text(
                render_video_manifest(
                    entries,
                    release_date=release_date,
                    safety_report_sha256=safety_sha256,
                ),
                encoding="utf-8",
            )
        total = sum(
            int(
                str(
                    cast(
                        dict[str, object], cast(dict[str, object], item["formats"])[VIDEO_FORMAT_ID]
                    )["bytes"]
                )
            )
            for item in entries
        )
        print(
            f"offer-videos: PASS ({len(entries)} programmes, "
            f"{sum(int(str(item['minutes'])) for item in entries)} minutes, {total / 1e9:.2f} GB)"
        )
        return 0
    except (
        FilmRenderError,
        OfferVideoError,
        ProgrammeVideoAudioError,
        ProgrammeVideoPlanError,
    ) as exc:
        print(f"offer-videos: FAIL — {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
