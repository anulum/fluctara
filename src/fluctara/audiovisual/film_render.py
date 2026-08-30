# SPDX-License-Identifier: AGPL-3.0-or-later
# Commercial license available
# © Concepts 1996–2026 Miroslav Šotek. All rights reserved.
# © Code 2020–2026 Miroslav Šotek. All rights reserved.
# ORCID: 0009-0009-3560-0851
# Contact: www.anulum.li | protoscience@anulum.li
# Fluctara — Channel film package orchestration
"""Lossless-first package assembly over focused visual and media modules."""

from __future__ import annotations

import shutil
from pathlib import Path

from fluctara.audiovisual.film_manifest import (
    SourceRecord,
    asset_record,
    sha256_file,
    write_film_manifest,
)
from fluctara.audiovisual.film_media import (
    FilmRenderError,
    encode_base_visual,
    encode_platform_derivative,
    enforce_visual_envelope,
    mux_master,
    probe_media,
    scan_visual_envelope,
    soundtrack_wav,
    write_png,
)
from fluctara.audiovisual.film_timeline import (
    FilmProfile,
    captions_as_srt,
    captions_as_transcript,
)
from fluctara.audiovisual.film_visuals import (
    AMBER,
    BACKGROUND,
    CYAN,
    FONT_LICENCE_PATH,
    FONT_PATH,
    render_mathematical_frame,
)

__all__ = [
    "AMBER",
    "BACKGROUND",
    "CYAN",
    "FilmRenderError",
    "build_app_trailer",
    "build_oscillator_film",
    "encode_platform_derivative",
    "enforce_visual_envelope",
    "probe_media",
    "render_mathematical_frame",
    "scan_visual_envelope",
    "soundtrack_wav",
]


def _source_records(
    repository_root: Path,
    capture: Path | None,
    app_commit: str | None,
) -> tuple[SourceRecord, ...]:
    licence = "Proprietary commercial media production; source repository licence applies"
    code_sources = (
        (
            "channel-film-timeline",
            "src/fluctara/audiovisual/film_timeline.py",
            "MATHEMATICAL ILLUSTRATION",
        ),
        (
            "channel-film-visuals",
            "src/fluctara/audiovisual/film_visuals.py",
            "COMPUTATIONAL RENDER",
        ),
        (
            "channel-film-media",
            "src/fluctara/audiovisual/film_media.py",
            "MEDIA TRANSPORT",
        ),
        (
            "channel-film-orchestrator",
            "src/fluctara/audiovisual/film_render.py",
            "PACKAGE ORCHESTRATION",
        ),
        (
            "channel-film-manifest",
            "src/fluctara/audiovisual/film_manifest.py",
            "PROVENANCE VERIFIER",
        ),
        (
            "channel-film-cli",
            "tools/build_channel_films.py",
            "OPERATOR ENTRYPOINT",
        ),
    )
    records = [
        SourceRecord(
            source_id=source_id,
            source_class="procedural_source",
            path=path,
            sha256=sha256_file(repository_root / path),
            rights_owner="Miroslav Šotek / Anulum",
            licence=licence,
            status_label=status_label,
        )
        for source_id, path, status_label in code_sources
    ]
    records.append(
        SourceRecord(
            source_id="dejavu-sans",
            source_class="font",
            path=str(FONT_PATH),
            sha256=sha256_file(FONT_PATH),
            rights_owner="DejaVu authors",
            licence=f"DejaVu licence; evidence SHA-256 {sha256_file(FONT_LICENCE_PATH)}",
            status_label="FONT",
        )
    )
    if capture is not None:
        records.append(
            SourceRecord(
                source_id=f"fluctara-app-runtime-{app_commit}",
                source_class="application_capture",
                path="source/fluctara-app-runtime-capture.webm",
                sha256=sha256_file(capture),
                rights_owner="Miroslav Šotek / Anulum",
                licence="Owner-produced first-party application capture",
                status_label="APPLICATION DEMONSTRATION",
            )
        )
    return tuple(records)


def _build_film(
    output_root: Path,
    profile: FilmProfile,
    *,
    repository_root: Path,
    repository_commit: str,
    release_date: str,
    capture: Path | None,
    app_commit: str | None,
    ffmpeg: str,
    publication_state: str,
) -> Path:
    package = output_root / "episodes" / profile.slug / "v1"
    if package.exists() and any(package.rglob("*")):
        raise FilmRenderError(f"film package already exists: {package}")
    source_dir = package / "source"
    master_dir = package / "masters"
    derivative_dir = package / "derivatives" / "youtube"
    caption_dir = package / "captions"
    transcript_dir = package / "transcripts"
    thumbnail_dir = package / "thumbnails"
    review_dir = package / "review"
    for directory in (
        source_dir,
        master_dir,
        derivative_dir,
        caption_dir,
        transcript_dir,
        thumbnail_dir,
        review_dir,
    ):
        directory.mkdir(parents=True, exist_ok=True)

    capture_copy: Path | None = None
    if capture is not None:
        if not capture.is_file():
            raise FilmRenderError("application capture does not exist")
        capture_copy = source_dir / "fluctara-app-runtime-capture.webm"
        shutil.copy2(capture, capture_copy)

    base_video = source_dir / "generated-visual-base.mkv"
    soundtrack = source_dir / "generated-soundtrack.wav"
    captions = caption_dir / f"{profile.slug}_en-GB.srt"
    transcript = transcript_dir / f"{profile.slug}_en-GB.txt"
    master = master_dir / (
        f"{profile.slug}_en-GB_{profile.width}x{profile.height}_{profile.frame_rate}p_v1_master.mkv"
    )
    derivative = derivative_dir / (
        f"{profile.slug}_en-GB_{profile.width}x{profile.height}_{profile.frame_rate}p_v1_youtube.mp4"
    )
    thumbnail = thumbnail_dir / f"{profile.slug}_3840x2160_v1_thumbnail.png"
    static = review_dir / f"{profile.slug}_{profile.width}x{profile.height}_v1_static.png"

    captions.write_text(captions_as_srt(profile), encoding="utf-8")
    transcript.write_text(captions_as_transcript(profile), encoding="utf-8")
    soundtrack.write_bytes(soundtrack_wav(profile))
    encode_base_visual(profile, base_video, ffmpeg)
    mux_master(profile, base_video, soundtrack, master, ffmpeg, capture_copy)
    encode_platform_derivative(master, derivative, ffmpeg)
    still_frame = render_mathematical_frame(profile, profile.frame_count // 2)
    thumbnail_profile = FilmProfile(
        slug=profile.slug,
        title=profile.title,
        status_label=profile.status_label,
        width=3840,
        height=2160,
        frame_rate=profile.frame_rate,
        duration_s=profile.duration_s,
        captions=profile.captions,
    )
    thumbnail_frame = render_mathematical_frame(
        thumbnail_profile, thumbnail_profile.frame_count // 2
    )
    write_png(thumbnail_profile, thumbnail_frame, thumbnail, profile.title, ffmpeg)
    write_png(profile, still_frame, static, profile.title, ffmpeg)
    envelope = scan_visual_envelope(derivative, ffmpeg)
    enforce_visual_envelope(envelope)
    probe_media(master)
    probe_media(derivative)

    assets = (
        asset_record(package, "lossless_master", master),
        asset_record(package, "platform_derivative", derivative),
        asset_record(package, "captions", captions),
        asset_record(package, "transcript", transcript),
        asset_record(package, "thumbnail", thumbnail),
        asset_record(package, "static_alternative", static),
    )
    write_film_manifest(
        package,
        profile,
        assets,
        _source_records(repository_root, capture_copy, app_commit),
        envelope,
        repository_commit=repository_commit,
        release_date=release_date,
        publication_state=publication_state,
    )
    return package


def build_oscillator_film(
    output_root: Path,
    profile: FilmProfile,
    *,
    repository_root: Path,
    repository_commit: str,
    release_date: str,
    ffmpeg: str = "ffmpeg",
    publication_state: str = "offline_candidate_not_published",
) -> Path:
    """Build the complete offline oscillator-film package."""

    return _build_film(
        output_root,
        profile,
        repository_root=repository_root,
        repository_commit=repository_commit,
        release_date=release_date,
        capture=None,
        app_commit=None,
        ffmpeg=ffmpeg,
        publication_state=publication_state,
    )


def build_app_trailer(
    output_root: Path,
    profile: FilmProfile,
    capture: Path,
    *,
    repository_root: Path,
    repository_commit: str,
    app_commit: str,
    release_date: str,
    ffmpeg: str = "ffmpeg",
    publication_state: str = "offline_candidate_not_published",
) -> Path:
    """Build one complete app-first trailer or short-form package."""

    if len(app_commit) != 40 or any(char not in "0123456789abcdef" for char in app_commit):
        raise FilmRenderError("app commit must be a lowercase forty-digit SHA-1")
    return _build_film(
        output_root,
        profile,
        repository_root=repository_root,
        repository_commit=repository_commit,
        release_date=release_date,
        capture=capture,
        app_commit=app_commit,
        ffmpeg=ffmpeg,
        publication_state=publication_state,
    )
